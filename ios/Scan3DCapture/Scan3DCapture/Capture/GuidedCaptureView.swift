import SwiftUI

/// どの iPhone でも使える撮影ガイド画面。
///
/// - 被写体の周りをゆっくり歩くと、十分回り込むたびに自動で撮影 (オート撮影)
/// - ブレ・暗さ・動かしすぎを検出して、その間は撮影しない
/// - リングで「どの方向・高さから撮ったか」を表示し、撮影漏れを防ぐ
struct GuidedCaptureView: View {
    @Environment(\.dismiss) private var dismiss
    @State private var model: GuidedCaptureModel
    @State private var showFinish = false
    @State private var sizeText = ""
    let onFinished: (CaptureFolder) -> Void

    init(store: CaptureStore, onFinished: @escaping (CaptureFolder) -> Void) {
        _model = State(initialValue: GuidedCaptureModel(store: store))
        self.onFinished = onFinished
    }

    var body: some View {
        ZStack {
            CameraPreview(session: model.camera.session)
                .ignoresSafeArea()

            // 被写体を中央に入れるための枠
            RoundedRectangle(cornerRadius: 24)
                .strokeBorder(frameColor, style: StrokeStyle(lineWidth: 3, dash: [12, 8]))
                .frame(width: 260, height: 260)
                .allowsHitTesting(false)

            // シャッター時のフラッシュ
            Color.white
                .ignoresSafeArea()
                .opacity(flashOpacity)
                .allowsHitTesting(false)

            VStack(spacing: 12) {
                topBar
                guidance
                Spacer()
                bottomPanel
            }
            .padding(.horizontal, 16)

            statusOverlay
        }
        .background(Color.black)
        .statusBarHidden()
        .onAppear { model.start() }
        .onDisappear { model.stop() }
        .onChange(of: model.flashFeedback) { _, _ in
            flashOpacity = 0.6
            withAnimation(.easeOut(duration: 0.25)) { flashOpacity = 0 }
        }
        .alert("撮影を完了", isPresented: $showFinish) {
            TextField("最長辺の長さ (mm, 任意)", text: $sizeText)
                .keyboardType(.decimalPad)
            Button("完了") { finish() }
            Button("続ける", role: .cancel) { }
        } message: {
            Text("\(model.coverage.shotCount) 枚撮影しました。被写体の最長辺を定規で測って入力すると、PCで実寸のモデルになります。")
        }
    }

    @State private var flashOpacity = 0.0

    private var frameColor: Color {
        model.warning == nil ? .green : .yellow
    }

    private var topBar: some View {
        HStack {
            Button {
                _ = model.finish(realSizeMillimeters: nil)
                dismiss()
            } label: {
                Image(systemName: "xmark")
                    .font(.headline)
                    .padding(10)
                    .background(.ultraThinMaterial, in: Circle())
            }
            .accessibilityLabel("閉じる (撮った写真は保存されます)")
            Spacer()
            Toggle(isOn: $model.autoCapture) {
                Label("オート", systemImage: "camera.badge.clock")
            }
            .toggleStyle(.button)
            .tint(model.autoCapture ? .green : .gray)
            Button("完了") { showFinish = true }
                .buttonStyle(.borderedProminent)
                .disabled(model.coverage.shotCount == 0)
        }
        .padding(.top, 8)
    }

    private var guidance: some View {
        VStack(spacing: 6) {
            Text(model.hint)
                .font(.subheadline.weight(.semibold))
                .multilineTextAlignment(.center)
            if let w = model.warning, model.coverage.shotCount > 0 || w != .sameViewpoint {
                Label(w.message, systemImage: "exclamationmark.triangle.fill")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.yellow)
            }
        }
        .foregroundStyle(.white)
        .padding(12)
        .frame(maxWidth: .infinity)
        .background(.black.opacity(0.55), in: RoundedRectangle(cornerRadius: 14))
    }

    private var bottomPanel: some View {
        HStack(alignment: .center, spacing: 20) {
            CoverageRingView(coverage: model.coverage, currentSector: model.currentSector, currentBand: model.currentBand)
                .frame(width: 120, height: 120)

            VStack(alignment: .leading, spacing: 6) {
                bandRow(.level)
                bandRow(.high)
                bandRow(.top)
                Text(model.camera.depthSupported ? "深度データ: あり" : "深度データ: なし")
                    .font(.caption2)
                    .foregroundStyle(.white.opacity(0.7))
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            Button(action: model.manualShoot) {
                ZStack {
                    Circle().fill(.white).frame(width: 64, height: 64)
                    Circle().stroke(.white, lineWidth: 4).frame(width: 76, height: 76)
                }
            }
            .disabled(model.camera.isCapturingPhoto)
            .accessibilityLabel("シャッター")
        }
        .padding(14)
        .background(.black.opacity(0.55), in: RoundedRectangle(cornerRadius: 20))
        .padding(.bottom, 8)
    }

    private func bandRow(_ band: CoverageModel.Band) -> some View {
        let ratio = model.coverage.ratio(for: band)
        return HStack(spacing: 6) {
            Image(systemName: model.coverage.isRingComplete(band) ? "checkmark.circle.fill" : "circle")
                .foregroundStyle(model.coverage.isRingComplete(band) ? .green : .white.opacity(0.6))
            Text(band.label)
                .font(.caption.weight(band == model.currentBand ? .bold : .regular))
            ProgressView(value: min(ratio, 1))
                .tint(.green)
                .frame(width: 56)
        }
        .foregroundStyle(.white)
    }

    @ViewBuilder
    private var statusOverlay: some View {
        switch model.camera.status {
        case .unauthorized:
            messageCard("カメラへのアクセスが許可されていません。設定アプリ > Scan3D でカメラを許可してください。")
        case .failed(let message):
            messageCard("カメラを起動できません: \(message)")
        default:
            if let err = model.lastError { messageCard(err) }
        }
    }

    private func messageCard(_ text: String) -> some View {
        Text(text)
            .padding()
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14))
            .padding()
    }

    private func finish() {
        let size = Double(sizeText.replacingOccurrences(of: ",", with: "."))
        if let folder = model.finish(realSizeMillimeters: size) {
            onFinished(folder)
        }
        dismiss()
    }
}
