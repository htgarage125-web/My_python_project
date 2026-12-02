// scan3d-objcap: Apple Object Capture (RealityKit PhotogrammetrySession) の CLI ラッパー
// 使い方: scan3d-objcap <画像フォルダ> <出力フォルダ> [--detail preview|reduced|medium|full|raw]
// 出力フォルダを指定すると OBJ + MTL + テクスチャ PNG が書き出される。
import Foundation
import RealityKit

func fail(_ msg: String) -> Never {
    FileHandle.standardError.write((msg + "\n").data(using: .utf8)!)
    exit(1)
}

var args = Array(CommandLine.arguments.dropFirst())
var detail: PhotogrammetrySession.Request.Detail = .medium
if let i = args.firstIndex(of: "--detail"), i + 1 < args.count {
    switch args[i + 1] {
    case "preview": detail = .preview
    case "reduced": detail = .reduced
    case "medium": detail = .medium
    case "full": detail = .full
    case "raw": detail = .raw
    default: fail("unknown detail: \(args[i + 1])")
    }
    args.removeSubrange(i...(i + 1))
}
guard args.count == 2 else { fail("usage: scan3d-objcap <images> <out_dir> [--detail medium]") }

let input = URL(fileURLWithPath: args[0], isDirectory: true)
let output = URL(fileURLWithPath: args[1], isDirectory: true)
try? FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)

var config = PhotogrammetrySession.Configuration()
config.featureSensitivity = .high
config.sampleOrdering = .sequential

let session: PhotogrammetrySession
do {
    session = try PhotogrammetrySession(input: input, configuration: config)
} catch {
    fail("session error: \(error)")
}

let done = DispatchSemaphore(value: 0)
var failed = false
Task {
    do {
        for try await out in session.outputs {
            switch out {
            case .requestProgress(_, let fraction):
                print(String(format: "progress %.0f%%", fraction * 100))
            case .requestComplete(_, let result):
                if case .modelFile(let url) = result { print("saved: \(url.path)") }
            case .requestError(_, let error):
                FileHandle.standardError.write("error: \(error)\n".data(using: .utf8)!)
                failed = true
            case .processingComplete:
                done.signal()
            case .invalidSample(let id, let reason):
                print("invalid sample \(id): \(reason)")
            case .skippedSample(let id):
                print("skipped sample \(id)")
            default:
                break
            }
        }
    } catch {
        FileHandle.standardError.write("output error: \(error)\n".data(using: .utf8)!)
        failed = true
        done.signal()
    }
}

do {
    try session.process(requests: [.modelFile(url: output, detail: detail)])
} catch {
    fail("process error: \(error)")
}
done.wait()
exit(failed ? 1 : 0)
