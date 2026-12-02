"""合成写真で 写真→SfM→密復元→メッシュ→書き出し を通しで確認 (数分かかる)。

    SCAN3D_E2E=1 pytest tests/test_e2e.py
"""
import json
import os

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("SCAN3D_E2E"), reason="SCAN3D_E2E=1 で実行")


def test_photos_to_models(tmp_path):
    from scan3d.cli import main
    from scan3d.synthetic import generate

    generate(tmp_path / "photos", views=24, w=640, h=480)
    rc = main(["run", str(tmp_path / "photos"), "-o", str(tmp_path / "out"), "--size", "120mm", "--depth", "8"])
    assert rc == 0
    info = json.loads((tmp_path / "out/model_info.json").read_text())
    assert max(info["size_mm"]) == pytest.approx(120)
    assert info["faces"] > 10_000
    assert info["vertex_colors"]
    # 真値: 最長辺 1.15 に対し 高さ 1.0 → 約 104mm。床除去・上面の欠けを考慮し緩めに判定
    assert 80 < info["size_mm"][2] < 115
    for t in ("blender", "fusion360", "zbrush"):
        for f in info["files"][t]:
            assert (tmp_path / "out" / f).stat().st_size > 0
