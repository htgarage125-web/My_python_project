"""コマンドライン: scan3d run / import / ingest / methods"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

from .exporters import TARGETS, ExportOptions
from .log import log, setup

UP = {"z": [0, 0, 1], "y": [0, 1, 0]}


def _targets(text: str) -> tuple[str, ...]:
    items = tuple(t.strip().lower() for t in text.split(",") if t.strip())
    alias = {"fusion": "fusion360", "f360": "fusion360"}
    items = tuple(alias.get(t, t) for t in items)
    bad = [t for t in items if t not in TARGETS]
    if bad:
        raise argparse.ArgumentTypeError(f"不明な出力先: {bad}  (選択肢: {', '.join(TARGETS)})")
    return items


def _add_output_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("-o", "--output", type=Path, default=Path("output"), help="出力フォルダ (既定: output)")
    p.add_argument("--size", help="最長辺の実寸 (例: 120mm, 15cm)。写真だけだと実寸が分からないので指定推奨")
    p.add_argument("--height", help="高さの実寸 (例: 80mm)。--size の代わりに使える")
    p.add_argument("--targets", type=_targets, default=TARGETS, help="blender,fusion360,zbrush (カンマ区切り)")
    p.add_argument("--max-faces", type=int, default=1_000_000, help="マスターメッシュの最大面数")
    p.add_argument("--fusion-faces", type=int, default=200_000)
    p.add_argument("--fusion-brep-faces", type=int, default=10_000, help="Fusionでソリッド化する軽量版の面数")
    p.add_argument("--fusion-up", choices=["z", "y"], default="z", help="Fusion 360 の上方向設定に合わせる")
    p.add_argument("--blender-faces", type=int, default=300_000)
    p.add_argument("--zbrush-faces", type=int, default=1_000_000)
    p.add_argument("--watertight", action="store_true",
                   help="穴のない閉じたメッシュにする (3Dプリント・Fusion 360 でソリッド化する場合)")
    p.add_argument("--watertight-resolution", type=int, default=256,
                   help="閉じる処理の細かさ (最長辺の分割数。大きいほど細かく遅い)")


def _process_opts(a):
    from .pipeline import ProcessOptions

    return ProcessOptions(
        size=a.size, height=a.height, max_faces=a.max_faces, targets=a.targets,
        source_unit=getattr(a, "unit", None),
        watertight=a.watertight, watertight_resolution=a.watertight_resolution,
        export=ExportOptions(
            blender_faces=a.blender_faces, fusion_faces=a.fusion_faces,
            fusion_brep_faces=a.fusion_brep_faces, zbrush_faces=a.zbrush_faces, fusion_up=a.fusion_up,
        ),
    )


def cmd_run(a) -> None:
    from .pipeline import ReconstructOptions, run

    ropt = ReconstructOptions(
        method=a.method, matcher=a.matcher, poisson_depth=a.depth, remove_ground=not a.keep_ground,
        crop_radius_scale=a.crop_scale, max_image_size=a.max_image_size, blur_ratio=a.blur_ratio,
    )
    from .app_capture import expand_inputs, find_capture_json, gravity_by_source, image_inputs

    work = a.work or (a.output / "_work")
    inputs = expand_inputs(a.inputs, work)
    capture = find_capture_json(inputs)
    if capture:
        log.info("iPhone アプリの撮影データ: %d 枚 (%s)", len(capture.get("shots", [])), capture.get("device", "?"))
        size = capture.get("realSizeMillimeters")
        if size and not a.size and not a.height:
            a.size = f"{size}mm"
            log.info("アプリで入力された実寸を使用: 最長辺 %s mm", size)
        ropt.gravity_by_source = gravity_by_source(inputs)
    run(image_inputs(inputs), a.output, work, ropt, _process_opts(a))


def cmd_import(a) -> None:
    from .mesh_ops import load_mesh
    from .pipeline import process_and_export

    mesh = load_mesh(a.mesh)
    log.info("読み込み: %s (%d 面)", a.mesh, len(mesh.faces))
    up = np.array(UP[a.up], dtype=float)
    if a.mesh.suffix.lower() in {".usdz", ".usd", ".usda", ".usdc"}:
        up = np.array(UP["z"], dtype=float)  # 読み込み時に Z-up へ変換済み
    process_and_export(mesh, up, a.output, _process_opts(a))


def cmd_ingest(a) -> None:
    from .ingest import ingest

    ingest(a.inputs, a.output, max_size=a.max_image_size, blur_ratio=a.blur_ratio)


def cmd_methods(a) -> None:
    from .reconstruct import object_capture
    from .reconstruct.dense import available_methods

    methods = (["object-capture"] if object_capture.is_available() else []) + available_methods()
    print("利用可能な復元方式 (上ほど高品質, auto は先頭を使用):")
    for m in methods:
        print("  -", m)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="scan3d", description="iPhoneの写真から3Dモデルを作り Blender / Fusion 360 / ZBrush 用に書き出す")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="写真/動画 → 3Dモデル → 各ソフト用ファイル (通し実行)")
    r.add_argument("inputs", type=Path, nargs="+", help="写真フォルダ, 写真ファイル, 動画 (.mov/.mp4), iPhoneアプリの zip")
    _add_output_args(r)
    r.add_argument("--work", type=Path, help="中間ファイルの置き場 (既定: <output>/_work)")
    r.add_argument("--method", default="auto",
                   choices=["auto", "object-capture", "colmap-cuda", "openmvs", "cpu-stereo", "sparse"])
    r.add_argument("--matcher", default="auto", choices=["auto", "exhaustive", "sequential"])
    r.add_argument("--depth", type=int, default=9, help="Poisson の細かさ (8=粗い/速い, 10=細かい/遅い)")
    r.add_argument("--keep-ground", action="store_true", help="床面を除去しない")
    r.add_argument("--crop-scale", type=float, default=1.0, help="被写体切り出し半径の倍率")
    r.add_argument("--max-image-size", type=int, default=1600)
    r.add_argument("--blur-ratio", type=float, default=0.35, help="ブレ判定のしきい値 (0で無効)")
    r.set_defaults(func=cmd_run)

    i = sub.add_parser("import", help="iPhoneスキャンアプリ等のメッシュ (OBJ/PLY/STL/GLB/USDZ) を整えて書き出す")
    i.add_argument("mesh", type=Path)
    _add_output_args(i)
    i.add_argument("--unit", choices=["mm", "cm", "m", "in"], default="m",
                   help="元ファイルの単位 (iPhoneのLiDARアプリは通常 m)。--size 指定時は無視")
    i.add_argument("--up", choices=["y", "z"], default="y", help="元ファイルの上方向 (OBJ/GLBは通常 y)")
    i.set_defaults(func=cmd_import)

    g = sub.add_parser("ingest", help="写真の取り込みとブレチェックだけ行う")
    g.add_argument("inputs", type=Path, nargs="+")
    g.add_argument("-o", "--output", type=Path, default=Path("images"))
    g.add_argument("--max-image-size", type=int, default=1600)
    g.add_argument("--blur-ratio", type=float, default=0.35)
    g.set_defaults(func=cmd_ingest)

    m = sub.add_parser("methods", help="この環境で使える復元方式を表示")
    m.set_defaults(func=cmd_methods)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    setup(a.verbose)
    try:
        a.func(a)
    except (RuntimeError, ValueError, FileNotFoundError) as e:
        log.error("%s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
