import numpy as np
import pytest
import trimesh
from PIL import Image

from scan3d import mesh_ops
from scan3d.cli import main
from scan3d.exporters import ExportOptions, export_all, write_obj_plain
from scan3d.ingest import ingest


def colored_box(extents=(0.2, 0.1, 0.05)):
    m = trimesh.creation.box(extents=extents)
    m = m.subdivide().subdivide()
    m.visual.vertex_colors = np.tile([200, 100, 50, 255], (len(m.vertices), 1)).astype(np.uint8)
    return m


@pytest.mark.parametrize("text,mm", [("120mm", 120), ("12cm", 120), ("0.12m", 120), ("2in", 50.8), ("80", 80)])
def test_parse_length(text, mm):
    assert mesh_ops.parse_length_mm(text) == pytest.approx(mm)


def test_parse_length_invalid():
    with pytest.raises(ValueError):
        mesh_ops.parse_length_mm("abc")


def test_scale_and_center():
    m = colored_box()
    mesh_ops.scale_to_size(m, longest_mm=100)
    assert m.extents.max() == pytest.approx(100)
    m = mesh_ops.center_on_ground(m)
    lo, hi = m.bounds
    assert lo[2] == pytest.approx(0)
    assert (lo[:2] + hi[:2]) == pytest.approx([0, 0])


def test_scale_source_unit_m():
    m = colored_box()
    mesh_ops.scale_to_size(m, source_unit="m")
    assert m.extents.max() == pytest.approx(200)


def test_align_up_y_to_z():
    m = trimesh.creation.box(extents=(1, 5, 1))  # Y方向に長い
    mesh_ops.align_up(m, np.array([0, 1, 0]))
    assert np.argmax(m.extents) == 2


def test_clean_removes_small_fragments():
    big = trimesh.creation.icosphere(subdivisions=3)
    small = trimesh.creation.icosphere(subdivisions=0, radius=0.01)
    small.apply_translation([5, 0, 0])
    m = mesh_ops.clean(trimesh.util.concatenate([big, small]))
    assert len(m.split(only_watertight=False, repair=False)) == 1


def test_decimate_keeps_colors():
    m = trimesh.creation.icosphere(subdivisions=4)
    m.visual.vertex_colors = np.tile([10, 20, 30, 255], (len(m.vertices), 1)).astype(np.uint8)
    out = mesh_ops.decimate(m, 200)
    assert len(out.faces) <= 220
    assert mesh_ops.has_vertex_colors(out)
    assert (out.visual.vertex_colors[:, :3] == [10, 20, 30]).all()


def test_zbrush_polypaint(tmp_path):
    m = colored_box()
    p = tmp_path / "z.obj"
    write_obj_plain(m, p, polypaint=True)
    lines = p.read_text().splitlines()
    mrgb = [l for l in lines if l.startswith("#MRGB ")]
    total = sum(len(l[6:]) // 8 for l in mrgb)
    assert total == len(m.vertices)
    assert all(len(l[6:]) <= 64 * 8 for l in mrgb)
    assert mrgb[0][6:14] == "ffc86432"  # mask ff, RGB(200,100,50)
    loaded = trimesh.load(p, process=False)
    assert len(loaded.faces) == len(m.faces)


def test_export_all_units_and_axes(tmp_path):
    m = trimesh.creation.box(extents=(30, 20, 100))  # mm, Z-up で背が高い
    m.apply_translation([0, 0, 50])
    info = export_all(m, tmp_path, opt=ExportOptions(fusion_brep_faces=8))
    glb = trimesh.load(tmp_path / "blender/model.glb", force="mesh")
    assert glb.extents[1] == pytest.approx(0.1)  # Y-up, m
    ply = trimesh.load(tmp_path / "blender/model.ply")
    assert ply.extents[2] == pytest.approx(0.1)  # Z-up, m
    stl = trimesh.load(tmp_path / "fusion360/model_mm.stl")
    assert stl.extents[2] == pytest.approx(100)  # mm, Z-up
    zb = trimesh.load(tmp_path / "zbrush/model_polypaint.obj", process=False)
    assert zb.extents[1] == pytest.approx(100)  # Y-up
    assert (tmp_path / "HOW_TO_OPEN.md").exists()
    assert info["size_mm"] == [30, 20, 100]


def test_cli_import(tmp_path):
    src = colored_box(extents=(0.2, 0.05, 0.1))  # m, Y-up想定のファイル
    src.export(tmp_path / "scan.glb")
    rc = main(["import", str(tmp_path / "scan.glb"), "-o", str(tmp_path / "out"), "--targets", "fusion"])
    assert rc == 0
    stl = trimesh.load(tmp_path / "out/fusion360/model_mm.stl")
    assert stl.extents.max() == pytest.approx(200, rel=1e-3)
    assert not (tmp_path / "out/zbrush").exists()


def _noise_image(w, h, seed, blur=0):
    rng = np.random.default_rng(seed)
    arr = (rng.uniform(size=(h // 8, w // 8, 3)) * 255).astype(np.uint8)
    img = Image.fromarray(arr).resize((w, h), Image.Resampling.NEAREST)
    if blur:
        from PIL import ImageFilter

        img = img.filter(ImageFilter.GaussianBlur(blur))
    return img


def test_ingest_heic_rotation_and_blur(tmp_path):
    import pillow_heif

    src = tmp_path / "src"
    src.mkdir()
    for i in range(4):
        _noise_image(400, 300, i).save(src / f"a{i}.jpg")
    _noise_image(400, 300, 9, blur=8).save(src / "blurry.jpg")
    # 縦向き(Orientation=6)のHEIC
    img = _noise_image(400, 300, 5)
    exif = Image.Exif()
    exif[0x0112] = 6
    pillow_heif.from_pillow(img).save(src / "portrait.heic", exif=exif.tobytes())

    res = ingest([src], tmp_path / "out", max_size=1000)
    by_src = {r.source.split("/")[-1]: r for r in res}
    assert not by_src["blurry.jpg"].kept
    assert by_src["portrait.heic"].kept
    assert (by_src["portrait.heic"].width, by_src["portrait.heic"].height) == (300, 400)
    assert len(list((tmp_path / "out").glob("*.jpg"))) == 5


def test_app_capture_zip(tmp_path):
    import json
    import zipfile

    from scan3d.app_capture import expand_inputs, find_capture_json, image_inputs

    z = tmp_path / "scan3d-20261202-153000.zip"
    with zipfile.ZipFile(z, "w") as zf:
        # NSFileCoordinator の zip はトップにフォルダ名が入る
        zf.writestr("export-x/Images/IMG_0001.HEIC", b"x")
        zf.writestr("export-x/Model/texture.png", b"x")
        zf.writestr("export-x/capture.json", json.dumps({"device": "iPhone15,2", "realSizeMillimeters": 85.0, "shots": [{}]}))
    inputs = expand_inputs([z], tmp_path / "work")
    meta = find_capture_json(inputs)
    assert meta["realSizeMillimeters"] == 85.0
    imgs = image_inputs(inputs)
    assert len(imgs) == 1 and imgs[0].name == "Images" and (imgs[0] / "IMG_0001.HEIC").exists()


def test_app_capture_zip_slip(tmp_path):
    import zipfile

    from scan3d.app_capture import expand_inputs

    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../evil.txt", b"x")
    with pytest.raises(ValueError):
        expand_inputs([z], tmp_path / "work")


def _angle_deg(a, b):
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b) / np.linalg.norm(a) / np.linalg.norm(b), -1, 1))))


