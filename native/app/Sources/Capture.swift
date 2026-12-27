import AVFoundation
import CoreAudio
import ScreenCaptureKit

/// The sound of the Mac and the microphone, in one stream that is built again whenever it
/// stops, stands still, or the microphone changes.
@MainActor
final class Capture: NSObject {
    let them: Voice, me: Voice
    /// What the user has to know: nil when all is well.
    var onProblem: (Problem?) -> Void = { _ in }

    enum Problem { case notAllowed, broken }

    private var stream: SCStream?
    private var receiver: Receiver?
    private var watching: Timer?
    private var building = false
    private var failures = 0
    private var retryAt = Date.distantPast
    private var microphone: AudioDeviceID = 0
    /// For tests: recorded voices in the place of the microphone, or of both sides.
    private let microphoneFile: URL?, soundFile: URL?
    private var fileFeeds: [Task<Void, Never>] = []

    init(them: Voice, me: Voice, microphoneFile: URL?, soundFile: URL?) {
        self.them = them
        self.me = me
        self.microphoneFile = microphoneFile
        self.soundFile = soundFile
    }

    func start() async throws {
        if microphoneFile == nil {
            guard await AVCaptureDevice.requestAccess(for: .audio) else { throw Denied() }
        }
        if let microphoneFile { fileFeeds.append(feed(microphoneFile, to: me)) }
        if let soundFile { return fileFeeds.append(feed(soundFile, to: them)) }
        try await build()
        watching = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.watch() }
        }
    }

    func stop() async {
        watching?.invalidate()
        watching = nil
        fileFeeds.forEach { $0.cancel() }
        fileFeeds = []
        receiver?.active = false
        let old = stream
        (stream, receiver) = (nil, nil)
        try? await old?.stopCapture()
        them.quiet()
        me.quiet()
    }

    /// The new stream runs before the old one ends, so no word falls between them.
    private func build() async throws {
        building = true
        defer { building = false }
        microphone = defaultMicrophone()
        let content = try await SCShareableContent.excludingDesktopWindows(
            false, onScreenWindowsOnly: true)
        guard let display = content.displays.first else { throw Denied() }
        let settings = SCStreamConfiguration()
        settings.capturesAudio = true
        settings.captureMicrophone = microphoneFile == nil
        settings.excludesCurrentProcessAudio = true
        settings.sampleRate = 48000
        settings.channelCount = 1
        // The stream always has a picture; it is as small and as rare as possible, and dropped
        settings.width = 2
        settings.height = 2
        settings.minimumFrameInterval = CMTime(value: 60, timescale: 1)
        let receiver = Receiver(them: them, me: me) { [weak self] error in
            Task { @MainActor in
                note("capture stopped: \(error.localizedDescription)")
                self?.stream = nil
            }
        }
        let new = SCStream(
            filter: SCContentFilter(display: display, excludingWindows: []),
            configuration: settings, delegate: receiver)
        let queue = DispatchQueue(label: "capture", qos: .userInteractive)
        try new.addStreamOutput(receiver, type: .audio, sampleHandlerQueue: queue)
        if settings.captureMicrophone {
            try new.addStreamOutput(receiver, type: .microphone, sampleHandlerQueue: queue)
        }
        try await new.startCapture()
        let old = stream
        self.receiver?.active = false
        receiver.active = true
        (stream, self.receiver) = (new, receiver)
        try? await old?.stopCapture()
    }

    private func watch() {
        guard !building, Date() >= retryAt else { return }
        let now = Date()
        let still = now.timeIntervalSince(them.state().lastBuffer) > 2
        let deaf = microphoneFile == nil && now.timeIntervalSince(me.state().lastBuffer) > 2
        if stream != nil, !still, !deaf, microphone == defaultMicrophone() {
            if failures > 0 { onProblem(nil) }
            failures = 0
            return
        }
        rebuild(still ? "no sound data" : deaf ? "no microphone data" : "the microphone changed")
    }

    func rebuild(_ reason: String) {
        guard !building, watching != nil else { return }
        note("capture is built again: \(reason)")
        failures += 1
        if failures > 1 { onProblem(.broken) }
        retryAt = Date() + min(10, 2 * Double(failures))
        Task {
            do { try await build() } catch {
                note("capture cannot start: \(error.localizedDescription)")
                onProblem(CGPreflightScreenCaptureAccess() ? .broken : .notAllowed)
            }
        }
    }

    /// At the speed of speech.
    private func feed(_ url: URL, to voice: Voice) -> Task<Void, Never> {
        Task.detached(priority: .userInitiated) {
            guard let file = try? AVAudioFile(forReading: url) else { return note("no \(url.path)") }
            let format = file.processingFormat, started = Date()
            let step = AVAudioFrameCount(format.sampleRate / 50)
            while !Task.isCancelled, file.framePosition < file.length {
                guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: step),
                    (try? file.read(into: buffer, frameCount: step)) != nil
                else { return }
                voice.feed(buffer)
                let due = started + Double(file.framePosition) / format.sampleRate
                try? await Task.sleep(for: .seconds(max(0, due.timeIntervalSinceNow)))
            }
        }
    }
}

struct Denied: Error {}

private final class Receiver: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    let them: Voice, me: Voice, stopped: (Error) -> Void
    var active = false

    init(them: Voice, me: Voice, stopped: @escaping (Error) -> Void) {
        self.them = them
        self.me = me
        self.stopped = stopped
    }

    func stream(
        _ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType
    ) {
        guard active else { return }
        if type == .audio { them.feed(sample) } else if type == .microphone { me.feed(sample) }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        if active { stopped(error) }
    }
}

private func defaultMicrophone() -> AudioDeviceID {
    var address = AudioObjectPropertyAddress(
        mSelector: kAudioHardwarePropertyDefaultInputDevice,
        mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var device = AudioDeviceID(0)
    var size = UInt32(MemoryLayout<AudioDeviceID>.size)
    AudioObjectGetPropertyData(
        AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &device)
    return device
}
