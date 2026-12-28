// swift-tools-version:6.0
import PackageDescription

let package = Package(
    name: "LiveInterpreter",
    platforms: [.macOS("26.0")],  // SpeechAnalyzer
    targets: [.executableTarget(name: "LiveInterpreter", path: "Sources")],
    swiftLanguageModes: [.v5]
)
