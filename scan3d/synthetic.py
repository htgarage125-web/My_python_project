"""動作確認用: 模様つきの物体を机の上に置き、周りを回って撮影したような合成写真を作る。

    python -m scan3d.synthetic demo_photos --views 36
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image


def _texture(p: np.ndarray, rng: np.random.Generator, n: int = 40, fine: float = 0.0) -> np.ndarray:
    freqs = rng.normal(size=(n, 3)) * rng.uniform(3, 60, size=(n, 1))
    phase = rng.uniform(0, 2 * np.pi, size=n)
    amp = rng.uniform(0.3, 1.0, size=(n, 3))
    s = np.sin(p @ freqs.T + phase)
    col = 0.5 + 0.5 * np.tanh(s @ amp / np.sqrt(n) * 2.0)
    col = col * (1 - fine) + fine * rng.uniform(size=col.shape)
    return np.clip(col, 0, 1)


def make_scene(n_points: int = 2_500_000, seed: int = 0):
    rng = np.random.default_rng(seed)
    sphere = trimesh.creation.icosphere(subdivisions=4, radius=0.45)
    sphere.apply_translation([0.15, 0.0, 0.55])
    box = trimesh.creation.box(extents=[0.5, 0.5, 0.5])
    box.apply_translation([-0.3, 0.1, 0.25])
    obj = trimesh.util.concatenate([sphere, box])
    n_obj = int(n_points * 0.7)
    p_obj, _ = trimesh.sample.sample_surface(obj, n_obj, seed=seed)
    c_obj = _texture(p_obj, rng)
    # 床 (机) も模様つき
    n_floor = n_points - n_obj
    p_floor = np.column_stack([rng.uniform(-1.6, 1.6, n_floor), rng.uniform(-1.6, 1.6, n_floor), np.zeros(n_floor)])
    c_floor = 0.2 + 0.6 * _texture(p_floor * 0.7, rng)
    return np.vstack([p_obj, p_floor]), np.vstack([c_obj, c_floor]), obj


def look_at(eye: np.ndarray, target: np.ndarray, up=(0, 0, 1)) -> tuple[np.ndarray, np.ndarray]:
    """world->camera の (R, t)。カメラ座標は OpenCV 系 (x右, y下, z前)。"""
    z = target - eye
    z /= np.linalg.norm(z)
    x = np.cross(z, up)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.stack([x, y, z])
    return R, -R @ eye


def render(points, colors, R, t, f, w, h, splat: int = 3) -> np.ndarray:
    pc = points @ R.T + t
    z = pc[:, 2]
    ok = z > 0.05
    u = (f * pc[ok, 0] / z[ok] + w / 2).astype(np.int64)
    v = (f * pc[ok, 1] / z[ok] + h / 2).astype(np.int64)
    zz, cc = z[ok], colors[ok]
    img = np.full((h, w, 3), 0.85)
    depth = np.full((h, w), np.inf)
    order = np.argsort(-zz)  # 奥から描画 → 手前が上書き
    for dy in range(splat):
        for dx in range(splat):
            uu, vv = u + dx, v + dy
            m = (uu >= 0) & (uu < w) & (vv >= 0) & (vv < h)
            o = order[m[order]]
            img[vv[o], uu[o]] = cc[o]
            np.minimum.at(depth, (vv[o], uu[o]), zz[o])
    return (img * 255).astype(np.uint8)


def camera_gravity_to_device(R: np.ndarray) -> list[float]:
    """world->camera 回転から、iPhone (CoreMotion) が報告する端末座標の重力 (単位 G) を作る。"""
    gx, gy, gz = R @ np.array([0.0, 0.0, -1.0])  # カメラ座標での重力
    return [float(gx), float(-gy), float(-gz)]  # sfm.device_gravity_to_camera の逆変換


def orbit_poses(views: int, arc_degrees: float = 360.0):
    """被写体の周りを回るカメラ姿勢 (2つの高さを交互に)。arc_degrees < 360 で片側だけの撮影。"""
    target = np.array([0.0, 0.0, 0.4])
    full = arc_degrees >= 360
    for i in range(views):
        frac = i / views if full else i / max(views - 1, 1)
        ang = np.radians(arc_degrees) * frac
        r, zc = (2.6, 1.0) if i % 2 == 0 else (2.4, 1.9)
        eye = np.array([r * np.cos(ang), r * np.sin(ang), zc])
        yield look_at(eye, target)


def generate(
    out: Path, views: int = 36, w: int = 800, h: int = 600, seed: int = 0,
    arc_degrees: float = 360.0, app_format: bool = False,
) -> dict:
    """合成写真を書き出す。app_format=True なら iPhone アプリと同じ構成 (Images/ + capture.json, 重力つき)。"""
    out.mkdir(parents=True, exist_ok=True)
    img_dir = out / "Images" if app_format else out
    img_dir.mkdir(exist_ok=True)
    pts, cols, obj = make_scene(seed=seed)
    f = 1.2 * max(w, h)  # COLMAP がEXIF無し時に仮定する焦点距離と同じ
    shots = []
    for i, (R, t) in enumerate(orbit_poses(views, arc_degrees)):
        name = f"IMG_{i:04d}.jpg"
        Image.fromarray(render(pts, cols, R, t, f, w, h)).save(img_dir / name, quality=95)
        shots.append({"file": f"Images/{name}", "gravity": camera_gravity_to_device(R)})
    if app_format:
        meta = {"app": "Scan3D Capture", "mode": "guided", "device": "synthetic", "shots": shots}
        (out / "capture.json").write_text(json.dumps(meta, indent=2))
    return {"object": obj, "focal": f}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--views", type=int, default=36)
    ap.add_argument("--arc", type=float, default=360.0, help="周回する角度 (度)。180 で片側だけ")
    ap.add_argument("--app-format", action="store_true", help="iPhone アプリと同じ構成 (重力データつき) で出力")
    a = ap.parse_args()
    generate(a.out, a.views, arc_degrees=a.arc, app_format=a.app_format)
    print("generated", a.views, "images in", a.out)


if __name__ == "__main__":
    main()
