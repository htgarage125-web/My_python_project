import RealityKit
import SwiftUI

/// LiDAR 搭載 iPhone (Pro系, iOS 17+) 向け: Apple の Object Capture による撮影ガイド。
/// 被写体の自動検出・撮影位置の点表示・自動撮影を Apple の UI (ObjectCaptureView) が行う。
struct ObjectCaptureFlowView: View {
    @Environment(\.dismiss) private var dismiss
    let store: CaptureStore
    let onFinished: (CaptureFolder) -> Void

    @State private var session: ObjectCaptureSession?
    @State private var folder: CaptureFolder?
    @State private var showPassSheet = false
    @State private var errorMessage: String?
    @State private var passCount = 1

    var body: some View {
        ZStack {
            if let session {
                ObjectCaptureView(session: session)
                    .ignoresSafeArea()
                overlay(session)
            } else {
                ProgressView("準備中…")
            }
        }
        .task {
            startSession()
            guard let session else { return }
            // 状態の変化を監視 (完了したら一覧へ戻る)
            for await state in session.stateUpdates {
                switch state {
                case .completed:
                    if let folder { store.reload(); onFinished(folder) }
                    dismiss()
                case .failed(let error):
                    errorMessage = "Object Capture が失敗しました: \(error.localizedDescription)"
                default:
                    break
                }
            }
        }
        .onDisappear {
            // 途中で閉じた場合はセッションを止める
            guard let session else { return }
            if case .completed = session.state { return }
            session.cancel()
        }
        .sheet(isPresented: $showPassSheet) { passSheet }
        .alert("エラー", isPresented: .constant(errorMessage != nil)) {
            Button("閉じる") { errorMessage = nil; dismiss() }
        } message: {
            Text(errorMessage ?? "")
        }
    }

    private func startSession() {
        guard session == nil else { return }
        do {
            let f = try store.makeNewCapture(mode: "object-capture")
            folder = f
            var config = ObjectCaptureSession.Configuration()
            config.checkpointDirectory = f.checkpointURL
            config.isOverCaptureEnabled = true  // 1周後に撮り足しできるように
            let s = ObjectCaptureSession()
            s.start(imagesDirectory: f.imagesURL, configuration: config)
            session = s
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    @ViewBuilder
    private func overlay(_ session: ObjectCaptureSession) -> some View {
        VStack {
            HStack {
                Button {
                    session.cancel()
                    if let folder { store.delete(folder) }
                    dismiss()
                } label: {
                    Image(systemName: "xmark").padding(10).background(.ultraThinMaterial, in: Circle())
                }
                Spacer()
                if case .capturing = session.state {
                    Text("\(passCount)周目 · \(session.numberOfShotsTaken)枚")
                        .font(.subheadline.monospacedDigit())
                        .padding(8)
                        .background(.ultraThinMaterial, in: Capsule())
                    Spacer()
                    Button("完了") { session.finish() }
                        .buttonStyle(.borderedProminent)
                }
            }
            .padding()

            Text(instruction(for: session))
                .font(.subheadline.weight(.semibold))
                .multilineTextAlignment(.center)
                .padding(12)
                .background(.black.opacity(0.55), in: RoundedRectangle(cornerRadius: 14))
                .foregroundStyle(.white)
                .padding(.horizontal)

            if let fb = feedbackText(session.feedback) {
                Label(fb, systemImage: "exclamationmark.triangle.fill")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.yellow)
                    .padding(8)
                    .background(.black.opacity(0.55), in: Capsule())
            }

            Spacer()
            primaryButton(session)
                .padding(.bottom, 30)
        }
        .onChange(of: session.userCompletedScanPass) { _, done in
            if done { showPassSheet = true }
        }
    }

    @ViewBuilder
    private func primaryButton(_ session: ObjectCaptureSession) -> some View {
        switch session.state {
        case .ready:
            Button("被写体を検出") { _ = session.startDetecting() }
                .buttonStyle(.borderedProminent).controlSize(.large)
        case .detecting:
            Button("撮影を開始") { session.startCapturing() }
                .buttonStyle(.borderedProminent).controlSize(.large)
        case .finishing:
            ProgressView("保存中…").tint(.white).foregroundStyle(.white)
        default:
            EmptyView()
        }
    }

    private func instruction(for session: ObjectCaptureSession) -> String {
        switch session.state {
        case .initializing: return "準備中…"
        case .ready: return "被写体に向けて「被写体を検出」を押してください"
        case .detecting: return "枠を被写体の大きさに合わせて「撮影を開始」"
        case .capturing:
            return passCount == 1
                ? "被写体の周りをゆっくり1周してください。点が消えていくのが撮影済みの方向です"
                : "高さを変えてもう1周してください"
        case .finishing: return "写真を保存しています…"
        case .completed: return "完了"
        case .failed: return "失敗しました"
        @unknown default: return ""
        }
    }

    private func feedbackText(_ feedback: Set<ObjectCaptureSession.Feedback>) -> String? {
        for f in feedback {
            switch f {
            case .objectTooClose: return "近すぎます。少し離れてください"
            case .objectTooFar: return "遠すぎます。近づいてください"
            case .movingTooFast: return "ゆっくり動いてください"
            case .environmentLowLight: return "少し暗いです"
            case .environmentTooDark: return "暗すぎます。明るい場所へ"
            case .outOfFieldOfView: return "被写体が画面から外れています"
            case .objectNotFlippable: return "この被写体は裏返さずに撮影してください"
            case .overCapturing: return "十分に撮れています"
            default: continue
            }
        }
        return nil
    }

    private var passSheet: some View {
        NavigationStack {
            VStack(spacing: 16) {
                Image(systemName: "checkmark.circle.fill").font(.system(size: 56)).foregroundStyle(.green)
                Text("\(passCount)周目が終わりました").font(.title3.bold())
                Text("高さを変えてもう1周すると、上面や下側がきれいになります。底面も撮りたい場合は、被写体を裏返して撮影します。")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                VStack(spacing: 10) {
                    Button {
                        passCount += 1
                        session?.beginNewScanPass()
                        showPassSheet = false
                    } label: { Text("高さを変えてもう1周").frame(maxWidth: .infinity) }
                        .buttonStyle(.borderedProminent)
                    Button {
                        passCount += 1
                        session?.beginNewScanPassAfterFlip()
                        showPassSheet = false
                    } label: { Text("裏返して撮影").frame(maxWidth: .infinity) }
                        .buttonStyle(.bordered)
                    Button {
                        showPassSheet = false
                        session?.finish()
                    } label: { Text("撮影を終える").frame(maxWidth: .infinity) }
                        .buttonStyle(.bordered)
                }
            }
            .padding(24)
        }
        .presentationDetents([.medium])
        .interactiveDismissDisabled()
    }
}