@pytest.mark.parametrize("arc", [360.0, 120.0])
def test_up_from_gravity_matches_truth(arc):
    from scan3d.reconstruct.sfm import up_from_camera_axes, up_from_gravity
    from scan3d.synthetic import camera_gravity_to_device, orbit_poses

    rots = [R for R, _ in orbit_poses(12, arc)]
    grav = [camera_gravity_to_device(R) for R in rots]
    truth = np.array([0.0, 0.0, 1.0])
    assert _angle_deg(up_from_gravity(rots, grav), truth) < 1e-6
    # ワールド座標を任意に回転しても (SfM の座標系は任意) 正しく追従する
    Q = trimesh.transformations.random_rotation_matrix(np.random.default_rng(1).random(3))[:3, :3]
    rots_q = [R @ Q.T for R in rots]
    assert _angle_deg(up_from_gravity(rots_q, grav), Q @ truth) < 1e-6
    if arc < 360:  # 片側だけの撮影では、カメラの向きからの推定は傾く
        assert _angle_deg(up_from_camera_axes(rots), truth) > 5


def test_device_gravity_portrait_upright():
    from scan3d.reconstruct.sfm import device_gravity_to_camera

    # 縦持ちで正面を向いた iPhone: 重力は端末の -y → 画像では下 (+y)
    assert device_gravity_to_camera([0, -1, 0]) == pytest.approx([0, 1, 0])
    # 真下を撮る (画面が上向き): 重力は端末の -z → カメラの前方 (+z)
    assert device_gravity_to_camera([0, 0, -1]) == pytest.approx([0, 0, 1])


def test_gravity_by_source(tmp_path):
    import json

    from scan3d.app_capture import gravity_by_source

    (tmp_path / "Images").mkdir()
    (tmp_path / "capture.json").write_text(json.dumps({"shots": [
        {"file": "Images/IMG_0001.HEIC", "gravity": [0, -1, 0]},
        {"file": "Images/IMG_0002.HEIC"},
    ]}))
    g = gravity_by_source([tmp_path])
    assert g == {str((tmp_path / "Images/IMG_0001.HEIC").resolve()): [0.0, -1.0, 0.0]}


def test_make_watertight_open_bowl():
    bowl = trimesh.creation.icosphere(subdivisions=4, radius=50)
    bowl.update_faces(bowl.vertices[bowl.faces].mean(1)[:, 2] > 0)  # 底が開いた半球の殻
    bowl.remove_unreferenced_vertices()
    bowl.visual.vertex_colors = np.tile([200, 50, 50, 255], (len(bowl.vertices), 1)).astype(np.uint8)
    bowl = mesh_ops.center_on_ground(bowl)
    assert not bowl.is_watertight
    w = mesh_ops.make_watertight(bowl, resolution=96)
    assert w.is_watertight
    assert w.volume == pytest.approx(2 / 3 * np.pi * 50**3, rel=0.1)  # 中身まで埋まった半球
    assert w.extents == pytest.approx([100, 100, 50], abs=3)
    assert mesh_ops.has_vertex_colors(w)


def test_cli_import_watertight(tmp_path):
    src = trimesh.creation.box(extents=(0.1, 0.05, 0.08))
    src.update_faces(src.face_normals[:, 1] > -0.5)  # 底 (Y-up の -Y 面) を開ける
    src.export(tmp_path / "scan.obj")
    rc = main(["import", str(tmp_path / "scan.obj"), "-o", str(tmp_path / "out"),
               "--targets", "fusion360", "--watertight", "--watertight-resolution", "96"])
    assert rc == 0
    stl = trimesh.load(tmp_path / "out/fusion360/model_mm.stl")
    assert stl.is_watertight
    import json

    assert json.loads((tmp_path / "out/model_info.json").read_text())["watertight"] is True
