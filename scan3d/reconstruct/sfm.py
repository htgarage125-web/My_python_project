"""COLMAP (pycolmap) による Structure-from-Motion。

写真同士の特徴点を対応付け、各写真のカメラ位置・向きと疎な点群を求める。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pycolmap

from ..log import log


def _pose(image) -> tuple[np.ndarray, np.ndarray]:
    """world->camera の (R, t) を返す (pycolmap のバージョン差を吸収)。"""
    cfw = image.cam_from_world
    if callable(cfw):
        cfw = cfw()
    m = np.asarray(cfw.matrix())
    return m[:3, :3], m[:3, 3]


def camera_center(image) -> np.ndarray:
    R, t = _pose(image)
    return -R.T @ t


def run_sfm(image_dir: Path, work_dir: Path, matcher: str = "auto", max_features: int = 8192) -> pycolmap.Reconstruction:
    """特徴抽出 → マッチング → インクリメンタルSfM。最大の再構成を返す。"""
    work_dir.mkdir(parents=True, exist_ok=True)
    db = work_dir / "database.db"
    if db.exists():
        db.unlink()
    sparse_dir = work_dir / "sparse"
    shutil.rmtree(sparse_dir, ignore_errors=True)
    sparse_dir.mkdir(parents=True)

    n_images = len(list(image_dir.glob("*.jpg")))
    log.info("SfM: 特徴点抽出 (%d 枚)", n_images)
    extraction = pycolmap.FeatureExtractionOptions()
    extraction.sift.max_num_features = max_features
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = "SIMPLE_RADIAL"
    # iPhoneでは同じレンズで撮る前提。カメラ内部パラメータを共有すると安定する。
    pycolmap.extract_features(
        db, image_dir, camera_mode=pycolmap.CameraMode.SINGLE,
        reader_options=reader, extraction_options=extraction,
    )

    if matcher == "auto":
        matcher = "exhaustive" if n_images <= 150 else "sequential"
    log.info("SfM: 特徴点マッチング (%s)", matcher)
    if matcher == "exhaustive":
        pycolmap.match_exhaustive(db)
    else:
        pycolmap.match_sequential(db)

    log.info("SfM: カメラ位置推定")
    maps = pycolmap.incremental_mapping(db, image_dir, sparse_dir)
    if not maps:
        raise RuntimeError(
            "カメラ位置を推定できませんでした。写真同士の重なり(60%以上)を増やし、"
            "被写体の周りを少しずつ回りながら撮影してください。"
        )
    rec = max(maps.values(), key=lambda r: r.num_reg_images())
    log.info(
        "SfM: %d/%d 枚を登録, 疎な点 %d 個, 再投影誤差 %.2fpx",
        rec.num_reg_images(), n_images, rec.num_points3D(), rec.compute_mean_reprojection_error(),
    )
    best = sparse_dir / "best"
    best.mkdir(exist_ok=True)
    rec.write(best)
    return rec


def sparse_points(rec: pycolmap.Reconstruction, min_track: int = 3) -> tuple[np.ndarray, np.ndarray]:
    xyz, rgb = [], []
    for p in rec.points3D.values():
        if p.track.length() >= min_track:
            xyz.append(p.xyz)
            rgb.append(p.color)
    return np.asarray(xyz, dtype=np.float64).reshape(-1, 3), np.asarray(rgb, dtype=np.uint8).reshape(-1, 3)


def _normalize(v: np.ndarray, fallback=(0.0, 0.0, 1.0)) -> np.ndarray:
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else np.asarray(fallback, dtype=np.float64)


def device_gravity_to_camera(g_device) -> np.ndarray:
    """iPhone の重力ベクトル (CoreMotion, 端末座標) をカメラ座標 (OpenCV: x右, y下, z前) に変換する。

    端末座標: x = 画面右, y = 画面上, z = 画面から手前。背面カメラは -z を向く。
    アプリは縦向きの写真を保存し、取り込み時に EXIF の回転を反映するので、
    画像の x = 端末 x, 画像の下 = 端末 -y, 視線 = 端末 -z となる。
    """
    gx, gy, gz = (float(v) for v in g_device)
    return np.array([gx, -gy, -gz])


def up_from_gravity(rotations: list[np.ndarray], gravities_device: list) -> np.ndarray:
    """各写真の (world->camera 回転, 端末座標の重力) からワールドの上方向を求める。"""
    downs = [R.T @ _normalize(device_gravity_to_camera(g)) for R, g in zip(rotations, gravities_device)]
    return _normalize(-np.mean(downs, axis=0))


def up_from_camera_axes(rotations: list[np.ndarray]) -> np.ndarray:
    """カメラは概ね正立して持たれる → 各カメラの「上」方向(-Y軸)の平均をワールドの上とみなす。

    被写体の周りを1周していれば正確だが、片側だけの撮影だとカメラの俯角ぶん傾く。
    """
    return _normalize(np.mean([-R.T @ np.array([0.0, 1.0, 0.0]) for R in rotations], axis=0))


def estimate_up_vector(rec: pycolmap.Reconstruction, gravity_by_name: dict[str, list] | None = None) -> np.ndarray:
    """ワールドの上方向。iPhone アプリの重力データがあればそれを使い、無ければカメラの向きから推定する。"""
    rotations, grav_rot, grav = [], [], []
    for img in rec.images.values():
        if not img.has_pose:
            continue
        R, _ = _pose(img)
        rotations.append(R)
        g = (gravity_by_name or {}).get(img.name)
        if g is not None and np.linalg.norm(g) > 0.5:  # 単位 G。極端に小さい値は無効
            grav_rot.append(R)
            grav.append(g)
    if len(grav) >= 3:
        up = up_from_gravity(grav_rot, grav)
        # 写真ごとのばらつき (SfMと重力の整合性) を確認
        spread = [np.degrees(np.arccos(np.clip(-(R.T @ _normalize(device_gravity_to_camera(g))) @ up, -1, 1)))
                  for R, g in zip(grav_rot, grav)]
        log.info("上方向: iPhone の重力データから推定 (%d 枚, ばらつき中央値 %.1f°)", len(grav), float(np.median(spread)))
        return up
    log.info("上方向: カメラの向きから推定")
    return up_from_camera_axes(rotations)
