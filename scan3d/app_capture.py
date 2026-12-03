"""iPhone アプリ (Scan3D Capture) の撮影データを読み込む。

アプリの「PC に送る」で作られる zip、またはそれを展開したフォルダ:

    Images/IMG_0001.HEIC ...
    capture.json   (各写真の向き・重力、利用者が入力した実寸など)
    Model/         (端末上で3D化した場合の model.usdz / model.obj)
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from .log import log


def expand_inputs(inputs: list[Path], work: Path) -> list[Path]:
    """zip は work 配下に展開し、そのフォルダに置き換える。"""
    out = []
    for p in inputs:
        if p.is_file() and p.suffix.lower() == ".zip":
            dest = work / "input" / p.stem
            shutil.rmtree(dest, ignore_errors=True)
            dest.mkdir(parents=True)
            with zipfile.ZipFile(p) as zf:
                for member in zf.infolist():
                    target = (dest / member.filename).resolve()
                    if not target.is_relative_to(dest.resolve()):  # zip slip 対策
                        raise ValueError(f"zip 内に不正なパスがあります: {member.filename}")
                zf.extractall(dest)
            log.info("zip を展開: %s", p.name)
            out.append(dest)
        else:
            out.append(p)
    return out


def find_captures(inputs: list[Path]) -> list[tuple[dict, Path]]:
    """入力中の capture.json をすべて探す。(内容, そのフォルダ) のリスト。"""
    found = []
    for p in inputs:
        if not p.is_dir():
            continue
        for f in [p / "capture.json", *sorted(p.glob("*/capture.json"))]:
            if f.is_file():
                try:
                    found.append((json.loads(f.read_text(encoding="utf-8")), f.parent))
                except (OSError, json.JSONDecodeError) as e:
                    log.warning("capture.json を読めません: %s", e)
    return found


def find_capture_json(inputs: list[Path]) -> dict | None:
    found = find_captures(inputs)
    return found[0][0] if found else None


def gravity_by_source(inputs: list[Path]) -> dict[str, list[float]]:
    """写真ファイルの絶対パス → 撮影時の重力ベクトル (端末座標, 単位 G)。"""
    out: dict[str, list[float]] = {}
    for meta, root in find_captures(inputs):
        for shot in meta.get("shots", []):
            g, f = shot.get("gravity"), shot.get("file")
            if f and isinstance(g, list) and len(g) == 3:
                out[str((root / f).resolve())] = [float(v) for v in g]
    return out


def image_inputs(inputs: list[Path]) -> list[Path]:
    """アプリのフォルダなら Images/ だけを対象にする (Model/ のテクスチャ画像を写真と誤認しないため)。"""
    out = []
    for p in inputs:
        if p.is_dir() and (p / "Images").is_dir() and (p / "capture.json").is_file():
            out.append(p / "Images")
        elif p.is_dir():
            nested = [d for d in p.iterdir() if d.is_dir() and (d / "Images").is_dir() and (d / "capture.json").is_file()]
            if nested:
                out.extend(d / "Images" for d in nested)
            else:
                out.append(p)
        else:
            out.append(p)
    return out
