// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "audiotap",
    platforms: [.macOS("14.2")],  // Core Audio process taps
    targets: [
        .executableTarget(name: "audiotap", path: "Sources/audiotap")
    ]
)
