import RealityKit
import SwiftUI

/// ホーム: 撮影方法を選び、過去の撮影データを一覧する。
struct HomeView: View {
    @Environment(CaptureStore.self) private var store
    @State private var path: [CaptureFolder] = []
    @State private var showGuided = false
    @State private var showObjectCapture = false
    @State private var showTips = false

    private var objectCaptureSupported: Bool { ObjectCaptureSession.isSupported }

    var body: some View {
        NavigationStack(path: $path) {
            List {
                Section {
                    if objectCaptureSupported {
                        modeButton(
                            title: "LiDAR オブジェクトキャプチャ",
                            subtitle: "Apple の自動ガイドで撮影。端末上で3Dモデルまで作れます (おすすめ)",
                            icon: "cube.transparent", tint: .purple
                        ) { showObjectCapture = true }
                    }
                    modeButton(
                        title: "写真ガイド撮影",
                        subtitle: "被写体の周りを歩くと自動で撮影。PC の scan3d で3D化します (全 iPhone 対応)",
                        icon: "camera.viewfinder", tint: .blue
                    ) { showGuided = true }
                    Button {
                        showTips = true
                    } label: {
                        Label("上手に撮るコツ", systemImage: "lightbulb")
                    }
                } header: {
                    Text("新しくスキャン")
                }

                Section {
                    if store.captures.isEmpty {
                        Text("まだ撮影データはありません").foregroundStyle(.secondary)
                    }
                    ForEach(store.captures) { capture in
                        NavigationLink(value: capture) {
                            CaptureRow(capture: capture)
                        }
                    }
                    .onDelete { offsets in
                        for i in offsets { store.delete(store.captures[i]) }
                    }
                } header: {
                    Text("撮影データ")
                }
            }
            .navigationTitle("Scan3D")
            .navigationDestination(for: CaptureFolder.self) { CaptureDetailView(folder: $0) }
            .refreshable { store.reload() }
            .fullScreenCover(isPresented: $showGuided) {
                GuidedCaptureView(store: store) { folder in path = [folder] }
            }
            .fullScreenCover(isPresented: $showObjectCapture) {
                ObjectCaptureFlowView(store: store) { folder in path = [folder] }
            }
            .sheet(isPresented: $showTips) { TipsView() }
        }
    }

    private func modeButton(title: String, subtitle: String, icon: String, tint: Color, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 14) {
                Image(systemName: icon)
                    .font(.title2)
                    .foregroundStyle(.white)
                    .frame(width: 48, height: 48)
                    .background(tint.gradient, in: RoundedRectangle(cornerRadius: 12))
                VStack(alignment: .leading, spacing: 3) {
                    Text(title).font(.headline).foregroundStyle(.primary)
                    Text(subtitle).font(.caption).foregroundStyle(.secondary)
                }
            }
            .padding(.vertical, 4)
        }
    }
}

struct CaptureRow: View {
    let capture: CaptureFolder

    var body: some View {
        HStack(spacing: 12) {
            ThumbnailView(url: capture.imageURLs.first, size: 56)
            VStack(alignment: .leading, spacing: 2) {
                Text(capture.name).font(.subheadline.monospacedDigit())
                HStack(spacing: 6) {
                    Text("\(capture.imageURLs.count) 枚")
                    if capture.hasModel {
                        Label("3Dモデルあり", systemImage: "cube.fill").labelStyle(.titleAndIcon).foregroundStyle(.green)
                    }
                }
                .font(.caption)
                .foregroundStyle(.secondary)
            }
        }
    }
}

struct TipsView: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                tip("arrow.triangle.2.circlepath", "被写体の周りを1周、高さを変えてもう1周", "30〜80枚が目安。隣の写真と60%以上重なるように少しずつ回ります。")
                tip("sun.max", "明るく、影の少ない場所で", "曇りの日の屋外や、明るい室内が最適。フラッシュは使いません。")
                tip("square.grid.3x3", "模様のある紙の上に置く", "新聞紙などを敷くと位置合わせが安定し、床の自動除去もうまくいきます。")
                tip("sparkles", "苦手な物", "透明・鏡面・光沢・真っ白な物は形が崩れます。艶消しスプレーやマスキングテープで模様を付けると改善します。")
                tip("hand.raised", "被写体は動かさない", "撮影中は被写体ではなく自分が動きます (裏返す場合は LiDAR モードの「裏返して撮影」を使用)。")
                tip("ruler", "最長辺を測っておく", "完了時に入力すると、PC の scan3d で実寸 (mm) のモデルになります。")
            }
            .navigationTitle("上手に撮るコツ")
            .toolbar { Button("閉じる") { dismiss() } }
        }
    }

    private func tip(_ icon: String, _ title: String, _ body: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon).font(.title3).foregroundStyle(.tint).frame(width: 28)
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.headline)
                Text(body).font(.callout).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
    }
}
