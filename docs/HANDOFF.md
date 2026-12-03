# 引き継ぎメモ (2026-12-03 更新)

クラウドの Claude Code セッションで作業した内容と、PC で続けるための手順。

## できていること

| 項目 | 状態 |
|---|---|
| PC パイプライン `scan3d` (写真 → SfM → 密復元 → メッシュ → 3ソフト向け書き出し) | 合成写真で動作確認済み。pytest 17件通過 + 通しテスト通過 |
| 復元方式 | Linux 上では GPU なしの `cpu-stereo` のみ実地確認。`colmap-cuda` / `openmvs` / `object-capture` は未実行 |
| iPhone アプリ `ios/Scan3DCapture` | コードのみ。**一度もビルド・実行していない** (クラウド環境に Swift / Xcode が無かったため) |
| アプリの zip → `scan3d run <zip>` | アプリと同じ形式の zip を自作して確認済み (実寸 150mm が反映された) |
| 重力データで上方向を推定 (`reconstruct/sfm.py` の `estimate_up_vector`) | 合成写真 (片側150°だけ撮影) で床面の法線との差 0.1°。従来のカメラ向き推定は 16.5° ずれていた |
| `--watertight` (閉じたメッシュ, `mesh_ops.make_watertight`) | 合成データで全出力ファイルが水密を確認 (Fusion の 1万面版も)。閉じたメッシュの削減は Open3D を使用 |

## 未確認・既知の課題

1. **iOS アプリの初回ビルド** — Object Capture (`ObjectCaptureSession`, `PhotogrammetrySession`) 周りは API 名を記憶で書いているため、コンパイルエラーが出る可能性が高い。特に:
   - `ObjectCapture/ObjectCaptureFlowView.swift` の `Feedback` の各ケース名、`stateUpdates`、`numberOfShotsTaken`
   - `ObjectCapture/ReconstructionModel.swift` の `.modelFile(url:detail:)` と `outputs` の各ケース
   - `Capture/CameraController.swift` の `@Observable` + `NSObject` サブクラス
2. **実際の iPhone 写真では未検証** — 光沢・影・背景のある実物で、床除去 (`reconstruct/meshing.py` の `find_floor`) と被写体の切り出し半径が妥当か要確認
3. **Blender / Fusion 360 / ZBrush で実際に開いていない** — ファイルを読み直して単位・向き・面数・色は確認済み。ZBrush の `#MRGB` と Fusion の上方向 (Z/Y) は実機で要確認
4. 合成テストで高さが約10%低く出る (床除去で底を少し削る + 天面の復元が粗い)
5. 重力→カメラ座標の変換 (`device_gravity_to_camera`) は「アプリが縦向き写真を保存し、取り込みで EXIF 回転を反映する」前提。実機の写真で要確認 (ログの「ばらつき中央値」が数度以内なら正しい)
6. `--watertight` はボクセル化するため体積が数%大きくなる (半球で +4%)

## 次の候補 (優先順)

1. Mac で iOS アプリをビルドしてエラーを直す → 実機で撮影
2. 実際の iPhone 写真で `scan3d run` を試してパラメータ調整
3. ~~重力データで上方向を正確にする~~ (済)
4. ~~3Dプリント用の閉じたメッシュ `--watertight`~~ (済)
5. 実物の大きさを写真から自動で求める (ArUco マーカーを一緒に写す等)

## PC で続ける手順

### 1. リポジトリを取得

```bash
git clone https://github.com/htgarage125-web/my_python_project.git
cd my_python_project
git checkout claude/eager-fermat-g2xmx3
```

(すでに clone 済みなら `git fetch origin && git checkout claude/eager-fermat-g2xmx3 && git pull`)

### 2. Python 環境

```bash
python -m venv .venv
source .venv/bin/activate        # Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest                           # 17 passed, 1 skipped になれば OK
scan3d methods                   # 使える復元方式を確認
```

- Python 3.10〜3.13 推奨 (open3d / pycolmap のホイールがある版)
- Linux で `libEGL.so.1` エラー → `sudo apt install libegl1 libgl1 libgomp1`
- Mac (Apple Silicon) なら `cd tools/ObjectCapture && swift build -c release` で最高品質の `object-capture` が使える

### 3. Claude Code で続ける

- **会話ごと引き継ぐ**: PC のリポジトリのフォルダで `claude --teleport` を実行し、一覧からこのセッションを選ぶ
  (claude.ai/code のセッション画面の「Open in CLI」からもコマンドを取得できる。同じアカウントでログインし、作業ツリーがきれいな状態で実行)
- **新しい会話で始める**: リポジトリで `claude` を起動し、「docs/HANDOFF.md を読んで続きをやって」と頼む。
  `CLAUDE.md` は自動で読み込まれる

### 4. iOS アプリ (Mac のみ)

```bash
brew install xcodegen
cd ios/Scan3DCapture && xcodegen && open Scan3DCapture.xcodeproj
```

Signing & Capabilities で Team を選び、iPhone を USB 接続して ▶。
ビルドエラーは全文を Claude Code に貼れば修正できる。詳細は `ios/Scan3DCapture/README.md`。
