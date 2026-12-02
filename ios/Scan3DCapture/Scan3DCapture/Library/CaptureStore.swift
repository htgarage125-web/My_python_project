import Foundation
import Observation
import UIKit

/// 撮影セッション1回分のフォルダ構成:
///
///     Documents/Captures/20261202-153000/
///         Images/IMG_0001.HEIC ...   ← PC の `scan3d run` にそのまま渡せる
///         capture.json               ← 各写真の向き・重力・シャープさ
///         Model/model.usdz, model.obj ← 端末上で復元した場合
///         Checkpoints/               ← Object Capture の中間データ
struct CaptureFolder: Identifiable, Hashable {
    let url: URL
    var id: URL { url }
    var name: String { url.lastPathComponent }
    var imagesURL: URL { url.appendingPathComponent("Images", isDirectory: true) }
    var modelURL: URL { url.appendingPathComponent("Model", isDirectory: true) }
    var checkpointURL: URL { url.appendingPathComponent("Checkpoints", isDirectory: true) }
    var metadataURL: URL { url.appendingPathComponent("capture.json") }
    var usdzURL: URL { modelURL.appendingPathComponent("model.usdz") }
    var objURL: URL { modelURL.appendingPathComponent("model.obj") }

    var imageURLs: [URL] {
        let files = (try? FileManager.default.contentsOfDirectory(at: imagesURL, includingPropertiesForKeys: nil)) ?? []
        return files
            .filter { ["heic", "jpg", "jpeg", "png"].contains($0.pathExtension.lowercased()) }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    var hasModel: Bool { FileManager.default.fileExists(atPath: usdzURL.path) }
}

struct CaptureMetadata: Codable {
    struct Shot: Codable {
        var file: String
        var timestamp: Date
        var yawDegrees: Double
        var elevationDegrees: Double
        var gravity: [Double]      // 端末座標系 (x, y, z), 単位 G
        var sharpness: Double
        var brightness: Double
        var hasDepth: Bool
    }

    var app = "Scan3D Capture"
    var mode: String               // "guided" | "object-capture"
    var device: String
    var systemVersion: String
    var createdAt: Date
    var realSizeMillimeters: Double?  // 利用者が入力した最長辺の実寸 (scan3d run --size に使う)
    var shots: [Shot] = []
}

@Observable
final class CaptureStore {
    private(set) var captures: [CaptureFolder] = []

    let rootURL: URL = {
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        return docs.appendingPathComponent("Captures", isDirectory: true)
    }()

    init() {
        try? FileManager.default.createDirectory(at: rootURL, withIntermediateDirectories: true)
        reload()
    }

    func reload() {
        let dirs = (try? FileManager.default.contentsOfDirectory(
            at: rootURL, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles]
        )) ?? []
        captures = dirs
            .filter { (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true }
            .map(CaptureFolder.init)
            .sorted { $0.name > $1.name }
    }

    func makeNewCapture(mode: String) throws -> CaptureFolder {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        let folder = CaptureFolder(url: rootURL.appendingPathComponent(formatter.string(from: Date()), isDirectory: true))
        let fm = FileManager.default
        try fm.createDirectory(at: folder.imagesURL, withIntermediateDirectories: true)
        try fm.createDirectory(at: folder.checkpointURL, withIntermediateDirectories: true)
        let meta = CaptureMetadata(
            mode: mode, device: Self.deviceModel(), systemVersion: UIDevice.current.systemVersion, createdAt: Date()
        )
        try save(meta, to: folder)
        reload()
        return folder
    }

    func save(_ meta: CaptureMetadata, to folder: CaptureFolder) throws {
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        enc.dateEncodingStrategy = .iso8601
        try enc.encode(meta).write(to: folder.metadataURL, options: .atomic)
    }

    func loadMetadata(_ folder: CaptureFolder) -> CaptureMetadata? {
        guard let data = try? Data(contentsOf: folder.metadataURL) else { return nil }
        let dec = JSONDecoder()
        dec.dateDecodingStrategy = .iso8601
        return try? dec.decode(CaptureMetadata.self, from: data)
    }

    func delete(_ folder: CaptureFolder) {
        try? FileManager.default.removeItem(at: folder.url)
        reload()
    }

    /// PC に送るための zip を作る (AirDrop / ファイル共有用)。中間データ (Checkpoints) は含めない。
    func makeZip(of folder: CaptureFolder) throws -> URL {
        let staging = FileManager.default.temporaryDirectory
            .appendingPathComponent("export-\(folder.name)", isDirectory: true)
        let fm = FileManager.default
        try? fm.removeItem(at: staging)
        try fm.createDirectory(at: staging, withIntermediateDirectories: true)
        for item in [folder.imagesURL, folder.metadataURL, folder.modelURL] where fm.fileExists(atPath: item.path) {
            try fm.copyItem(at: item, to: staging.appendingPathComponent(item.lastPathComponent))
        }
        // NSFileCoordinator の .forUploading はフォルダを zip にしてくれる (iOS 標準の方法)
        var zipURL: URL?
        var coordError: NSError?
        var copyError: Error?
        NSFileCoordinator().coordinate(readingItemAt: staging, options: .forUploading, error: &coordError) { tmpZip in
            let dest = fm.temporaryDirectory.appendingPathComponent("scan3d-\(folder.name).zip")
            try? fm.removeItem(at: dest)
            do {
                try fm.copyItem(at: tmpZip, to: dest)
                zipURL = dest
            } catch {
                copyError = error
            }
        }
        try? fm.removeItem(at: staging)
        if let e = coordError ?? (copyError as NSError?) { throw e }
        guard let url = zipURL else { throw CocoaError(.fileWriteUnknown) }
        return url
    }

    static func deviceModel() -> String {
        var info = utsname()
        uname(&info)
        return withUnsafeBytes(of: &info.machine) { raw in
            String(decoding: raw.prefix { $0 != 0 }, as: UTF8.self)
        }
    }
}
