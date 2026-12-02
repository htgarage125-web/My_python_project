import CoreMotion
import Foundation
import Observation
import simd

/// 端末の姿勢から「カメラが向いている方位 (yaw)」「仰俯角 (elevation)」「揺れ」を求める。
@Observable
final class MotionTracker {
    private(set) var yaw: Double = 0          // ラジアン, 水平面内の向き
    private(set) var elevation: Double = 0    // ラジアン, 上向きが正
    private(set) var rotationSpeed: Double = 0 // rad/s
    private(set) var gravity = SIMD3<Double>(0, 0, -1) // 端末座標系での重力 (単位: G)
    private(set) var isAvailable = false

    @ObservationIgnored private let manager = CMMotionManager()
    @ObservationIgnored private let queue = OperationQueue()

    /// 撮影してよいほど端末が静止しているか
    var isSteady: Bool { rotationSpeed < 0.35 }

    func start() {
        guard manager.isDeviceMotionAvailable else { return }
        isAvailable = true
        manager.deviceMotionUpdateInterval = 1.0 / 30.0
        // Z軸が鉛直、X軸は任意 (磁気センサー不要で、ドリフト補正あり)
        manager.startDeviceMotionUpdates(using: .xArbitraryCorrectedZVertical, to: queue) { [weak self] motion, _ in
            guard let self, let m = motion else { return }
            let q = m.attitude.quaternion
            let rot = simd_quatd(ix: q.x, iy: q.y, iz: q.z, r: q.w)
            // 背面カメラの視線 = 端末座標の -Z 方向。基準座標系に変換する
            let forward = rot.act(SIMD3<Double>(0, 0, -1))
            let yaw = atan2(forward.y, forward.x)
            let elevation = asin(max(-1, min(1, forward.z)))
            let r = m.rotationRate
            let speed = sqrt(r.x * r.x + r.y * r.y + r.z * r.z)
            let g = SIMD3<Double>(m.gravity.x, m.gravity.y, m.gravity.z)
            DispatchQueue.main.async {
                self.yaw = yaw
                self.elevation = elevation
                self.rotationSpeed = speed
                self.gravity = g
            }
        }
    }

    func stop() {
        manager.stopDeviceMotionUpdates()
    }
}
