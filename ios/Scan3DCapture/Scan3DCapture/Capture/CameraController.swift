import AVFoundation
import Foundation
import Observation

/// 背面カメラの制御: プレビュー、フレーム品質の解析、深度つき HEIC 写真の撮影。
@Observable
final class CameraController: NSObject {
    enum Status: Equatable {
        case idle, running, unauthorized, failed(String)
    }

    private(set) var status: Status = .idle
    private(set) var quality = FrameQuality(sharpness: 0, brightness: 128)
    private(set) var isSharp = true
    private(set) var depthSupported = false
    private(set) var cameraName = ""
    private(set) var isCapturingPhoto = false

    @ObservationIgnored let session = AVCaptureSession()
    @ObservationIgnored private let sessionQueue = DispatchQueue(label: "scan3d.camera.session")
    @ObservationIgnored private let videoQueue = DispatchQueue(label: "scan3d.camera.video")
    @ObservationIgnored private let photoOutput = AVCapturePhotoOutput()
    @ObservationIgnored private let videoOutput = AVCaptureVideoDataOutput()
    @ObservationIgnored private var blur = BlurDetector()
    @ObservationIgnored private var frameCounter = 0
    @ObservationIgnored private var inFlight: [Int64: PhotoDelegate] = [:]
    @ObservationIgnored private var configured = false

    func start() {
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized:
            startSession()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { granted in
                DispatchQueue.main.async {
                    if granted { self.startSession() } else { self.status = .unauthorized }
                }
            }
        default:
            status = .unauthorized
        }
    }

    func stop() {
        sessionQueue.async { if self.session.isRunning { self.session.stopRunning() } }
    }

    private func startSession() {
        sessionQueue.async {
            do {
                if !self.configured {
                    try self.configure()
                    self.configured = true
                }
                self.session.startRunning()
                DispatchQueue.main.async { self.status = .running }
            } catch {
                DispatchQueue.main.async { self.status = .failed(error.localizedDescription) }
            }
        }
    }

    /// 深度を取れるカメラを優先 (LiDAR > デュアル広角 > 広角)。
    /// 深度つきHEICは Mac の Object Capture で精度向上に使われる。
    private func bestDevice() -> AVCaptureDevice? {
        let types: [AVCaptureDevice.DeviceType] = [.builtInLiDARDepthCamera, .builtInDualWideCamera, .builtInDualCamera, .builtInWideAngleCamera]
        let discovery = AVCaptureDevice.DiscoverySession(deviceTypes: types, mediaType: .video, position: .back)
        for t in types {
            if let d = discovery.devices.first(where: { $0.deviceType == t }) { return d }
        }
        return nil
    }

    private func configure() throws {
        guard let device = bestDevice() else { throw CameraError.noCamera }
        session.beginConfiguration()
        defer { session.commitConfiguration() }
        session.sessionPreset = .photo

        let input = try AVCaptureDeviceInput(device: device)
        guard session.canAddInput(input) else { throw CameraError.cannotAddInput }
        session.addInput(input)

        guard session.canAddOutput(photoOutput) else { throw CameraError.cannotAddOutput }
        session.addOutput(photoOutput)
        photoOutput.maxPhotoQualityPrioritization = .quality
        if photoOutput.isDepthDataDeliverySupported {
            photoOutput.isDepthDataDeliveryEnabled = true
        }

        videoOutput.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange]
        videoOutput.alwaysDiscardsLateVideoFrames = true
        videoOutput.setSampleBufferDelegate(self, queue: videoQueue)
        if session.canAddOutput(videoOutput) { session.addOutput(videoOutput) }

        // 縦持ち固定のアプリなので、写真も縦向きに (EXIF の回転情報として記録される)
        if let conn = photoOutput.connection(with: .video), conn.isVideoRotationAngleSupported(90) {
            conn.videoRotationAngle = 90
        }

        // 被写体に合わせた連続オートフォーカス・露出
        try device.lockForConfiguration()
        if device.isFocusModeSupported(.continuousAutoFocus) { device.focusMode = .continuousAutoFocus }
        if device.isExposureModeSupported(.continuousAutoExposure) { device.exposureMode = .continuousAutoExposure }
        if device.isAutoFocusRangeRestrictionSupported { device.autoFocusRangeRestriction = .near }
        device.unlockForConfiguration()

        let depth = photoOutput.isDepthDataDeliveryEnabled
        let name = device.localizedName
        DispatchQueue.main.async {
            self.depthSupported = depth
            self.cameraName = name
        }
    }

    /// 写真を撮って HEIC として保存する。完了時に (成功したか, 深度つきか) を返す。
    func capturePhoto(to url: URL, completion: @escaping (Result<Bool, Error>) -> Void) {
        guard status == .running, !isCapturingPhoto else { return }
        isCapturingPhoto = true
        sessionQueue.async {
            let settings: AVCapturePhotoSettings
            if self.photoOutput.availablePhotoCodecTypes.contains(.hevc) {
                settings = AVCapturePhotoSettings(format: [AVVideoCodecKey: AVVideoCodecType.hevc])
            } else {
                settings = AVCapturePhotoSettings()
            }
            settings.photoQualityPrioritization = .balanced  // 連続撮影のため速度とのバランス
            settings.flashMode = .off
            if self.photoOutput.isDepthDataDeliveryEnabled {
                settings.isDepthDataDeliveryEnabled = true
                settings.embedsDepthDataInPhoto = true
            }
            let id = settings.uniqueID
            let delegate = PhotoDelegate(url: url) { [weak self] result in
                DispatchQueue.main.async {
                    self?.isCapturingPhoto = false
                    self?.sessionQueue.async { self?.inFlight[id] = nil }
                    completion(result)
                }
            }
            self.inFlight[id] = delegate
            self.photoOutput.capturePhoto(with: settings, delegate: delegate)
        }
    }

    enum CameraError: LocalizedError {
        case noCamera, cannotAddInput, cannotAddOutput, noData
        var errorDescription: String? {
            switch self {
            case .noCamera: return "背面カメラが見つかりません"
            case .cannotAddInput, .cannotAddOutput: return "カメラを初期化できません"
            case .noData: return "写真データを取得できませんでした"
            }
        }
    }
}

extension CameraController: AVCaptureVideoDataOutputSampleBufferDelegate {
    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        frameCounter += 1
        guard frameCounter % 3 == 0,  // 10fps 程度で十分
              let pb = CMSampleBufferGetImageBuffer(sampleBuffer),
              let q = FrameQuality.measure(pixelBuffer: pb) else { return }
        let sharp = blur.isSharp(q)
        DispatchQueue.main.async {
            self.quality = q
            self.isSharp = sharp
        }
    }
}

/// 1枚の撮影ごとの delegate。撮影データをファイルに書き出す。
private final class PhotoDelegate: NSObject, AVCapturePhotoCaptureDelegate {
    let url: URL
    let completion: (Result<Bool, Error>) -> Void

    init(url: URL, completion: @escaping (Result<Bool, Error>) -> Void) {
        self.url = url
        self.completion = completion
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        if let error {
            completion(.failure(error))
            return
        }
        guard let data = photo.fileDataRepresentation() else {
            completion(.failure(CameraController.CameraError.noData))
            return
        }
        do {
            try data.write(to: url, options: .atomic)
            completion(.success(photo.depthData != nil))
        } catch {
            completion(.failure(error))
        }
    }
}
