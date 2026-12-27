import Foundation

/// The Python part: translates, suggests and keeps the text. It speaks lines of JSON and ends
/// when its input closes, so it cannot outlive this app.
final class Brain: @unchecked Sendable {
    private let process = Process()
    private let input = Pipe(), output = Pipe()
    private let writing = DispatchQueue(label: "brain")

    init(
        command: [String], receive: @escaping ([String: Any]) -> Void, ended: @escaping () -> Void
    ) throws {
        process.executableURL = URL(fileURLWithPath: command[0])
        process.arguments = Array(command.dropFirst())
        process.standardInput = input
        process.standardOutput = output
        // An app that was double-clicked does not have the PATH of the terminal
        var environment = ProcessInfo.processInfo.environment
        let home = NSHomeDirectory()
        environment["PATH"] =
            "\(home)/.local/bin:\(home)/.bun/bin:/opt/homebrew/bin:/usr/local/bin:"
            + (environment["PATH"] ?? "/usr/bin:/bin")
        process.environment = environment
        _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        var rest = Data()
        output.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty {
                handle.readabilityHandler = nil
                return DispatchQueue.main.async(execute: ended)
            }
            rest += data
            while let end = rest.firstIndex(of: 10) {
                let line = rest[rest.startIndex..<end]
                rest = Data(rest[rest.index(after: end)...])
                if let message = try? JSONSerialization.jsonObject(with: line) as? [String: Any] {
                    DispatchQueue.main.async { receive(message) }
                }
            }
        }
        try process.run()
    }

    func send(_ message: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: message) else { return }
        line.append(10)
        writing.async { [input] in try? input.fileHandleForWriting.write(contentsOf: line) }
    }

    /// Lets it write the transcript and stop its own helpers.
    func end() {
        writing.sync { try? input.fileHandleForWriting.close() }
        let limit = Date() + 4
        while process.isRunning, Date() < limit { usleep(20_000) }
        if process.isRunning { kill(process.processIdentifier, SIGKILL) }
    }
}
