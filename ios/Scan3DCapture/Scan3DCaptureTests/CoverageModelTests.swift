import XCTest
@testable import Scan3DCapture

final class CoverageModelTests: XCTestCase {
    private func rad(_ deg: Double) -> Double { deg * .pi / 180 }

    func testBandFromElevation() {
        XCTAssertEqual(CoverageModel.Band.from(elevation: rad(0)), .level)
        XCTAssertEqual(CoverageModel.Band.from(elevation: rad(-15)), .level)
        XCTAssertEqual(CoverageModel.Band.from(elevation: rad(-35)), .high)
        XCTAssertEqual(CoverageModel.Band.from(elevation: rad(-80)), .top)
    }

    func testSectorIsRelativeToFirstShot() {
        var c = CoverageModel()
        c.record(yaw: rad(100), elevation: 0)
        XCTAssertEqual(c.sector(forYaw: rad(100)), 0)
        XCTAssertEqual(c.sector(forYaw: rad(116)), 1)
        XCTAssertEqual(c.sector(forYaw: rad(99)), 23)   // 少し戻ると最後の区画
        XCTAssertEqual(c.sector(forYaw: rad(100 + 359.9)), 23)
    }

    func testAngularDistanceWrapsAround() {
        XCTAssertEqual(CoverageModel.angularDistanceDegrees(rad(350), rad(10)), 20, accuracy: 1e-9)
        XCTAssertEqual(CoverageModel.angularDistanceDegrees(rad(-170), rad(170)), 20, accuracy: 1e-9)
    }

    func testNewViewpointRequiresSeparationWithinSameBand() {
        var c = CoverageModel()
        XCTAssertTrue(c.isNewViewpoint(yaw: 0, elevation: 0))
        c.record(yaw: 0, elevation: 0)
        XCTAssertFalse(c.isNewViewpoint(yaw: rad(5), elevation: 0))
        XCTAssertTrue(c.isNewViewpoint(yaw: rad(12), elevation: 0))
        // 同じ方位でも高さの段が違えば新しい視点
        XCTAssertTrue(c.isNewViewpoint(yaw: rad(5), elevation: rad(-40)))
    }

    func testFullRingCompletesAndProgresses() {
        var c = CoverageModel()
        XCTAssertEqual(c.progress, 0)
        // 区画の境界ちょうどを避けるため、基準 (0°) の後は各区画の中ほど (+7°) で撮る
        c.record(yaw: 0, elevation: rad(-5))
        for i in 0..<24 { c.record(yaw: rad(Double(i) * 15 + 7), elevation: rad(-5)) }
        XCTAssertTrue(c.isRingComplete(.level))
        XCTAssertFalse(c.isRingComplete(.high))
        XCTAssertTrue(c.nextHint().contains("斜め上"))
        XCTAssertEqual(c.progress, 0.45, accuracy: 1e-9)
        for i in 0..<24 { c.record(yaw: rad(Double(i) * 15 + 7), elevation: rad(-40)) }
        XCTAssertTrue(c.nextHint().contains("真上"))
        for i in 0..<3 { c.record(yaw: rad(Double(i) * 120 + 7), elevation: rad(-80)) }
        XCTAssertTrue(c.nextHint().contains("十分"))
        XCTAssertEqual(c.progress, 1, accuracy: 1e-9)
    }

    func testHintBeforeFirstShot() {
        XCTAssertTrue(CoverageModel().nextHint().contains("1枚目"))
    }
}

final class FrameQualityTests: XCTestCase {
    private func image(width: Int, height: Int, _ f: (Int, Int) -> UInt8) -> [UInt8] {
        var a = [UInt8](repeating: 0, count: width * height)
        for y in 0..<height { for x in 0..<width { a[y * width + x] = f(x, y) } }
        return a
    }

    func testFlatImageHasNoSharpness() {
        let q = FrameQuality.measure(image(width: 200, height: 150) { _, _ in 120 }, width: 200, height: 150)
        XCTAssertEqual(q.sharpness, 0, accuracy: 1e-9)
        XCTAssertEqual(q.brightness, 120, accuracy: 1e-9)
        XCTAssertFalse(q.isTooDark)
    }

    func testTexturedImageIsSharperThanSmooth() {
        let w = 200, h = 150
        let checker = image(width: w, height: h) { x, y in ((x / 4 + y / 4) % 2 == 0) ? 30 : 220 }
        let gradient = image(width: w, height: h) { x, _ in UInt8(x * 255 / w) }
        let qc = FrameQuality.measure(checker, width: w, height: h)
        let qg = FrameQuality.measure(gradient, width: w, height: h)
        XCTAssertGreaterThan(qc.sharpness, qg.sharpness * 10)
    }

    func testDarkDetection() {
        let q = FrameQuality.measure(image(width: 100, height: 100) { _, _ in 20 }, width: 100, height: 100)
        XCTAssertTrue(q.isTooDark)
    }

    func testBlurDetectorIsRelative() {
        var d = BlurDetector()
        for _ in 0..<20 { XCTAssertTrue(d.isSharp(FrameQuality(sharpness: 500, brightness: 120))) }
        XCTAssertFalse(d.isSharp(FrameQuality(sharpness: 100, brightness: 120)))
        XCTAssertTrue(d.isSharp(FrameQuality(sharpness: 400, brightness: 120)))
    }
}
