"""メッシュの後処理: 読み込み・清掃・向き合わせ・実寸スケール・ポリゴン削減。"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import trimesh

from .log import log

UNIT_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}


def parse_length_mm(text: str) -> float:
    """'120mm' '12.5cm' '0.3m' '4in' → mm"""
    m = re.fullmatch(r"\s*([0-9]*\.?[0-9]+)\s*(mm|cm|m|in)?\s*", text)
    if not m:
        raise ValueError(f"長さの書式が不正です: {text!r} (例: 120mm, 12cm)")
    return float(m.group(1)) * UNIT_TO_MM[m.group(2) or "mm"]


def load_mesh(path: Path) -> trimesh.Trimesh:
    """OBJ/PLY/STL/GLB/USDZ 等を1つのメッシュとして読み込む (iPhoneスキャンアプリの出力を想定)。"""
    if path.suffix.lower() in {".usdz", ".usd", ".usda", ".usdc"}:
        return _load_usd(path)
    loaded = trimesh.load(path, process=False)
    if isinstance(loaded, trimesh.Scene):
        loaded = loaded.to_mesh() if hasattr(loaded, "to_mesh") else loaded.dump(concatenate=True)
    if not isinstance(loaded, trimesh.Trimesh):
        raise ValueError(f"メッシュとして読み込めません: {path}")
    return loaded


def _load_usd(path: Path) -> trimesh.Trimesh:
    try:
        from pxr import Usd, UsdGeom
    except ImportError as e:
        raise RuntimeError("USDZ の読み込みには `pip install usd-core` が必要です") from e
    stage = Usd.Stage.Open(str(path))
    meters = UsdGeom.GetStageMetersPerUnit(stage) or 1.0
    up_is_y = UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.y
    parts = []
    cache = UsdGeom.XformCache()
    for prim in stage.Traverse():
        if not prim.IsA(UsdGeom.Mesh):
            continue
        m = UsdGeom.Mesh(prim)
        pts = np.asarray(m.GetPointsAttr().Get(), dtype=np.float64)
        counts = np.asarray(m.GetFaceVertexCountsAttr().Get())
        idx = np.asarray(m.GetFaceVertexIndicesAttr().Get())
        xf = np.asarray(cache.GetLocalToWorldTransform(prim), dtype=np.float64).T
        pts = (xf[:3, :3] @ pts.T).T + xf[:3, 3]
        faces, o = [], 0
        for c in counts:  # 多角形を扇形に三角形化
            faces += [[idx[o], idx[o + k], idx[o + k + 1]] for k in range(1, c - 1)]
            o += c
        parts.append(trimesh.Trimesh(pts, np.array(faces), process=False))
    if not parts:
        raise ValueError(f"USD内にメッシュがありません: {path}")
    mesh = trimesh.util.concatenate(parts)
    mesh.apply_scale(meters)  # → メートル
    if up_is_y:  # 内部表現は Z-up に統一
        mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    return mesh


def bake_texture_to_vertex_colors(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    if isinstance(mesh.visual, trimesh.visual.TextureVisuals) and mesh.visual.material is not None:
        try:
            mesh.visual = mesh.visual.to_color()
        except Exception as e:  # テクスチャ画像が無い等
            log.warning("テクスチャを頂点カラーに変換できませんでした: %s", e)
    return mesh


def has_vertex_colors(mesh: trimesh.Trimesh) -> bool:
    return isinstance(mesh.visual, trimesh.visual.ColorVisuals) and mesh.visual.kind == "vertex"


def clean(mesh: trimesh.Trimesh, min_component_ratio: float = 0.02) -> trimesh.Trimesh:
    """重複・縮退面を除去し、小さな浮遊片(ノイズ)を捨てる。"""
    mesh.merge_vertices()
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    parts = mesh.split(only_watertight=False, repair=False)
    if len(parts) > 1:
        biggest = max(len(p.faces) for p in parts)
        keep = [p for p in parts if len(p.faces) >= biggest * min_component_ratio]
        log.info("浮遊片を除去: %d 個中 %d 個を残す", len(parts), len(keep))
        mesh = trimesh.util.concatenate(keep)
    trimesh.repair.fix_normals(mesh)
    return mesh


def align_up(mesh: trimesh.Trimesh, up: np.ndarray) -> trimesh.Trimesh:
    """up ベクトルを +Z に合わせる (内部表現は Z-up)。"""
    up = np.asarray(up, dtype=np.float64)
    up /= np.linalg.norm(up)
    T = trimesh.geometry.align_vectors(up, [0, 0, 1])
    mesh.apply_transform(T)
    return mesh


def center_on_ground(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """XYの中心を原点に、底面を Z=0 に置く (どのソフトでも扱いやすい位置)。"""
    lo, hi = mesh.bounds
    mesh.apply_translation([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])
    return mesh


def scale_to_size(
    mesh: trimesh.Trimesh, longest_mm: float | None = None, height_mm: float | None = None,
    source_unit: str | None = None,
) -> float:
    """実寸に合わせる。以降、内部単位は mm。戻り値は掛けた倍率。

    source_unit: 元データが実寸を持つ場合の単位 (LiDARスキャンや Object Capture は "m")。
    """
    ext = mesh.extents
    if height_mm:
        s = height_mm / ext[2]
    elif longest_mm:
        s = longest_mm / ext.max()
    elif source_unit:
        s = UNIT_TO_MM[source_unit]
    else:
        # 写真だけでは実寸が分からない → 最長辺 100mm に正規化
        s = 100.0 / ext.max()
        log.warning("実寸が未指定のため最長辺を 100mm にしました (--size 120mm 等で指定できます)")
    mesh.apply_scale(s)
    return s


def decimate(mesh: trimesh.Trimesh, target_faces: int) -> trimesh.Trimesh:
    if target_faces <= 0 or len(mesh.faces) <= target_faces:
        return mesh
    colors = mesh.visual.vertex_colors[:, :4].copy() if has_vertex_colors(mesh) else None
    watertight = mesh.is_watertight
    if watertight:
        # 閉じたメッシュは閉じたまま削減する (fast_simplification は非多様体エッジを作ることがある)
        import open3d as o3d

        o = o3d.geometry.TriangleMesh(o3d.utility.Vector3dVector(mesh.vertices), o3d.utility.Vector3iVector(mesh.faces))
        o = o.simplify_quadric_decimation(target_faces)
        v, f = np.asarray(o.vertices), np.asarray(o.triangles)
    else:
        import fast_simplification

        ratio = 1.0 - target_faces / len(mesh.faces)
        v, f = fast_simplification.simplify(
            mesh.vertices.astype(np.float32), mesh.faces.astype(np.int32), target_reduction=ratio
        )
    out = trimesh.Trimesh(v, f, process=False)
    if watertight and not out.is_watertight:
        log.warning("ポリゴン削減で閉じた状態が崩れました (%d 面)。面数を増やすと改善することがあります", len(out.faces))
    if colors is not None:  # 頂点カラーは最寄り頂点から引き継ぐ
        from scipy.spatial import cKDTree

        _, nn = cKDTree(mesh.vertices).query(v)
        out.visual.vertex_colors = colors[nn]
    log.info("ポリゴン削減: %d → %d 面", len(mesh.faces), len(out.faces))
    return out


def make_watertight(mesh: trimesh.Trimesh, resolution: int = 256, cap_bottom: bool = True) -> trimesh.Trimesh:
    """穴のない閉じたメッシュ (3Dプリント・Fusion 360 のソリッド化向け) を作る。

    ボクセル化 → 底面を塞ぐ → 小さな穴を閉じる → 内部を埋める → 面を張り直す (marching cubes)。
    細部は 最長辺/resolution 程度まで丸まる。頂点カラーは元のメッシュの最寄り頂点から引き継ぐ。
    mesh は center_on_ground 済み (Z-up, 底面 Z=0) を想定。
    """
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from skimage.measure import marching_cubes

    pitch = float(mesh.extents.max()) / resolution
    vox = mesh.voxelized(pitch)
    grid = np.pad(vox.matrix.astype(bool), 2)  # 外側に余白 (閉じる処理・面張りのため)

    if cap_bottom:
        # スキャンは底が開いていることが多い → 最下層付近の輪郭を2Dで塗りつぶして蓋をする
        z_occ = np.where(grid.any(axis=(0, 1)))[0]
        if len(z_occ):
            z0 = z_occ[0]
            ring = grid[:, :, z0 : z0 + 3].any(axis=2)
            ring = ndimage.binary_closing(ring, iterations=2)
            grid[:, :, z0] |= ndimage.binary_fill_holes(ring)

    shell = ndimage.binary_closing(grid, structure=np.ones((3, 3, 3)), iterations=1)
    solid = ndimage.binary_fill_holes(shell)
    fill_ratio = solid.sum() / max(shell.sum(), 1)
    if fill_ratio < 1.5:
        log.warning("大きな穴があるため内部を埋めきれませんでした (殻のまま閉じています)。撮影の抜けを確認してください")

    verts, faces, _, _ = marching_cubes(np.pad(solid, 1).astype(np.float32), 0.5)
    verts -= 3  # np.pad 2 + 1 ぶんの位置ずれを戻す
    verts = trimesh.transform_points(verts, vox.transform)
    out = trimesh.Trimesh(verts, faces[:, ::-1], process=True)  # skimage の面の向きは内向き → 反転
    trimesh.smoothing.filter_taubin(out, iterations=10)  # 階段状のギザギザを体積を保って平滑化
    if out.volume < 0:
        out.invert()
    if has_vertex_colors(mesh):
        _, nn = cKDTree(mesh.vertices).query(out.vertices)
        out.visual.vertex_colors = mesh.visual.vertex_colors[nn]
    log.info("閉じたメッシュに変換: %d 面, 水密=%s, 体積 %.1f cm³", len(out.faces), out.is_watertight, out.volume / 1000)
    return out
