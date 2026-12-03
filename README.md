# scan3d — iPhoneの写真から3Dモデルを作るツール

iPhoneで撮影した写真（HEIC/JPEG）や動画から3Dモデルを復元し、
**Blender / Fusion 360 / ZBrush** でそのまま編集できるファイルに書き出します。

```
iPhoneの写真・動画 ──► 取り込み ──► カメラ位置の推定 ──► 密な点群 ──► メッシュ化 ──► 整形 ──► 書き出し
  (HEIC/JPG/MOV)    (回転補正・    (COLMAP SfM)     (ステレオ)   (Poisson)  (床除去・   blender/ fusion360/ zbrush/
                     ブレ除外)                                              実寸・向き)
```

## iPhone アプリ (撮影ガイド)

`ios/Scan3DCapture/` に、撮影を手伝う iPhone アプリ (SwiftUI) があります。
撮影範囲のリング表示・オート撮影・ブレ検出で失敗の少ない写真を撮り、zip で PC に送って
`scan3d run <zip>` するだけで3D化できます。LiDAR 搭載機では iPhone 上で3Dモデルまで作れます。
ビルド方法は [ios/Scan3DCapture/README.md](ios/Scan3DCapture/README.md) を参照。

## セットアップ

Python 3.10 以上。

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
scan3d methods                     # この環境で使える復元方式を確認
```

## 使い方

### 1. iPhoneで撮影する

- 被写体の周りを **1周（できれば高さを変えて2周）**、写真を **30〜80枚** 撮る
- 隣り合う写真が **60%以上重なる** ように少しずつ回る（10〜15度ずつ）
- 被写体は画面の半分以上の大きさに。ピントを合わせ、ブレないように
- **模様のある机や新聞紙の上** に置くと精度が上がる（無地・光沢・透明な物は苦手）
- 明るく、影の少ない場所で。フラッシュは使わない
- 動画でもOK（0.5秒ごとにフレームを抜き出します）

写真は AirDrop などでPCに送り、フォルダにまとめます（HEICのままでOK）。

### 2. 3Dモデルを作る

```bash
scan3d run ~/Pictures/my_object -o output --size 120mm
scan3d run scan3d-20261202-153000.zip -o output     # iPhone アプリの zip もそのまま渡せる
```

- `--size 120mm` … 被写体の**最長辺の実寸**。写真だけでは大きさが分からないので、定規で測って指定してください（`--height 80mm` で高さ指定も可）
- `--targets blender,zbrush` … 出力先を絞る
- `--depth 10` … メッシュを細かく（遅くなる）
- `--keep-ground` … 床を残す（建物・地形などのとき）
- `--watertight` … 穴のない閉じたメッシュにする（3Dプリントや、Fusion 360 でソリッドに変換するとき）。
  底面も塞がれます。細部は「最長辺 ÷ 256」程度まで丸まるので、細かくしたいときは `--watertight-resolution 512`

iPhone アプリで撮った写真（zip）には撮影時の重力の向きが入っているので、モデルの上下が正確に揃います
（被写体の片側だけを撮った場合でも傾きません）。

### 3. 各ソフトで開く

`output/` に以下が作られます（`output/HOW_TO_OPEN.md` にも手順が出ます）。

| フォルダ | ファイル | 用途 |
|---|---|---|
| `blender/` | `model.glb`, `model.ply`, `model.obj`, `import_blender.py` | m単位・頂点カラー付き。`import_blender.py` を実行すると色付きマテリアルまで自動設定 |
| `fusion360/` | `model_mm.stl`, `model_mm.obj`, `model_mm_10k_for_brep.stl` | mm単位。ソリッド化（メッシュ→BRep）には1万面の軽量版を使用 |
| `zbrush/` | `model_polypaint.obj` | Y-up。色は**ポリペイント**として埋め込み済み |
| — | `master_mm.ply` | 編集の元になるマスター（Z-up, mm, 最大100万面） |

### すでにiPhoneのスキャンアプリで作ったモデルを使う

LiDAR付きiPhoneのスキャンアプリ（Scaniverse, Polycam, 3d Scanner App など）の出力も整形・変換できます。

```bash
scan3d import scan.obj -o output              # 単位m・Y-upとして読み込み (多くのアプリの既定)
scan3d import scan.usdz -o output             # USDZ は pip install usd-core が必要
scan3d import scan.ply -o output --up z --unit mm
```

## 復元方式

`scan3d methods` で確認できます。`--method auto`（既定）は使える中で一番上を選びます。

| 方式 | 必要なもの | 品質 | 備考 |
|---|---|---|---|
| `object-capture` | Mac (Apple Silicon, macOS 12+) | ◎ テクスチャ付き | Apple の Object Capture。iPhoneの深度・重力データも活用。下記でビルド |
| `colmap-cuda` | NVIDIA GPU + CUDA版 pycolmap | ◎ | COLMAP PatchMatch Stereo |
| `openmvs` | OpenMVS のコマンドがPATHにある | ◎ テクスチャ付き | `DensifyPointCloud` 等 |
| `cpu-stereo` | なし（標準） | ○ | OpenCV SGBM でペアごとに深度推定して統合。GPU不要 |
| `sparse` | なし | △ | 最終手段（疎な点だけで面を張る） |

### Mac での Object Capture（最高品質）

```bash
cd tools/ObjectCapture
swift build -c release            # .build/release/scan3d-objcap ができる
cd ../..
scan3d run ~/Pictures/my_object -o output   # auto で自動的に使われる
```

Object Capture は実寸（m）で出力されるので `--size` は不要です。

## 仕組み（モジュール構成）

| ファイル | 内容 |
|---|---|
| `scan3d/ingest.py` | HEIC→JPEG、EXIF回転、縮小、ブレ判定（ラプラシアン分散）、動画フレーム抽出 |
| `scan3d/reconstruct/sfm.py` | pycolmap で特徴点抽出・マッチング・カメラ位置推定、上方向の推定 |
| `scan3d/reconstruct/dense.py` | 密復元（COLMAP CUDA / OpenMVS / CPUステレオ / 疎点群） |
| `scan3d/reconstruct/meshing.py` | 被写体の切り出し、床面（机）の検出・除去、ノイズ除去、Poisson メッシュ化 |
| `scan3d/reconstruct/object_capture.py` | macOS Object Capture ツールの呼び出し |
| `scan3d/mesh_ops.py` | 読み込み（OBJ/PLY/STL/GLB/USDZ）、清掃、向き合わせ、実寸スケール、ポリゴン削減 |
| `scan3d/exporters.py` | Blender / Fusion 360 / ZBrush 向けの書き出しプリセット |
| `scan3d/synthetic.py` | 動作確認用の合成写真ジェネレーター |

## テスト

```bash
pytest                                  # ユニットテスト（数秒）
SCAN3D_E2E=1 pytest tests/test_e2e.py   # 合成写真で通し実行（数分）

# 合成写真で試す
python -m scan3d.synthetic demo_photos --views 36
scan3d run demo_photos -o demo_out --size 120mm
```

## うまくいかないとき

| 症状 | 対処 |
|---|---|
| 「カメラ位置を推定できませんでした」 | 枚数を増やす・重なりを増やす・模様のある背景に置く |
| 穴だらけ / 形が崩れる | 光沢・透明・無地の物は苦手。艶消しスプレーやマスキングテープで模様を付ける |
| 床まで一緒にメッシュ化される | 被写体の下に模様のある紙を敷く（床として検出されやすくなる）、`--crop-scale 0.8` |
| 被写体が切れる | `--crop-scale 1.3` |
| 大きさが違う | `--size` で最長辺の実寸を指定 |
| Linux で `libEGL.so.1` エラー | `sudo apt install libegl1 libgl1 libgomp1`（Open3D が必要とする） |
