import Foundation

/// 被写体の周りを「どの方向から・どの高さから」撮ったかを記録し、撮影漏れを可視化する。
///
/// - 水平方向: 360° を 24 区画 (15° ずつ) に分割
/// - 高さ方向: カメラの仰俯角で 3 段 (水平 / 斜め上から / 真上寄り)
///
/// 被写体の周りを歩くと、被写体に向けたカメラの方位 (yaw) が 360° 回る。これを利用する。
struct CoverageModel: Equatable {
    enum Band: Int, CaseIterable, Comparable {
        case level = 0   // ほぼ水平 (仰俯角 > -20°)
        case high = 1    // 斜め上から (-20° 〜 -55°)
        case top = 2     // 真上寄り (< -55°)

        var label: String {
            switch self {
            case .level: return "水平"
            case .high: return "斜め上"
            case .top: return "真上"
            }
        }

        static func < (a: Band, b: Band) -> Bool { a.rawValue < b.rawValue }

        /// elevation: カメラの視線の仰角 (ラジアン, 下向きが負)
        static func from(elevation: Double) -> Band {
            let deg = elevation * 180 / .pi
            if deg > -20 { return .level }
            if deg > -55 { return .high }
            return .top
        }
    }

    struct Shot: Equatable {
        var yaw: Double        // ラジアン
        var elevation: Double  // ラジアン
    }

    static let sectorCount = 24
    /// 自動撮影で、既存の写真からこれ以上離れたら次を撮る (度)
    static let minSeparationDegrees = 10.0
    /// 1周の完了とみなす、その段で埋まった区画の割合
    static let ringCompleteRatio = 0.85

    private(set) var shots: [Shot] = []
    private(set) var referenceYaw: Double?
    private(set) var covered: [Band: Set<Int>] = [:]

    var shotCount: Int { shots.count }

    mutating func reset() { self = CoverageModel() }

    /// 方位を最初の写真基準の区画番号 (0..<24) に変換
    func sector(forYaw yaw: Double) -> Int {
        let ref = referenceYaw ?? yaw
        let deg = Self.normalizedDegrees(yaw - ref)
        return min(Self.sectorCount - 1, Int(deg / (360.0 / Double(Self.sectorCount))))
    }

    mutating func record(yaw: Double, elevation: Double) {
        if referenceYaw == nil { referenceYaw = yaw }
        shots.append(Shot(yaw: yaw, elevation: elevation))
        let band = Band.from(elevation: elevation)
        covered[band, default: []].insert(sector(forYaw: yaw))
    }

    func isCovered(sector: Int, band: Band) -> Bool {
        covered[band]?.contains(sector) ?? false
    }

    func ratio(for band: Band) -> Double {
        Double(covered[band]?.count ?? 0) / Double(Self.sectorCount)
    }

    func isRingComplete(_ band: Band) -> Bool { ratio(for: band) >= Self.ringCompleteRatio }

    /// 全体の進み具合 (0...1)。水平1周 + 斜め上1周 で 90%、真上から3区画で残り10%。
    var progress: Double {
        let main = (min(ratio(for: .level), 1) + min(ratio(for: .high), 1)) / 2
        let top = min(Double(covered[.top]?.count ?? 0) / Double(Self.topSectorsWanted), 1)
        return min(1, main * 0.9 + top * 0.1)
    }

    static let topSectorsWanted = 3

    /// 同じ高さの段で、最も近い既存の写真との角度差 (度)。写真が無ければ nil。
    func nearestSeparationDegrees(yaw: Double, elevation: Double) -> Double? {
        let band = Band.from(elevation: elevation)
        let sameBand = shots.filter { Band.from(elevation: $0.elevation) == band }
        guard !sameBand.isEmpty else { return nil }
        return sameBand.map { Self.angularDistanceDegrees($0.yaw, yaw) }.min()
    }

    /// 現在の向きで新しく撮る価値があるか (前の写真から十分回ったか)
    func isNewViewpoint(yaw: Double, elevation: Double) -> Bool {
        guard let sep = nearestSeparationDegrees(yaw: yaw, elevation: elevation) else { return true }
        return sep >= Self.minSeparationDegrees
    }

    /// 利用者への次の指示
    func nextHint() -> String {
        if shots.isEmpty { return "被写体を画面の中央に入れて、1枚目を撮りましょう" }
        if !isRingComplete(.level) {
            return "目線の高さで、被写体の周りをゆっくり1周しましょう (\(remaining(.level)) 区画)"
        }
        if !isRingComplete(.high) {
            return "次はスマホを少し上げて、斜め上から見下ろしながらもう1周 (\(remaining(.high)) 区画)"
        }
        if (covered[.top]?.count ?? 0) < Self.topSectorsWanted {
            return "最後に真上から数枚撮ると上面がきれいになります"
        }
        return "十分に撮れました。「完了」を押してください"
    }

    private func remaining(_ band: Band) -> Int {
        let needed = Int((Double(Self.sectorCount) * Self.ringCompleteRatio).rounded(.up))
        return max(0, needed - (covered[band]?.count ?? 0))
    }

    static func normalizedDegrees(_ radians: Double) -> Double {
        var d = radians * 180 / .pi
        d = d.truncatingRemainder(dividingBy: 360)
        return d < 0 ? d + 360 : d
    }

    static func angularDistanceDegrees(_ a: Double, _ b: Double) -> Double {
        let d = normalizedDegrees(a - b)
        return min(d, 360 - d)
    }
}
