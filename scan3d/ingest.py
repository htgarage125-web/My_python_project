"""iPhoneの写真・動画を取り込み、復元に適した JPEG 群に整える。

- HEIC/HEIF (iPhone標準形式) を JPEG に変換
- EXIFの回転情報を画素に反映 (縦撮り写真の向きを正しくする)
- 長辺を指定ピクセルに縮小 (処理速度とメモリのため)
- ブレ・ピンボケ画像を除外 (ラプラシアン分散による鮮鋭度判定)
- 動画 (.mov/.mp4) からは一定間隔でフレームを抜き出す
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from .log import log

try:  # iPhoneのHEICを読めるようにする
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover
    pillow_heif = None

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp"}
VIDEO_EXTS = {".mov", ".mp4", ".m4v"}


@dataclass
class IngestedImage:
    source: str
    name: str
    width: int
    height: int
    sharpness: float
    kept: bool


def sharpness_score(gray: np.ndarray) -> float:
    """ラプラシアン分散。大きいほどシャープ。解像度依存を減らすため 1000px 基準で計算。"""
    h, w = gray.shape[:2]
    scale = 1000.0 / max(h, w)
    if scale < 1.0:
        gray = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _collect_inputs(inputs: list[Path]) -> tuple[list[Path], list[Path]]:
    images, videos = [], []
    for p in inputs:
        files = sorted(p.rglob("*")) if p.is_dir() else [p]
        for f in files:
            ext = f.suffix.lower()
            if ext in IMAGE_EXTS:
                images.append(f)
            elif ext in VIDEO_EXTS:
                videos.append(f)
    return images, videos


def _resize(img: Image.Image, max_size: int) -> Image.Image:
    if max_size and max(img.size) > max_size:
        img = img.copy()
        img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    return img


def _load_image(path: Path) -> tuple[Image.Image, bytes | None]:
    img = Image.open(path)
    exif = img.getexif()
    img = ImageOps.exif_transpose(img)  # 回転を画素に焼き込む
    if exif is not None and len(exif):
        exif[0x0112] = 1  # Orientation = 正立 (二重回転を防ぐ)
        exif_bytes = exif.tobytes()
    else:
        exif_bytes = None
    return img.convert("RGB"), exif_bytes


def extract_video_frames(video: Path, every_sec: float = 0.5) -> list[Image.Image]:
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError(f"動画を開けません: {video} (HEVCの場合は 'ffmpeg -i in.mov -c:v libx264 out.mp4' で変換してください)")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, int(round(fps * every_sec)))
    frames, idx = [], 0
    while True:
        ok = cap.grab()
        if not ok:
            break
        if idx % step == 0:
            ok, bgr = cap.retrieve()
            if ok:
                frames.append(Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)))
        idx += 1
    cap.release()
    return frames


def ingest(
    inputs: list[Path],
    out_dir: Path,
    max_size: int = 2000,
    blur_ratio: float = 0.35,
    video_every_sec: float = 0.5,
) -> list[IngestedImage]:
    """入力を out_dir に JPEG として書き出す。

    blur_ratio: 鮮鋭度が中央値 × この値 未満の画像を「ブレ」として除外する。0で無効。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    image_paths, video_paths = _collect_inputs(inputs)
    if not image_paths and not video_paths:
        raise FileNotFoundError("入力に画像/動画が見つかりません: " + ", ".join(map(str, inputs)))

    candidates: list[tuple[str, Image.Image, bytes | None]] = []
    for p in image_paths:
        try:
            img, exif = _load_image(p)
        except Exception as e:  # 壊れたファイルはスキップ
            log.warning("読み込み失敗のためスキップ: %s (%s)", p, e)
            continue
        candidates.append((str(p), _resize(img, max_size), exif))
    for v in video_paths:
        frames = extract_video_frames(v, video_every_sec)
        log.info("動画 %s から %d フレーム抽出", v.name, len(frames))
        for i, fr in enumerate(frames):
            candidates.append((f"{v}#{i}", _resize(fr, max_size), None))

    scores = [sharpness_score(cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY)) for _, im, _ in candidates]
    threshold = float(np.median(scores)) * blur_ratio if blur_ratio > 0 and scores else -1.0

    results: list[IngestedImage] = []
    for i, ((src, im, exif), score) in enumerate(zip(candidates, scores)):
        name = f"img_{i:04d}.jpg"
        kept = score >= threshold
        if kept:
            kwargs = {"quality": 95}
            if exif:
                kwargs["exif"] = exif
            im.save(out_dir / name, "JPEG", **kwargs)
        results.append(IngestedImage(src, name, im.width, im.height, round(score, 2), kept))

    kept_n = sum(r.kept for r in results)
    log.info("取り込み: %d 枚中 %d 枚を使用 (ブレ除外 %d 枚)", len(results), kept_n, len(results) - kept_n)
    (out_dir / "ingest_report.json").write_text(
        json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2)
    )
    if kept_n < 3:
        raise RuntimeError("使用可能な画像が3枚未満です。もっと多くの角度から撮影してください。")
    return results
