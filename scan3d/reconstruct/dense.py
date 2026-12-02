"""密な点群の生成。

利用できる方法を自動で選ぶ:
  1. colmap-cuda : COLMAP PatchMatch Stereo (NVIDIA GPU が必要, 高品質)
  2. openmvs     : OpenMVS のコマンド (DensifyPointCloud 等) がPATHにあれば使用 (高品質・テクスチャ付き)
  3. cpu-stereo  : OpenCV の SGBM ステレオで写真ペアごとに深度を求めて統合 (GPU不要, 中品質)
  4. sparse      : SfMの疎な点群のみ (最終手段, 低品質)
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import open3d as o3d
import pycolmap

from ..log import log
from .sfm import _pose, camera_center

OPENMVS_TOOLS = ["InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "TextureMesh"]


@dataclass
class DenseResult:
    method: str
    cloud: o3d.geometry.PointCloud | None = None  # 法線・色つき点群
    mesh_path: Path | None = None  # OpenMVS などで直接メッシュまで作れた場合
    camera_centers: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))


def available_methods() -> list[str]:
    methods = []
    if getattr(pycolmap, "has_cuda", False):
        methods.append("colmap-cuda")
    if all(shutil.which(t) for t in OPENMVS_TOOLS):
        methods.append("openmvs")
    methods += ["cpu-stereo", "sparse"]
    return methods


def undistort(rec_dir: Path, image_dir: Path, out_dir: Path) -> pycolmap.Reconstruction:
    shutil.rmtree(out_dir, ignore_errors=True)
    pycolmap.undistort_images(out_dir, rec_dir, image_dir)
    return pycolmap.Reconstruction(out_dir / "sparse")


# --------------------------------------------------------------------------- colmap-cuda
def dense_colmap_cuda(undist_dir: Path) -> o3d.geometry.PointCloud:
    log.info("密復元: COLMAP PatchMatch Stereo (GPU)")
    pycolmap.patch_match_stereo(undist_dir)
    fused = undist_dir / "fused.ply"
    pycolmap.stereo_fusion(fused, undist_dir)
    return o3d.io.read_point_cloud(str(fused))


# --------------------------------------------------------------------------- openmvs
def dense_openmvs(undist_dir: Path, texture: bool = True) -> Path:
    log.info("密復元: OpenMVS")
    mvs = undist_dir / "mvs"
    mvs.mkdir(exist_ok=True)

    def run(*args: str) -> None:
        log.debug("$ %s", " ".join(args))
        subprocess.run(args, check=True, cwd=mvs)

    run("InterfaceCOLMAP", "-i", str(undist_dir), "-o", "scene.mvs", "--image-folder", str(undist_dir / "images"))
    run("DensifyPointCloud", "scene.mvs")
    run("ReconstructMesh", "scene_dense.mvs")
    if texture:
        run("TextureMesh", "scene_dense_mesh.mvs", "--export-type", "obj")
        return mvs / "scene_dense_mesh_texture.obj"
    return mvs / "scene_dense_mesh.ply"


# --------------------------------------------------------------------------- cpu-stereo
def _K(cam) -> np.ndarray:
    return np.asarray(cam.calibration_matrix(), dtype=np.float64)


def _select_pairs(rec: pycolmap.Reconstruction, min_shared: int = 30, target_angle: float = 12.0, per_image: int = 2):
    """各画像について、共有点が多く、視差角が適度 (5〜25度) な相手を選ぶ。"""
    ids = [i for i, im in rec.images.items() if im.has_pose]
    obs: dict[int, set[int]] = {i: set() for i in ids}
    for pid, p in rec.points3D.items():
        for el in p.track.elements:
            if el.image_id in obs:
                obs[el.image_id].add(pid)
    centers = {i: camera_center(rec.images[i]) for i in ids}
    pairs = set()
    for i in ids:
        scored = []
        for j in ids:
            if j == i:
                continue
            shared = obs[i] & obs[j]
            if len(shared) < min_shared:
                continue
            pts = np.array([rec.points3D[p].xyz for p in list(shared)[:200]])
            mid = np.median(pts, axis=0)
            a, b = centers[i] - mid, centers[j] - mid
            ang = np.degrees(np.arccos(np.clip(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)), -1, 1)))
            if not 4.0 <= ang <= 30.0:
                continue
            score = len(shared) * np.exp(-((ang - target_angle) / 8.0) ** 2)
            scored.append((score, j))
        for _, j in sorted(scored, reverse=True)[:per_image]:
            pairs.add(tuple(sorted((i, j))))
    return sorted(pairs), obs


def _rectify(rec, a: int, b: int, focus: np.ndarray):
    """2枚の写真を平行化する。焦点距離は元のまま、被写体中心が画像中央に来るよう主点を決める。"""
    ia, ib = rec.images[a], rec.images[b]
    ca, cb = rec.cameras[ia.camera_id], rec.cameras[ib.camera_id]
    if (ca.width, ca.height) != (cb.width, cb.height):
        return None
    Ra, ta = _pose(ia)
    Rb, tb = _pose(ib)
    R = Rb @ Ra.T
    T = tb - R @ ta
    w, h = ca.width, ca.height
    R1, R2, _, P2, _, _, _ = cv2.stereoRectify(
        _K(ca), np.zeros(5), _K(cb), np.zeros(5), (w, h), R, T.reshape(3, 1),
        flags=cv2.CALIB_ZERO_DISPARITY, alpha=-1,
    )
    vertical = abs(P2[1, 3]) > abs(P2[0, 3])
    axis = 1 if vertical else 0
    baseline = -P2[axis, 3] / P2[0, 0]  # 平行化座標でのカメラ間距離 (正 = b が「右/下」)
    f = float(_K(ca)[0, 0])
    # 被写体中心を各画像の中央へ
    q1 = R1 @ (Ra @ focus + ta)
    q2 = R2 @ (Rb @ focus + tb)
    if q1[2] <= 0 or q2[2] <= 0:
        return None
    c1 = np.array([w / 2 - f * q1[0] / q1[2], h / 2 - f * q1[1] / q1[2]])
    c2 = np.array([w / 2 - f * q2[0] / q2[2], h / 2 - f * q2[1] / q2[2]])
    c2[1 - axis] = c1[1 - axis]  # 視差と直交する方向は揃える (平行化の条件)
    P1n = np.array([[f, 0, c1[0]], [0, f, c1[1]], [0, 0, 1.0]])
    P2n = np.array([[f, 0, c2[0]], [0, f, c2[1]], [0, 0, 1.0]])
    return dict(
        R1=R1, R2=R2, P1=P1n, P2=P2n, f=f, c1=c1, c2=c2, axis=axis, vertical=vertical,
        baseline=baseline, Ra=Ra, ta=ta, Ka=_K(ca), Kb=_K(cb), size=(w, h),
    )


def _depth_range(rec, img_id: int, obs: dict[int, set[int]], Ra, ta, R1, roi=None) -> tuple[float, float] | None:
    pts = np.array([rec.points3D[p].xyz for p in obs[img_id]])
    if roi is not None and len(pts):  # 被写体付近の点だけで奥行き範囲を決める (背景で範囲が広がるのを防ぐ)
        center, radius = roi
        pts = pts[np.linalg.norm(pts - center, axis=1) < radius * 1.2]
    if len(pts) < 10:
        return None
    z = ((R1 @ (Ra @ pts.T + ta[:, None])).T)[:, 2]
    z = z[z > 0]
    if len(z) < 10:
        return None
    return float(np.percentile(z, 1)), float(np.percentile(z, 99))


def _stereo_pair(rec, image_dir: Path, a: int, b: int, obs, roi=None, max_disp: int = 192):
    if roi is None:
        pts = np.array([rec.points3D[p].xyz for p in obs[a]])
        roi = (np.median(pts, axis=0), float(np.percentile(np.linalg.norm(pts - np.median(pts, axis=0), axis=1), 90)))
    focus = roi[0]
    r = _rectify(rec, a, b, focus)
    if r is None:
        return None
    if r["baseline"] < 0:  # SGBMは「左(上)」画像が先である必要がある → 入れ替え
        a, b = b, a
        r = _rectify(rec, a, b, focus)
        if r is None:
            return None
    zr = _depth_range(rec, a, obs, r["Ra"], r["ta"], r["R1"], roi)
    if zr is None:
        return None
    zmin, zmax = zr
    f, B, ax = r["f"], r["baseline"], r["axis"]
    # 画像上の視差 d_raw = 真の視差 f*B/Z + (主点の差)
    off = r["c1"][ax] - r["c2"][ax]
    dmin, dmax = f * B / (zmax * 1.15) + off, f * B / (zmin * 0.85) + off
    # 視差範囲が広すぎるときは画像を縮小して計算する (縮小率ぶん視差も小さくなる)
    scale = min(1.0, max_disp / max(dmax - dmin, 1.0))
    if scale < 0.3:
        log.debug("ペア %d-%d: 視差範囲が大きすぎるためスキップ (%.0f)", a, b, dmax - dmin)
        return None
    min_disp = int(np.floor(dmin * scale))
    num_disp = max(16, int(np.ceil((dmax * scale - min_disp) / 16.0)) * 16)

    imgs = []
    for iid, R, P, K in [(a, r["R1"], r["P1"], r["Ka"]), (b, r["R2"], r["P2"], r["Kb"])]:
        bgr = cv2.imread(str(image_dir / rec.images[iid].name))
        m1, m2 = cv2.initUndistortRectifyMap(K, np.zeros(5), R, P, r["size"], cv2.CV_32FC1)
        imgs.append(cv2.remap(bgr, m1, m2, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT))
    left_full, right = imgs
    full_hw = left_full.shape[:2]
    left = left_full
    if scale < 1.0:
        left = cv2.resize(left, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        right = cv2.resize(right, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    if r["vertical"]:  # 縦方向の視差は転置して横方向として計算
        left, right = cv2.transpose(left), cv2.transpose(right)

    block = 5
    sgbm = cv2.StereoSGBM_create(
        minDisparity=min_disp, numDisparities=num_disp, blockSize=block,
        P1=8 * 3 * block**2, P2=32 * 3 * block**2, disp12MaxDiff=1,
        uniquenessRatio=12, speckleWindowSize=100, speckleRange=2, mode=cv2.STEREO_SGBM_MODE_SGBM_3WAY,
    )
    gl, gr = cv2.cvtColor(left, cv2.COLOR_BGR2GRAY), cv2.cvtColor(right, cv2.COLOR_BGR2GRAY)
    if num_disp + max(min_disp, 0) > gl.shape[1] * 0.8:  # 探索幅が画像幅に対して大きすぎる
        log.debug("ペア %d-%d: 視差探索幅が画像に対して大きすぎるためスキップ", a, b)
        return None
    try:
        disp = sgbm.compute(gl, gr).astype(np.float32) / 16.0
    except cv2.error as e:
        log.debug("ペア %d-%d: SGBM失敗 (%s)", a, b, e)
        return None
    # 模様のない(テクスチャが弱い)部分は誤対応しやすいので除外
    texture = cv2.Laplacian(gl, cv2.CV_32F, ksize=3)
    texture_mask = cv2.blur(np.abs(texture), (7, 7)) > 2.0
    valid = (disp >= min_disp) & texture_mask & (gl > 0)
    if r["vertical"]:
        disp, valid = cv2.transpose(disp), cv2.transpose(valid.astype(np.uint8)) > 0
    if scale < 1.0:  # 元の解像度の視差に戻す
        disp = cv2.resize(disp, full_hw[::-1], interpolation=cv2.INTER_NEAREST) / scale
        valid = cv2.resize(valid.astype(np.uint8), full_hw[::-1], interpolation=cv2.INTER_NEAREST) > 0

    d_true = disp - off
    valid &= d_true > 1e-3
    step = max(1, int(round(1 / scale)))  # 間引き (点数を抑える)
    sub = np.zeros_like(valid)
    sub[:: step + 1, :: step + 1] = True
    valid &= sub
    ys, xs = np.nonzero(valid)
    Z = f * B / d_true[ys, xs]
    keep = (Z > zmin * 0.85) & (Z < zmax * 1.15)
    ys, xs, Z = ys[keep], xs[keep], Z[keep]
    if len(Z) < 100:
        return None
    X = (xs - r["c1"][0]) * Z / f
    Y = (ys - r["c1"][1]) * Z / f
    pts_rect = np.column_stack([X, Y, Z])
    colors = left_full[ys, xs][:, ::-1].astype(np.float64) / 255.0
    pts_cam = pts_rect @ r["R1"]  # R1^T を掛ける
    pts_world = (pts_cam - r["ta"]) @ r["Ra"]
    center = -r["Ra"].T @ r["ta"]

    pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(pts_world))
    pc.colors = o3d.utility.Vector3dVector(colors)
    return pc, center


def dense_cpu_stereo(rec: pycolmap.Reconstruction, image_dir: Path, voxel: float, roi=None) -> o3d.geometry.PointCloud:
    pairs, obs = _select_pairs(rec)
    log.info("密復元: CPUステレオ (%d ペア)", len(pairs))
    merged = o3d.geometry.PointCloud()
    for n, (a, b) in enumerate(pairs, 1):
        out = _stereo_pair(rec, image_dir, a, b, obs, roi)
        if out is None:
            continue
        pc, center = out
        pc = pc.voxel_down_sample(voxel)
        pc.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=voxel * 4, max_nn=30))
        pc.orient_normals_towards_camera_location(center)
        merged += pc
        if n % 10 == 0 or n == len(pairs):
            log.info("  %d/%d ペア処理, 点数 %d", n, len(pairs), len(merged.points))
    return merged


# --------------------------------------------------------------------------- sparse
def sparse_cloud(rec: pycolmap.Reconstruction) -> o3d.geometry.PointCloud:
    xyz, rgb, centers = [], [], []
    for p in rec.points3D.values():
        if p.track.length() < 3:
            continue
        xyz.append(p.xyz)
        rgb.append(np.asarray(p.color) / 255.0)
        # 法線の向き決めのため、その点を見ているカメラの平均位置
        centers.append(np.mean([camera_center(rec.images[e.image_id]) for e in p.track.elements[:5]], axis=0))
    pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(np.array(xyz)))
    pc.colors = o3d.utility.Vector3dVector(np.array(rgb))
    pc.estimate_normals(o3d.geometry.KDTreeSearchParamKNN(knn=20))
    normals = np.asarray(pc.normals)
    flip = np.einsum("ij,ij->i", normals, np.array(centers) - np.array(xyz)) < 0
    normals[flip] *= -1
    pc.normals = o3d.utility.Vector3dVector(normals)
    return pc


# --------------------------------------------------------------------------- entry
def run_dense(
    rec: pycolmap.Reconstruction, rec_dir: Path, image_dir: Path, work_dir: Path,
    method: str = "auto", voxel: float | None = None, roi=None,
) -> DenseResult:
    """roi: (被写体中心, 半径)。CPUステレオの奥行き範囲の推定に使う。"""
    methods = available_methods()
    if method == "auto":
        method = methods[0]
    elif method not in methods:
        raise RuntimeError(f"密復元方式 '{method}' はこの環境で使えません。利用可能: {', '.join(methods)}")

    centers = np.array([camera_center(im) for im in rec.images.values() if im.has_pose])
    if voxel is None:
        xyz = np.array([p.xyz for p in rec.points3D.values()])
        lo, hi = np.percentile(xyz, 5, axis=0), np.percentile(xyz, 95, axis=0)
        voxel = float(np.linalg.norm(hi - lo)) / 500.0

    if method == "sparse":
        return DenseResult("sparse", cloud=sparse_cloud(rec), camera_centers=centers)

    undist_dir = work_dir / "dense"
    urec = undistort(rec_dir, image_dir, undist_dir)
    if method == "colmap-cuda":
        cloud = dense_colmap_cuda(undist_dir)
    elif method == "openmvs":
        return DenseResult("openmvs", mesh_path=dense_openmvs(undist_dir), camera_centers=centers)
    else:
        cloud = dense_cpu_stereo(urec, undist_dir / "images", voxel, roi)
    if len(cloud.points) == 0:
        log.warning("密な点群が得られなかったため、疎な点群で続行します")
        return DenseResult("sparse", cloud=sparse_cloud(rec), camera_centers=centers)
    return DenseResult(method, cloud=cloud, camera_centers=centers)
