// swift-tools-version:5.7
import PackageDescription

let package = Package(
    name: "scan3d-objcap",
    platforms: [.macOS(.v12)],
    targets: [
        .executableTarget(name: "scan3d-objcap", path: "Sources")
    ]
)
