import CoreVideo
import Foundation

/// プレビュー映像1フレームの品質 (ピント・ブレ・明るさ)。
struct FrameQuality: Equatable {
    var sharpness: Double   // ラプラシアンの分散。大きいほどシャープ
    var brightness: Double  // 平均輝度 0...255

    var isTooDark: Bool { brightness < 50 }
    var isTooBright: Bool { brightness > 235 }

    /// 輝度配列 (行優先) から計算する。中央 70% の領域を step 画素おきに調べる (高速化)。
    static func measure(luma: UnsafePointer<UInt8>, width: Int, height: Int, bytesPerRow: Int, step: Int = 4) -> FrameQuality {
        let x0 = width * 15 / 100, x1 = width * 85 / 100
        let y0 = height * 15 / 100, y1 = height * 85 / 100
        var sum = 0.0, sumSq = 0.0, lumaSum = 0.0
        var n = 0
        var y = max(y0, step)
        while y < min(y1, height - step) {
            let row = luma + y * bytesPerRow
            let up = luma + (y - step) * bytesPerRow
            let down = luma + (y + step) * bytesPerRow
            var x = max(x0, step)
            while x < min(x1, width - step) {
                let c = Double(row[x])
                let lap = Double(up[x]) + Double(down[x]) + Double(row[x - step]) + Double(row[x + step]) - 4 * c
                sum += lap
                sumSq += lap * lap
                lumaSum += c
                n += 1
                x += step
            }
            y += step
        }
        guard n > 0 else { return FrameQuality(sharpness: 0, brightness: 0) }
        let mean = sum / Double(n)
        return FrameQuality(sharpness: sumSq / Double(n) - mean * mean, brightness: lumaSum / Double(n))
    }

    static func measure(_ array: [UInt8], width: Int, height: Int) -> FrameQuality {
        array.withUnsafeBufferPointer { measure(luma: $0.baseAddress!, width: width, height: height, bytesPerRow: width) }
    }

    /// カメラの YUV (420f/420v) ピクセルバッファの輝度面から計算する。
    static func measure(pixelBuffer: CVPixelBuffer) -> FrameQuality? {
        CVPixelBufferLockBaseAddress(pixelBuffer, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pixelBuffer, .readOnly) }
        guard CVPixelBufferIsPlanar(pixelBuffer),
              let base = CVPixelBufferGetBaseAddressOfPlane(pixelBuffer, 0) else { return nil }
        return measure(
            luma: base.assumingMemoryBound(to: UInt8.self),
            width: CVPixelBufferGetWidthOfPlane(pixelBuffer, 0),
            height: CVPixelBufferGetHeightOfPlane(pixelBuffer, 0),
            bytesPerRow: CVPixelBufferGetBytesPerRowOfPlane(pixelBuffer, 0)
        )
    }
}

/// ブレ判定。被写体や照明でシャープさの絶対値が大きく変わるため、
/// 直近フレームの中央値と比べて相対的に判定する。
struct BlurDetector {
    private var history: [Double] = []
    let window = 45
    let relativeThreshold = 0.55
    let absoluteMinimum = 8.0

    mutating func isSharp(_ q: FrameQuality) -> Bool {
        history.append(q.sharpness)
        if history.count > window { history.removeFirst(history.count - window) }
        let sorted = history.sorted()
        let median = sorted[sorted.count / 2]
        return q.sharpness >= max(absoluteMinimum, median * relativeThreshold)
    }
}
