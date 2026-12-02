"""動作確認用: 模様つきの物体を机の上に置き、周りを回って撮影したような合成写真を作る。

    python -m scan3d.synthetic demo_photos --views 36
"""

from __future__ import annotations

import argparse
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


def generate(out: Path, views: int = 36, w: int = 800, h: int = 600, seed: int = 0) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    pts, cols, obj = make_scene(seed=seed)
    f = 1.2 * max(w, h)  # COLMAP がEXIF無し時に仮定する焦点距離と同じ
    target = np.array([0.0, 0.0, 0.4])
    for i in range(views):
        ring = i % 2
        ang = 2 * np.pi * i / views
        r, zc = (2.6, 1.0) if ring == 0 else (2.4, 1.9)
        eye = np.array([r * np.cos(ang), r * np.sin(ang), zc])
        R, t = look_at(eye, target)
        Image.fromarray(render(pts, cols, R, t, f, w, h)).save(out / f"IMG_{i:04d}.jpg", quality=95)
    return {"object": obj, "focal": f}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--views", type=int, default=36)
    a = ap.parse_args()
    generate(a.out, a.views)
    print("generated", a.views, "images in", a.out)


if __name__ == "__main__":
    main()
