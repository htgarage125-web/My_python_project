import SwiftUI

/// 撮影範囲を3重のリングで表示する。外側=水平、中=斜め上、内側=真上。
/// 撮影済みの区画は緑、現在向いている区画は白枠で強調。
struct CoverageRingView: View {
    let coverage: CoverageModel
    let currentSector: Int
    let currentBand: CoverageModel.Band

    var body: some View {
        GeometryReader { geo in
            let size = min(geo.size.width, geo.size.height)
            ZStack {
                ForEach(CoverageModel.Band.allCases, id: \.self) { band in
                    ring(band: band, radius: size / 2 * radiusFactor(band), lineWidth: size * 0.09)
                }
                VStack(spacing: 0) {
                    Text("\(coverage.shotCount)")
                        .font(.system(size: size * 0.16, weight: .bold, design: .rounded))
                    Text("枚").font(.system(size: size * 0.07))
                }
                .foregroundStyle(.white)
            }
            .frame(width: size, height: size)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("撮影済み \(coverage.shotCount) 枚、進捗 \(Int(coverage.progress * 100)) パーセント")
    }

    private func radiusFactor(_ band: CoverageModel.Band) -> CGFloat {
        switch band {
        case .level: return 0.92
        case .high: return 0.72
        case .top: return 0.52
        }
    }

    private func ring(band: CoverageModel.Band, radius: CGFloat, lineWidth: CGFloat) -> some View {
        let n = CoverageModel.sectorCount
        let gap = 1.5 // 度
        return ZStack {
            ForEach(0..<n, id: \.self) { i in
                let start = Double(i) / Double(n) * 360 - 90 + gap / 2
                let end = Double(i + 1) / Double(n) * 360 - 90 - gap / 2
                let isCurrent = band == currentBand && i == currentSector
                Arc(startDegrees: start, endDegrees: end, radius: radius)
                    .stroke(color(band: band, sector: i), style: StrokeStyle(lineWidth: lineWidth * (band == .top ? 0.8 : 1)))
                    .overlay(
                        Arc(startDegrees: start, endDegrees: end, radius: radius)
                            .stroke(isCurrent ? Color.white : .clear, style: StrokeStyle(lineWidth: lineWidth * 1.15))
                            .opacity(0.9)
                    )
            }
        }
    }

    private func color(band: CoverageModel.Band, sector: Int) -> Color {
        coverage.isCovered(sector: sector, band: band) ? .green : .white.opacity(0.18)
    }
}

private struct Arc: Shape {
    let startDegrees: Double
    let endDegrees: Double
    let radius: CGFloat

    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.addArc(center: CGPoint(x: rect.midX, y: rect.midY), radius: radius,
                 startAngle: .degrees(startDegrees), endAngle: .degrees(endDegrees), clockwise: false)
        return p
    }
}
