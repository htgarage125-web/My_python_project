"""写真 → 3Dモデル → 各ソフト向けファイル までを通しで実行する。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import open3d as o3d
import trimesh

from . import mesh_ops
from .exporters import TARGETS, ExportOptions, export_all
from .ingest import ingest
from .log import log


@dataclass
class ReconstructOptions:
    method: str = "auto"  # auto | object-capture | colmap-cuda | openmvs | cpu-stereo | sparse
    matcher: str = "auto"
    poisson_depth: int = 9
    remove_ground: bool = True
    crop_radius_scale: float = 1.0
    max_image_size: int = 1600
    blur_ratio: float = 0.35
    # iPhone アプリの capture.json 由来: 写真の絶対パス → 重力ベクトル (端末座標)
    gravity_by_source: dict[str, list[float]] = field(default_factory=dict)


@dataclass
class ProcessOptions:
    size: str | None = None  # 最長辺の実寸 (例 "120mm")
    height: str | None = None  # 高さの実寸
    source_unit: str | None = None  # 元データが実寸ならその単位 ("m" 等)
    max_faces: int = 1_000_000
    watertight: bool = False  # 穴のない閉じたメッシュにする (3Dプリント / Fusion のソリッド化向け)
    watertight_resolution: int = 256
    targets: tuple[str, ...] = TARGETS
    export: ExportOptions = field(default_factory=ExportOptions)


def reconstruct(
    inputs: list[Path], work: Path, opt: ReconstructOptions
) -> tuple[trimesh.Trimesh, np.ndarray, str | None]:
    """写真から生メッシュを作る。(mesh, up_vector, 実寸の単位 or None) を返す。"""
    from .reconstruct import object_capture

    method = opt.method
    if method == "auto" and object_capture.is_available():
        method = "object-capture"
    if method == "object-capture":
        src = inputs[0] if len(inputs) == 1 and inputs[0].is_dir() else None
        if src is None:
            raise ValueError("object-capture は入力に写真フォルダを1つ指定してください")
        obj = object_capture.run_object_capture(src, work / "object_capture")
        mesh = mesh_ops.load_mesh(obj)
        return mesh, np.array([0.0, 1.0, 0.0]), "m"  # RealityKit は Y-up, 実寸(m)

    from .reconstruct.dense import run_dense
    from .reconstruct.meshing import clean_cloud, crop_object, focus_point, poisson_mesh, remove_small_clusters
    from .reconstruct.sfm import _pose, estimate_up_vector, run_sfm

    images = work / "images"
    ingested = ingest(inputs, images, max_size=opt.max_image_size, blur_ratio=opt.blur_ratio)
    rec = run_sfm(images, work / "colmap", matcher=opt.matcher)
    gravity_by_name = {}
    for r in ingested:  # 取り込みで img_0000.jpg 等に改名されるので対応を取る
        g = opt.gravity_by_source.get(str(Path(r.source).resolve())) if "#" not in r.source else None
        if r.kept and g is not None:
            gravity_by_name[r.name] = g
    up = estimate_up_vector(rec, gravity_by_name)

    # 被写体の中心と大きさを、カメラの向きと画角から推定
    centers, dirs, half_fov = [], [], []
    for im in rec.images.values():
        if not im.has_pose:
            continue
        R, t = _pose(im)
        centers.append(-R.T @ t)
        dirs.append(R.T @ np.array([0.0, 0.0, 1.0]))
        cam = rec.cameras[im.camera_id]
        half_fov.append(np.arctan(max(cam.width, cam.height) / 2 / cam.mean_focal_length()))
    centers, dirs = np.array(centers), np.array(dirs)
    focus = focus_point(centers, dirs)
    dist = float(np.median(np.linalg.norm(centers - focus, axis=1)))
    radius = dist * np.tan(float(np.median(half_fov))) * 0.9 * opt.crop_radius_scale

    voxel = radius / 250.0
    dense = run_dense(
        rec, work / "colmap" / "sparse" / "best", images, work / "colmap",
        method=method, voxel=voxel, roi=(focus, radius),
    )
    if dense.mesh_path is not None:  # OpenMVS がメッシュまで作った
        return mesh_ops.load_mesh(dense.mesh_path), up, None

    pc = dense.cloud
    o3d.io.write_point_cloud(str(work / "dense_raw.ply"), pc)
    pc = clean_cloud(pc, voxel)
    pc, floor_normal = crop_object(pc, focus, radius, up, remove_ground=opt.remove_ground)
    if floor_normal is not None:  # 床が見つかれば、その法線を「上」とする (カメラ姿勢から推定するより正確)
        diff = float(np.degrees(np.arccos(np.clip(floor_normal @ up, -1, 1))))
        log.info("床面の法線を上方向に採用 (推定との差 %.1f°)", diff)
        up = floor_normal
    pc = remove_small_clusters(pc, voxel)
    if len(pc.points) < 200:
        raise RuntimeError("被写体の点が少なすぎます。撮影枚数を増やすか --crop-scale を大きくしてください。")
    o3d.io.write_point_cloud(str(work / "dense_object.ply"), pc)
    log.info("被写体の点群: %d 点 (方式: %s)", len(pc.points), dense.method)
    mesh = poisson_mesh(pc, depth=opt.poisson_depth)
    return mesh, up, None


def process_and_export(mesh: trimesh.Trimesh, up: np.ndarray, out_dir: Path, opt: ProcessOptions) -> dict:
    mesh = mesh_ops.bake_texture_to_vertex_colors(mesh)
    mesh = mesh_ops.align_up(mesh, up)
    mesh = mesh_ops.clean(mesh)
    mesh_ops.scale_to_size(
        mesh,
        longest_mm=mesh_ops.parse_length_mm(opt.size) if opt.size else None,
        height_mm=mesh_ops.parse_length_mm(opt.height) if opt.height else None,
        source_unit=opt.source_unit,
    )
    mesh = mesh_ops.center_on_ground(mesh)
    if opt.watertight:
        mesh = mesh_ops.center_on_ground(mesh_ops.make_watertight(mesh, opt.watertight_resolution))
    mesh = mesh_ops.decimate(mesh, opt.max_faces)
    out_dir.mkdir(parents=True, exist_ok=True)
    mesh.export(out_dir / "master_mm.ply")  # 編集の元になるマスター (Z-up, mm)
    info = export_all(mesh, out_dir, opt.targets, opt.export)
    log.info("完了: %s (サイズ %s mm, %d 面)", out_dir, info["size_mm"], info["faces"])
    return info


def run(inputs: list[Path], out_dir: Path, work: Path, ropt: ReconstructOptions, popt: ProcessOptions) -> dict:
    mesh, up, unit = reconstruct(inputs, work, ropt)
    mesh.export(work / "raw_mesh.ply")
    (work / "up.json").write_text(json.dumps(list(map(float, up))))
    if unit and popt.source_unit is None:
        popt.source_unit = unit
    return process_and_export(mesh, up, out_dir, popt)
