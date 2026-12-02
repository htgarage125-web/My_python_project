import AVFoundation
import SwiftUI
import UIKit

/// AVCaptureSession の映像を表示する SwiftUI ビュー。
struct CameraPreview: UIViewRepresentable {
    let session: AVCaptureSession

    final class PreviewView: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
        var previewLayer: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
    }

    func makeUIView(context: Context) -> PreviewView {
        let view = PreviewView()
        view.previewLayer.session = session
        view.previewLayer.videoGravity = .resizeAspectFill
        if let conn = view.previewLayer.connection, conn.isVideoRotationAngleSupported(90) {
            conn.videoRotationAngle = 90
        }
        return view
    }

    func updateUIView(_ uiView: PreviewView, context: Context) {
        if let conn = uiView.previewLayer.connection, conn.isVideoRotationAngleSupported(90), conn.videoRotationAngle != 90 {
            conn.videoRotationAngle = 90
        }
    }
}
