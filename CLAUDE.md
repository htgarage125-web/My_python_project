# CLAUDE.md

iPhone で撮った写真から3Dモデルを作り、Blender / Fusion 360 / ZBrush 向けに書き出すプロジェクト。
利用者とのやり取りは日本語。進捗・未確認事項・次の作業は [docs/HANDOFF.md](docs/HANDOFF.md) を最初に読むこと。

## 構成

- `scan3d/` — PC 側の Python パイプライン (CLI: `scan3d`)
  - `ingest.py` 写真取り込み → `reconstruct/sfm.py` (pycolmap) → `reconstruct/dense.py` → `reconstruct/meshing.py` → `mesh_ops.py` → `exporters.py`
  - `pipeline.py` が全体をつなぐ。`cli.py` がコマンド (`run` / `import` / `ingest` / `methods`)
  - `app_capture.py` は iPhone アプリの zip / capture.json の読み込み
  - `synthetic.py` は動作確認用の合成写真ジェネレーター
- `ios/Scan3DCapture/` — 撮影ガイド iPhone アプリ (SwiftUI, iOS 17+, XcodeGen の `project.yml`)
- `tools/ObjectCapture/` — macOS 用 Object Capture の Swift CLI (`swift build -c release`)

## 内部の約束

- メッシュの内部表現は **Z-up・単位 mm・頂点カラー**。ソフトごとの変換は `exporters.py` だけで行う
  - Blender: m 単位 (PLY は Z-up、GLB/OBJ は Y-up) / Fusion 360: mm (既定 Z-up) / ZBrush: Y-up、色は `#MRGB` ポリペイント
- 写真だけでは実寸が分からないので `--size` (最長辺) で合わせる。Object Capture と LiDAR アプリ出力は m の実寸
- 上方向: アプリの capture.json の重力 → 無ければカメラの向き → 床面が見つかればその法線で上書き
- 閉じたメッシュ (`--watertight`) の削減は Open3D (fast_simplification は非多様体エッジを作るため)
- ログ・エラーメッセージ・コメントは日本語

## コマンド

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                                  # ユニットテスト (数秒)
SCAN3D_E2E=1 pytest tests/test_e2e.py   # 合成写真で通し実行 (約2分)
python -m scan3d.synthetic demo_photos --views 36 && scan3d run demo_photos -o demo_out --size 120mm
```

iOS アプリ: `cd ios/Scan3DCapture && xcodegen && open Scan3DCapture.xcodeproj` (Mac のみ)。
