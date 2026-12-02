"""macOS (Apple Silicon) の Object Capture (RealityKit PhotogrammetrySession) を使う高品質ルート。

iPhone の写真 (深度・重力情報入りHEIC) をもっとも活かせる方法。
tools/ObjectCapture/ の Swift ツールをビルドして使う。
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

from ..log import log

TOOL_NAME = "scan3d-objcap"
REPO_TOOL = Path(__file__).resolve().parents[2] / "tools" / "ObjectCapture"


def find_tool() -> str | None:
    found = shutil.which(TOOL_NAME)
    if found:
        return found
    built = REPO_TOOL / ".build" / "release" / TOOL_NAME
    return str(built) if built.exists() else None


def is_available() -> bool:
    return platform.system() == "Darwin" and find_tool() is not None


def run_object_capture(image_dir: Path, out_dir: Path, detail: str = "medium") -> Path:
    """写真フォルダから OBJ (+MTL+テクスチャ) を生成し、OBJ のパスを返す。

    image_dir は「元の HEIC が入ったフォルダ」を推奨 (深度・重力データが使われ精度が上がる)。
    """
    tool = find_tool()
    if platform.system() != "Darwin" or tool is None:
        raise RuntimeError(
            "Object Capture は macOS 12+ (Apple Silicon 推奨) 専用です。"
            f"`cd {REPO_TOOL} && swift build -c release` でビルドしてください。"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    log.info("Object Capture で復元中 (detail=%s)...", detail)
    subprocess.run([tool, str(image_dir), str(out_dir), "--detail", detail], check=True)
    objs = sorted(out_dir.glob("*.obj"))
    if not objs:
        raise RuntimeError("Object Capture の出力 OBJ が見つかりません")
    return objs[0]
