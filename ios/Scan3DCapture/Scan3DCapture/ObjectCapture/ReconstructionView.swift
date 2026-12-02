import QuickLook
import SwiftUI

/// 端末上の3D復元の進捗表示と、出来上がったモデルのプレビュー・共有。
struct ReconstructionView: View {
    let folder: CaptureFolder
    @State private var model = ReconstructionModel()
    @State private var previewURL: URL?

    init(folder: CaptureFolder) {
        self.folder = folder
    }

    var body: some View {
        VStack(spacing: 20) {
            switch model.phase {
            case .idle:
                if folder.hasModel { doneView } else { ProgressView() }
            case .running(let progress):
                ProgressView(value: progress) {
                    Text("3Dモデルを作成中…")
                } currentValueLabel: {
                    Text("\(Int(progress * 100))%")
                }
                .padding(.horizontal, 32)
                Text("数分かかります。アプリを開いたままにしてください。")
                    .font(.footnote).foregroundStyle(.secondary)
                Button("キャンセル", role: .cancel) { model.cancel() }
            case .converting:
                ProgressView("OBJ に変換中…")
            case .done:
                doneView
            case .failed(let message):
                Image(systemName: "exclamationmark.triangle").font(.largeTitle).foregroundStyle(.orange)
                Text(message).multilineTextAlignment(.center).padding(.horizontal)
                if folder.hasModel { doneView }
            }
        }
        .navigationTitle("端末で3D化")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            if !folder.hasModel { model.start(folder: folder) }
        }
        .onDisappear { model.cancel() }
        .quickLookPreview($previewURL)
    }

    private var doneView: some View {
        VStack(spacing: 14) {
            Image(systemName: "cube.transparent.fill").font(.system(size: 56)).foregroundStyle(.green)
            Text("完成しました").font(.title3.bold())
            Button {
                previewURL = folder.usdzURL
            } label: { Label("AR / 3D でプレビュー", systemImage: "arkit").frame(maxWidth: .infinity) }
                .buttonStyle(.borderedProminent)
            ShareLink(item: folder.usdzURL) {
                Label("USDZ を共有", systemImage: "square.and.arrow.up").frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            if FileManager.default.fileExists(atPath: folder.objURL.path) {
                ShareLink(item: folder.objURL) {
                    Label("OBJ を共有 (Blender / ZBrush / Fusion 360)", systemImage: "square.and.arrow.up").frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
            Text("PC で `scan3d import model.usdz -o output` を実行すると、各ソフト向けに整形したファイルを作れます。")
                .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
        }
        .padding(.horizontal, 24)
    }
}
