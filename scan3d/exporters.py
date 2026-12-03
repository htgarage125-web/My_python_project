"""ソフト別の書き出しプリセット。

内部表現: Z-up, 単位 mm, 頂点カラー (任意)。

| ソフト      | 形式               | 座標系 / 単位       | 備考                                             |
|-------------|--------------------|---------------------|--------------------------------------------------|
| Blender     | .glb / .ply / .obj | m (Blender標準)     | 頂点カラーつき。import_blender.py で即マテリアル化 |
| Fusion 360  | .stl / .obj        | mm                  | BRep変換用に 1万面以下の軽量版も出力             |
| ZBrush      | .obj               | Y-up                | ポリペイント(#MRGB)として色を埋め込み            |
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh

from .log import log
from .mesh_ops import decimate, has_vertex_colors

Z_UP_TO_Y_UP = trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0])  # (x, y, z) -> (x, z, -y)

TARGETS = ("blender", "fusion360", "zbrush")


@dataclass
class ExportOptions:
    blender_faces: int = 300_000
    fusion_faces: int = 200_000
    fusion_brep_faces: int = 10_000  # Fusion の「メッシュ→ソリッド変換」向け上限目安
    zbrush_faces: int = 1_000_000
    fusion_up: str = "z"  # Fusion の設定 (環境設定 > 一般 > デフォルトのモデリング方向) に合わせる


def _copy(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    return mesh.copy()


def write_obj_plain(mesh: trimesh.Trimesh, path: Path, polypaint: bool = False) -> None:
    """標準的なOBJを書く。polypaint=True で ZBrush の #MRGB ブロックに頂点カラーを入れる。"""
    v = mesh.vertices
    f = mesh.faces + 1
    with open(path, "w", encoding="ascii", newline="\n") as fp:
        fp.write("# scan3d export\n")
        np.savetxt(fp, v, fmt="v %.6f %.6f %.6f")
        if polypaint and has_vertex_colors(mesh):
            rgb = mesh.visual.vertex_colors[:, :3].astype(np.uint32)
            words = np.char.mod("ff%06x", (rgb[:, 0] << 16) | (rgb[:, 1] << 8) | rgb[:, 2])
            for i in range(0, len(words), 64):  # ZBrush仕様: 1行に最大64頂点
                fp.write("#MRGB " + "".join(words[i : i + 64]) + "\n")
        np.savetxt(fp, f, fmt="f %d %d %d")


def export_blender(mesh: trimesh.Trimesh, out: Path, opt: ExportOptions) -> list[Path]:
    m = decimate(_copy(mesh), opt.blender_faces)
    m.apply_scale(0.001)  # mm -> m
    files = []
    ply = out / "model.ply"  # Blender の PLY インポートは Z-up のまま読む
    m.export(ply, file_type="ply")
    files.append(ply)
    y = _copy(m)
    y.apply_transform(Z_UP_TO_Y_UP)  # glTF / OBJ は Y-up が標準
    glb = out / "model.glb"
    y.export(glb, file_type="glb")
    files.append(glb)
    obj = out / "model.obj"
    obj.write_text(trimesh.exchange.obj.export_obj(y, include_color=has_vertex_colors(y), include_normals=True))
    files.append(obj)
    script = out / "import_blender.py"
    script.write_text(BLENDER_SCRIPT)
    files.append(script)
    return files


def export_fusion(mesh: trimesh.Trimesh, out: Path, opt: ExportOptions) -> list[Path]:
    files = []
    base = _copy(mesh)
    if opt.fusion_up == "y":
        base.apply_transform(Z_UP_TO_Y_UP)
    full = decimate(_copy(base), opt.fusion_faces)
    p = out / "model_mm.stl"
    full.export(p, file_type="stl")
    files.append(p)
    p = out / "model_mm.obj"
    write_obj_plain(full, p)
    files.append(p)
    light = decimate(_copy(base), opt.fusion_brep_faces)
    p = out / f"model_mm_{opt.fusion_brep_faces // 1000}k_for_brep.stl"
    light.export(p, file_type="stl")
    files.append(p)
    return files


