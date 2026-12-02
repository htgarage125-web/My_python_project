# Scan3D Capture (iPhone アプリ)

被写体の周りを歩くだけで、3D化に適した写真を撮れる iPhone アプリです。
撮った写真は PC の `scan3d` に渡すと Blender / Fusion 360 / ZBrush 用のモデルになります。
LiDAR 搭載機では、iPhone 上で3Dモデルまで作れます。

## 2つの撮影モード

| モード | 対応機種 | 内容 |
|---|---|---|
| **写真ガイド撮影** | iOS 17 以上のすべての iPhone | 独自のガイド。下記参照 |
| **LiDAR オブジェクトキャプチャ** | LiDAR 搭載 iPhone (12 Pro 以降の Pro 系) | Apple の Object Capture。被写体の自動検出・自動撮影・端末上での3D化 (USDZ → OBJ) |

### 写真ガイド撮影の機能

- **撮影範囲リング**: 被写体の周り 360° を 24 区画 × 高さ3段 (水平 / 斜め上 / 真上) に分け、撮影済みを緑で表示
- **オート撮影**: 前の写真から 10° 以上回り込み、端末が静止していて、ピントが合っているときに自動でシャッター
- **品質チェック**: ブレ・ピンボケ (ラプラシアン分散)、暗すぎ・明るすぎ、動かしすぎを検出して警告
- **次の指示**: 「水平で1周 → 斜め上からもう1周 → 真上から数枚」を順に案内
- **深度つき HEIC**: デュアルカメラ / LiDAR 機では深度マップを写真に埋め込み (Mac の Object Capture で精度向上)
- **capture.json**: 各写真の向き・仰角・重力・シャープさと、入力した実寸を保存
- **PC に送る**: 撮影フォルダを zip にして AirDrop などで共有

## ビルド方法 (Mac + Xcode 15 以上)

```bash
brew install xcodegen
cd ios/Scan3DCapture
xcodegen                     # Scan3DCapture.xcodeproj を生成
open Scan3DCapture.xcodeproj
```

1. Xcode でターゲット **Scan3DCapture** > Signing & Capabilities > **Team** に自分の Apple ID を選ぶ
   (無料の Apple ID でも自分の iPhone で動かせます。Bundle Identifier が重複する場合は変更)
2. iPhone を USB 接続し、実行先に選んで ▶ (カメラとモーションセンサーを使うため **シミュレーターでは撮影できません**)
3. 初回は iPhone の 設定 > 一般 > VPNとデバイス管理 で開発元を信頼する

テスト: Xcode で ⌘U (撮影範囲の判定ロジックとブレ検出のユニットテスト)

XcodeGen を使わない場合は、Xcode で新規 iOS App (SwiftUI, iOS 17) を作り、
`Scan3DCapture/` 以下の .swift を追加し、Info.plist に `NSCameraUsageDescription` と
`NSMotionUsageDescription` を追加してください。

## PC で3D化する

アプリの撮影データ画面で「PC に送る」→ AirDrop で Mac / PC へ。そのまま zip を渡せます:

```bash
scan3d run scan3d-20261202-153000.zip -o output
```

アプリで実寸 (最長辺 mm) を入力していれば自動で使われます。
撮影データは「ファイル」アプリ (このiPhone内 > Scan3D) や、Mac の Finder (USB 接続時) からも取り出せます。

## ファイル構成

| ファイル | 内容 |
|---|---|
| `App/Scan3DCaptureApp.swift`, `App/HomeView.swift` | 起動・ホーム画面 (モード選択、撮影データ一覧、撮影のコツ) |
| `Capture/CoverageModel.swift` | 撮影範囲 (方位24区画 × 高さ3段) の記録と次の指示 |
| `Capture/FrameQuality.swift` | プレビュー映像のシャープさ・明るさ、相対的なブレ判定 |
| `Capture/MotionTracker.swift` | CoreMotion でカメラの方位・仰角・揺れを計測 |
| `Capture/CameraController.swift` | AVFoundation: プレビュー、深度つき HEIC 撮影 |
| `Capture/GuidedCaptureModel.swift`, `GuidedCaptureView.swift`, `CoverageRingView.swift` | 撮影ガイド画面 |
| `ObjectCapture/ObjectCaptureFlowView.swift` | Apple Object Capture (LiDAR) の撮影フロー |
| `ObjectCapture/ReconstructionModel.swift`, `ReconstructionView.swift` | 端末上での3D化 (PhotogrammetrySession) と OBJ 変換・プレビュー・共有 |
| `Library/CaptureStore.swift`, `CaptureDetailView.swift` | 撮影データの保存・一覧・zip 作成 |
