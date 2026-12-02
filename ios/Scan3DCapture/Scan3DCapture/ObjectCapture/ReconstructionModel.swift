import Foundation
import ModelIO
import Observation
import RealityKit

/// 端末上での3D復元 (RealityKit PhotogrammetrySession)。
/// 対応機種 (LiDAR 搭載の iPhone 12 Pro 以降など) でのみ動作し、出力は USDZ。
/// 編集ソフト向けに ModelIO で OBJ にも変換する (PC の `scan3d import` にそのまま渡せる)。
@Observable
final class ReconstructionModel {
    enum Phase: Equatable {
        case idle
        case running(progress: Double)
        case converting
        case done
        case failed(String)
    }

    private(set) var phase: Phase = .idle
    @ObservationIgnored private var session: PhotogrammetrySession?
    @ObservationIgnored private var task: Task<Void, Never>?

    static var isSupported: Bool { PhotogrammetrySession.isSupported }

    func start(folder: CaptureFolder) {
        guard phase == .idle || isFailed else { return }
        guard Self.isSupported else {
            phase = .failed("この端末は端末上での3D復元に対応していません。写真をPCに送って scan3d で復元してください。")
            return
        }
        do {
            try FileManager.default.createDirectory(at: folder.modelURL, withIntermediateDirectories: true)
            try FileManager.default.createDirectory(at: folder.checkpointURL, withIntermediateDirectories: true)
            var config = PhotogrammetrySession.Configuration()
            config.checkpointDirectory = folder.checkpointURL
            config.isObjectMaskingEnabled = true  // 背景を除いて被写体だけを復元
            let session = try PhotogrammetrySession(input: folder.imagesURL, configuration: config)
            self.session = session
            phase = .running(progress: 0)

            task = Task { [weak self] in
                await self?.consume(session: session, folder: folder)
            }
            try session.process(requests: [.modelFile(url: folder.usdzURL, detail: .reduced)])  // iOS は .reduced のみ対応
        } catch {
            phase = .failed("復元を開始できません: \(error.localizedDescription)")
        }
    }

    func cancel() {
        session?.cancel()
        task?.cancel()
    }

    private var isFailed: Bool {
        if case .failed = phase { return true }
        return false
    }

    private func consume(session: PhotogrammetrySession, folder: CaptureFolder) async {
        do {
            for try await output in session.outputs {
                switch output {
                case .requestProgress(_, let fraction):
                    await MainActor.run { self.phase = .running(progress: fraction) }
                case .requestError(_, let error):
                    await MainActor.run { self.phase = .failed("復元に失敗しました: \(error.localizedDescription)") }
                case .requestComplete:
                    await MainActor.run { self.phase = .converting }
                    let result = Self.exportOBJ(from: folder.usdzURL, to: folder.objURL)
                    await MainActor.run {
                        switch result {
                        case .success: self.phase = .done
                        case .failure(let e):
                            // USDZ はできているので完了扱いにし、OBJ だけ失敗したことを伝える
                            self.phase = .failed("USDZ は作成できましたが OBJ 変換に失敗しました: \(e.localizedDescription)")
                        }
                    }
                case .processingCancelled:
                    await MainActor.run { self.phase = .failed("キャンセルしました") }
                default:
                    break
                }
            }
        } catch {
            await MainActor.run { self.phase = .failed(error.localizedDescription) }
        }
    }

    /// USDZ → OBJ (+MTL+テクスチャ)。Blender / ZBrush / Fusion 360 で直接開ける。
    static func exportOBJ(from usdz: URL, to obj: URL) -> Result<Void, Error> {
        guard MDLAsset.canExportFileExtension("obj") else {
            return .failure(CocoaError(.featureUnsupported))
        }
        let asset = MDLAsset(url: usdz)
        asset.loadTextures()
        do {
            try? FileManager.default.removeItem(at: obj)
            try asset.export(to: obj)
            return .success(())
        } catch {
            return .failure(error)
        }
    }
}