def export_zbrush(mesh: trimesh.Trimesh, out: Path, opt: ExportOptions) -> list[Path]:
    m = decimate(_copy(mesh), opt.zbrush_faces)
    m.apply_transform(Z_UP_TO_Y_UP)
    p = out / "model_polypaint.obj"
    write_obj_plain(m, p, polypaint=True)
    return [p]


EXPORTERS = {"blender": export_blender, "fusion360": export_fusion, "zbrush": export_zbrush}


def export_all(mesh: trimesh.Trimesh, out_dir: Path, targets=TARGETS, opt: ExportOptions | None = None) -> dict:
    opt = opt or ExportOptions()
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    for t in targets:
        d = out_dir / t
        d.mkdir(exist_ok=True)
        files = EXPORTERS[t](mesh, d, opt)
        result[t] = [str(f.relative_to(out_dir)) for f in files]
        log.info("書き出し [%s]: %s", t, ", ".join(f.name for f in files))
    info = {
        "units": "mm",
        "size_mm": [round(float(x), 2) for x in mesh.extents],
        "faces": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "watertight": bool(mesh.is_watertight),
        "vertex_colors": has_vertex_colors(mesh),
        "files": result,
    }
    (out_dir / "model_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2))
    (out_dir / "HOW_TO_OPEN.md").write_text(HOW_TO_OPEN.format(**{k: info[k] for k in ("size_mm", "faces")}))
    return info


BLENDER_SCRIPT = '''"""Blender で実行: スキャンモデルを読み込み、頂点カラーをマテリアルに接続する。

使い方:
  blender --python import_blender.py
  または Blender の Scripting タブでこのファイルを開いて「実行」
"""
import os
import bpy

here = os.path.dirname(os.path.abspath(__file__))
path = os.path.join(here, "model.ply")
if hasattr(bpy.ops.wm, "ply_import"):
    bpy.ops.wm.ply_import(filepath=path)
else:  # Blender 3.x
    bpy.ops.import_mesh.ply(filepath=path)
obj = bpy.context.selected_objects[0]
obj.name = "Scan"

mat = bpy.data.materials.new("ScanMaterial")
mat.use_nodes = True
nodes, links = mat.node_tree.nodes, mat.node_tree.links
bsdf = nodes.get("Principled BSDF")
if obj.data.color_attributes:
    attr = nodes.new("ShaderNodeVertexColor")
    attr.layer_name = obj.data.color_attributes[0].name
    links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
bsdf.inputs["Roughness"].default_value = 0.8
obj.data.materials.append(mat)
bpy.ops.object.shade_smooth()
print("Scan imported:", obj.dimensions)
'''

HOW_TO_OPEN = """# スキャンモデルの開き方

サイズ: {size_mm} mm (X, Y, Z) / 面数: {faces}

## Blender (`blender/`)
- いちばん簡単: `model.glb` を ファイル > インポート > glTF 2.0
- 色をそのまま使う: Scripting タブで `import_blender.py` を開いて実行 (`model.ply` を読み、頂点カラーをマテリアルに接続)
- 単位はメートル (Blender標準)。

## Fusion 360 (`fusion360/`)
- 挿入 > メッシュを挿入 で `model_mm.stl` を選び、単位を「ミリメートル」に。
- ソリッドに変換したい場合は軽量版 `*_for_brep.stl` を使い、メッシュ > 変更 > メッシュを変換。
  穴があると変換できないため、`scan3d` 実行時に `--watertight` を付けて閉じたメッシュにしておくのがおすすめ。
  (面数が多いと変換できない/非常に重くなるため)
- 向きが寝ている場合はメッシュ挿入ダイアログの「上方向を反転」を使うか、`scan3d export --fusion-up y` で再出力。

## ZBrush (`zbrush/`)
- Tool > Import で `model_polypaint.obj` を読み込み、キャンバスにドラッグして Edit モード (T)。
- 色はポリペイントとして入っています (Tool > Polypaint > Colorize を ON)。
- スカルプト前に DynaMesh / ZRemesher でトポロジーを整えるのがおすすめ。
"""
