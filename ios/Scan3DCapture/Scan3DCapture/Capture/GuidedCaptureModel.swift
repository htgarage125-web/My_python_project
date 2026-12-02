import Foundation
import Observation
import UIKit

/// 撮影ガイドの状態管理: カメラ・モーション・撮影範囲を組み合わせ、次にすべきことを判断する。
@Observable
final class GuidedCaptureModel {
    let camera = CameraController()
    let motion = MotionTracker()
    private(set) var coverage = CoverageModel()
    private(set) var folder: CaptureFolder?
    private(set) var lastError: String?
    var autoCapture = true
    var flashFeedback = false  // シャッター時の画面フラッシュ

    @ObservationIgnored private let store: CaptureStore
    @ObservationIgnored private var metadata: CaptureMetadata?
    @ObservationIgnored private var timer: Timer?
    @ObservationIgnored private var lastShotTime = Date.distantPast
    @ObservationIgnored private let haptics = UIImpactFeedbackGenerator(style: .light)

    static let minInterval: TimeInterval = 0.7
    static let maxShots = 200

    init(store: CaptureStore) {
        self.store = store
    }

    // MARK: - 状態判定

    enum Warning: Equatable {
        case tooFast, blurry, tooDark, tooBright, sameViewpoint, maxReached
        var message: String {
            switch self {
            case .tooFast: return "ゆっくり動かしてください"
            case .blurry: return "ピントが合っていません・ブレています"
            case .tooDark: return "暗すぎます。明るい場所で撮影してください"
            case .tooBright: return "明るすぎます (白飛び)。直射日光を避けてください"
            case .sameViewpoint: return "もう少し回り込んでください"
            case .maxReached: return "枚数の上限に達しました"
            }
        }
    }

    /// 今シャッターを切ると問題がある理由 (優先度の高い順に1つ)
    var warning: Warning? {
        if coverage.shotCount >= Self.maxShots { return .maxReached }
        if !motion.isSteady { return .tooFast }
        if camera.quality.isTooDark { return .tooDark }
        if camera.quality.isTooBright { return .tooBright }
        if !camera.isSharp { return .blurry }
        if !coverage.isNewViewpoint(yaw: motion.yaw, elevation: motion.elevation) { return .sameViewpoint }
        return nil
    }

    var currentBand: CoverageModel.Band { .from(elevation: motion.elevation) }
    var currentSector: Int { coverage.sector(forYaw: motion.yaw) }
    var hint: String { coverage.nextHint() }
    var canFinish: Bool { coverage.shotCount >= 20 }

    // MARK: - ライフサイクル

    func start() {
        do {
            let f = try store.makeNewCapture(mode: "guided")
            folder = f
            metadata = store.loadMetadata(f)
        } catch {
            lastError = "保存先を作成できません: \(error.localizedDescription)"
            return
        }
        camera.start()
        motion.start()
        haptics.prepare()
        timer = Timer.scheduledTimer(withTimeInterval: 0.15, repeats: true) { [weak self] _ in
            self?.tick()
        }
    }

    func stop() {
        timer?.invalidate()
        timer = nil
        camera.stop()
        motion.stop()
    }

    /// 撮影を終える。写真が無ければフォルダごと消す。
    func finish(realSizeMillimeters: Double?) -> CaptureFolder? {
        stop()
        guard let folder else { return nil }
        if coverage.shotCount == 0 {
            store.delete(folder)
            return nil
        }
        if var meta = metadata {
            meta.realSizeMillimeters = realSizeMillimeters
            try? store.save(meta, to: folder)
        }
        store.reload()
        return folder
    }

    private func tick() {
        guard autoCapture, camera.status == .running, !camera.isCapturingPhoto else { return }
        guard Date().timeIntervalSince(lastShotTime) >= Self.minInterval else { return }
        if warning == nil { shoot() }
    }

    // MARK: - 撮影

    /// 手動シャッター。ブレ等の警告があっても撮る (向きの重複だけは無視)。
    func manualShoot() {
        guard coverage.shotCount < Self.maxShots else { return }
        shoot()
    }

    private func shoot() {
        guard let folder else { return }
        let index = coverage.shotCount + 1
        let name = String(format: "IMG_%04d.HEIC", index)
        let url = folder.imagesURL.appendingPathComponent(name)
        let yaw = motion.yaw, elevation = motion.elevation, gravity = motion.gravity
        let q = camera.quality
        lastShotTime = Date()

        camera.capturePhoto(to: url) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let hasDepth):
                self.coverage.record(yaw: yaw, elevation: elevation)
                self.metadata?.shots.append(.init(
                    file: "Images/\(name)", timestamp: Date(),
                    yawDegrees: yaw * 180 / .pi, elevationDegrees: elevation * 180 / .pi,
                    gravity: [gravity.x, gravity.y, gravity.z],
                    sharpness: q.sharpness, brightness: q.brightness, hasDepth: hasDepth
                ))
                if let meta = self.metadata { try? self.store.save(meta, to: folder) }
                self.haptics.impactOccurred()
                self.flashFeedback.toggle()
            case .failure(let error):
                self.lastError = "撮影に失敗しました: \(error.localizedDescription)"
            }
        }
    }
}
