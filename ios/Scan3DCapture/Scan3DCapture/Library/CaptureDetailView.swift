import ImageIO
import SwiftUI
import UIKit

/// 撮影データの詳細: 写真一覧、PCへの送信 (zip)、端末上での3D化。
struct CaptureDetailView: View {
    let folder: CaptureFolder
    @Environment(CaptureStore.self) private var store
    @Environment(\.dismiss) private var dismiss
    @State private var zipURL: URL?
    @State private var isZipping = false
    @State private var errorMessage: String?
    @State private var confirmDelete = false

    private let columns = [GridItem(.adaptive(minimum: 84), spacing: 4)]

    var body: some View {
        let images = folder.imageURLs
        let meta = store.loadMetadata(folder)
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                summary(images: images, meta: meta)
                actions
                pcInstructions(meta: meta)
                Text("写真 (\(images.count))").font(.headline)
                LazyVGrid(columns: columns, spacing: 4) {
                    ForEach(images, id: \.self) { url in
                        ThumbnailView(url: url, size: 84)
                    }
                }
            }
            .padding()
        }
        .navigationTitle(folder.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            Button(role: .destructive) { confirmDelete = true } label: { Image(systemName: "trash") }
        }
        .confirmationDialog("この撮影データを削除しますか?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("削除", role: .destructive) {
                store.delete(folder)
                dismiss()
            }
        }
        .alert("エラー", isPresented: .constant(errorMessage != nil)) {
            Button("OK") { errorMessage = nil }
        } message: { Text(errorMessage ?? "") }
    }

    private func summary(images: [URL], meta: CaptureMetadata?) -> some View {
        let depthCount = meta?.shots.filter(\.hasDepth).count ?? 0
        return VStack(alignment: .leading, spacing: 6) {
            HStack {
                Label("\(images.count) 枚", systemImage: "photo.stack")
                if depthCount > 0 { Label("深度 \(depthCount) 枚", systemImage: "camera.metering.matrix") }
                if let size = meta?.realSizeMillimeters { Label("\(Int(size)) mm", systemImage: "ruler") }
            }
            .font(.subheadline)
            if images.count < 20 {
                Label("枚数が少ないため、うまく3D化できない可能性があります (30枚以上推奨)", systemImage: "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(.orange)
            }
        }
    }

    private var actions: some View {
        VStack(spacing: 10) {
            if let zipURL {
                ShareLink(item: zipURL) {
                    Label("PC に送る (zip を共有)", systemImage: "square.and.arrow.up")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
            } else {
                Button {
                    makeZip()
                } label: {
                    if isZipping {
                        ProgressView().frame(maxWidth: .infinity)
                    } else {
                        Label("PC に送る準備 (zip 作成)", systemImage: "doc.zipper").frame(maxWidth: .infinity)
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(isZipping || folder.imageURLs.isEmpty)
            }

            NavigationLink {
                ReconstructionView(folder: folder)
            } label: {
                Label(folder.hasModel ? "3Dモデルを見る" : "この iPhone で3D化 (対応機種のみ)", systemImage: "cube.transparent")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .disabled(!folder.hasModel && !ReconstructionModel.isSupported)
        }
    }

    private func pcInstructions(meta: CaptureMetadata?) -> some View {
        let sizeArg = meta?.realSizeMillimeters.map { " --size \(Int($0))mm" } ?? " --size <最長辺>mm"
        let cmd = "scan3d run scan3d-\(folder.name).zip -o output\(sizeArg)"
        return VStack(alignment: .leading, spacing: 6) {
            Text("PC での3D化").font(.headline)
            Text("AirDrop 等で zip を PC に送り、次のコマンドを実行します。Blender / Fusion 360 / ZBrush 用のファイルが output に作られます。")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Text(cmd)
                    .font(.system(.caption, design: .monospaced))
                    .textSelection(.enabled)
                    .padding(8)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 8))
                Button {
                    UIPasteboard.general.string = cmd
                } label: { Image(systemName: "doc.on.doc") }
                    .accessibilityLabel("コマンドをコピー")
            }
        }
    }

    private func makeZip() {
        isZipping = true
        let store = store
        let folder = folder
        Task.detached {
            do {
                let url = try store.makeZip(of: folder)
                await MainActor.run { zipURL = url; isZipping = false }
            } catch {
                await MainActor.run { errorMessage = "zip を作成できません: \(error.localizedDescription)"; isZipping = false }
            }
        }
    }
}

/// HEIC を含む写真の縮小サムネイル (ImageIO で高速・省メモリに読み込む)。
struct ThumbnailView: View {
    let url: URL?
    let size: CGFloat
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            Color(.secondarySystemBackground)
            if let image {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                Image(systemName: "photo").foregroundStyle(.secondary)
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .task(id: url) {
            guard let url else { return }
            let px = size * UIScreen.main.scale
            image = await Task.detached { Self.load(url: url, maxPixel: px) }.value
        }
    }

    static func load(url: URL, maxPixel: CGFloat) -> UIImage? {
        guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
        let opts: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,  // EXIF の回転を反映
            kCGImageSourceThumbnailMaxPixelSize: maxPixel,
        ]
        guard let cg = CGImageSourceCreateThumbnailAtIndex(src, 0, opts as CFDictionary) else { return nil }
        return UIImage(cgImage: cg)
    }
}
