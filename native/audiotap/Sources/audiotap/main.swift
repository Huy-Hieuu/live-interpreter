// audiotap: captures system audio or one application's audio with a Core Audio process tap, or the
// microphone, and writes it to standard output as 16 kHz mono 16-bit little-endian PCM.
//
// Usage:
//   audiotap                  all system audio
//   audiotap --app <bundle>   only the processes of one application, including its helpers
//   audiotap --mic            the default input device
//   audiotap --list-apps      running applications: "<bundle identifier>\t<name>" per line
//   audiotap --check          permissions: "system-audio <state>" and "microphone <state>"
//
// Status lines on standard error: "started <format>", "waiting <bundle>", "device-changed",
// "processes-changed", "error permission: <text>", "error: <text>".
// Exit codes: 0 terminated, 1 error, 2 permission denied, 3 the device changed,
// 4 the application's audio processes changed. The client restarts the helper after 3 and 4.

import AVFoundation
import AppKit
import CoreAudio
import Foundation

let outputFormat = AVAudioFormat(
    commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true)!

func status(_ line: String) {
    FileHandle.standardError.write(Data((line + "\n").utf8))
}

func fail(_ line: String, code: Int32 = 1) -> Never {
    status(line)
    exit(code)
}

// MARK: Core Audio properties

func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(
        mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
}

let systemObject = AudioObjectID(kAudioObjectSystemObject)

func value<T: BitwiseCopyable>(
    _ object: AudioObjectID, _ selector: AudioObjectPropertySelector, _ initial: T
) -> T? {
    var where_ = address(selector)
    var size = UInt32(MemoryLayout<T>.size)
    var result = initial
    let err = withUnsafeMutablePointer(to: &result) {
        AudioObjectGetPropertyData(object, &where_, 0, nil, &size, $0)
    }
    return err == noErr ? result : nil
}

func string(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> String? {
    var where_ = address(selector)
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    var result: Unmanaged<CFString>?
    let err = AudioObjectGetPropertyData(object, &where_, 0, nil, &size, &result)
    guard err == noErr, let result else { return nil }
    return result.takeRetainedValue() as String
}

func objects(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> [AudioObjectID] {
    var where_ = address(selector)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(object, &where_, 0, nil, &size) == noErr, size > 0 else {
        return []
    }
    var result = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    guard AudioObjectGetPropertyData(object, &where_, 0, nil, &size, &result) == noErr else {
        return []
    }
    return result
}

/// Audio process objects of an application: its own bundle identifier and helpers below it,
/// such as com.google.Chrome.helper for com.google.Chrome.
func processes(of bundle: String) -> [AudioObjectID] {
    objects(systemObject, kAudioHardwarePropertyProcessObjectList).filter { process in
        guard let id = string(process, kAudioProcessPropertyBundleID) else { return false }
        return id == bundle || id.hasPrefix(bundle + ".")
    }
}

// MARK: Permissions

/// The system audio recording permission of the responsible application (the terminal when
/// started from one). There is no public API; this is the TCC preflight call that tools such
/// as AudioCap use. It never prompts.
func systemAudioPermission() -> String {
    typealias Preflight = @convention(c) (CFString, CFDictionary?) -> Int
    guard
        let handle = dlopen(
            "/System/Library/PrivateFrameworks/TCC.framework/Versions/A/TCC", RTLD_NOW),
        let symbol = dlsym(handle, "TCCAccessPreflight")
    else { return "unknown" }
    switch unsafeBitCast(symbol, to: Preflight.self)("kTCCServiceAudioCapture" as CFString, nil) {
    case 0: return "granted"
    case 1: return "denied"
    default: return "not-determined"
    }
}

func microphonePermission() -> String {
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized: return "granted"
    case .denied: return "denied"
    case .restricted: return "restricted"
    case .notDetermined: return "not-determined"
    @unknown default: return "unknown"
    }
}

// MARK: Capture

/// Reads one device and writes what it hears to standard output.
class Capture {
    var device = AudioObjectID(kAudioObjectUnknown)
    var procID: AudioDeviceIOProcID?
    let queue = DispatchQueue(label: "audiotap.io", qos: .userInteractive)

    func start() {}

    func read(_ from: AudioObjectID, _ inputFormat: AVAudioFormat) {
        device = from
        guard let converter = AVAudioConverter(from: inputFormat, to: outputFormat) else {
            fail("error: unsupported audio format")
        }
        if inputFormat.channelCount > 2 {
            converter.channelMap = [0]  // an audio interface: the first input
        } else {
            converter.downmix = true
        }
        var err = AudioDeviceCreateIOProcIDWithBlock(&procID, device, queue) { _, input, _, _, _ in
            guard
                let buffer = AVAudioPCMBuffer(
                    pcmFormat: inputFormat, bufferListNoCopy: input, deallocator: nil)
            else { return }
            Capture.write(Capture.convert(buffer, converter))
        }
        guard err == noErr else { fail("error: cannot read the capture device (\(err))") }
        err = AudioDeviceStart(device, procID)
        guard err == noErr else { fail("error: cannot start capture (\(err))") }
        status("started \(Int(inputFormat.sampleRate)) Hz, \(inputFormat.channelCount) channels")
    }

    static func convert(_ input: AVAudioPCMBuffer, _ converter: AVAudioConverter) -> AVAudioPCMBuffer? {
        let ratio = outputFormat.sampleRate / input.format.sampleRate
        let capacity = AVAudioFrameCount(Double(input.frameLength) * ratio) + 32
        guard let output = AVAudioPCMBuffer(pcmFormat: outputFormat, frameCapacity: capacity) else {
            return nil
        }
        var given = false
        var error: NSError?
        converter.convert(to: output, error: &error) { _, inputStatus in
            if given {
                inputStatus.pointee = .noDataNow
                return nil
            }
            given = true
            inputStatus.pointee = .haveData
            return input
        }
        return error == nil ? output : nil
    }

    static func write(_ buffer: AVAudioPCMBuffer?) {
        guard let buffer, buffer.frameLength > 0, let samples = buffer.int16ChannelData else { return }
        var pointer = UnsafeRawPointer(samples[0])
        var left = Int(buffer.frameLength) * 2
        while left > 0 {
            let written = Foundation.write(STDOUT_FILENO, pointer, left)
            if written <= 0 { exit(0) }  // the reader is gone: the client stopped
            pointer += written
            left -= written
        }
    }

    func stop() {
        guard let procID else { return }
        AudioDeviceStop(device, procID)
        AudioDeviceDestroyIOProcID(device, procID)
    }
}

final class Microphone: Capture {
    override func start() {
        guard
            let input = value(systemObject, kAudioHardwarePropertyDefaultInputDevice, AudioObjectID(0)),
            input != kAudioObjectUnknown
        else { fail("error: no input device") }
        // A headset changes its rate when its microphone starts: the format has to be read again
        listen(kAudioDevicePropertyNominalSampleRate, of: input) { finish(3, "device-changed") }
        var where_ = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyStreamFormat, mScope: kAudioObjectPropertyScopeInput,
            mElement: kAudioObjectPropertyElementMain)
        var format = AudioStreamBasicDescription()
        var size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        let err = AudioObjectGetPropertyData(input, &where_, 0, nil, &size, &format)
        let layout = AVAudioChannelLayout(
            layoutTag: kAudioChannelLayoutTag_DiscreteInOrder | max(format.mChannelsPerFrame, 1))
        guard err == noErr,
            let inputFormat = format.mChannelsPerFrame > 2
                ? AVAudioFormat(streamDescription: &format, channelLayout: layout)
                : AVAudioFormat(streamDescription: &format)
        else { fail("error: the input device has no usable format") }
        read(input, inputFormat)
    }
}

final class Tap: Capture {
    let bundle: String?
    var tapID = AudioObjectID(kAudioObjectUnknown)
    var aggregateID = AudioObjectID(kAudioObjectUnknown)
    var tapped: [AudioObjectID] = []

    init(bundle: String?) { self.bundle = bundle }

    override func start() {
        let description: CATapDescription
        if let bundle {
            tapped = processes(of: bundle)
            if tapped.isEmpty {
                status("waiting \(bundle)")  // starts when the application first plays audio
                return
            }
            description = CATapDescription(stereoMixdownOfProcesses: tapped)
        } else {
            description = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
        }
        description.uuid = UUID()
        description.name = "live-interpreter"
        description.isPrivate = true
        description.muteBehavior = .unmuted  // the user keeps hearing the audio
        var err = AudioHardwareCreateProcessTap(description, &tapID)
        guard err == noErr else { fail("error: cannot create the audio tap (\(err))") }

        guard
            let output = value(systemObject, kAudioHardwarePropertyDefaultOutputDevice, AudioObjectID(0)),
            let outputUID = string(output, kAudioDevicePropertyDeviceUID)
        else { fail("error: no output device") }
        let aggregate: [String: Any] = [
            kAudioAggregateDeviceNameKey: "live-interpreter tap",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: outputUID,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            // With auto start, the device waits for the first playback, and until then macOS also
            // holds back a microphone that is opened after it.
            kAudioAggregateDeviceTapAutoStartKey: false,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: outputUID]],
            kAudioAggregateDeviceTapListKey: [
                [kAudioSubTapDriftCompensationKey: true, kAudioSubTapUIDKey: description.uuid.uuidString]
            ],
        ]
        err = AudioHardwareCreateAggregateDevice(aggregate as CFDictionary, &aggregateID)
        guard err == noErr else { fail("error: cannot create the capture device (\(err))") }

        guard var format = value(tapID, kAudioTapPropertyFormat, AudioStreamBasicDescription()),
            let inputFormat = AVAudioFormat(streamDescription: &format)
        else { fail("error: unsupported tap format") }
        read(aggregateID, inputFormat)
    }

    override func stop() {
        super.stop()
        if aggregateID != kAudioObjectUnknown { AudioHardwareDestroyAggregateDevice(aggregateID) }
        if tapID != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tapID) }
    }
}

// MARK: Main

func listen(
    _ selector: AudioObjectPropertySelector, of object: AudioObjectID = systemObject,
    _ handler: @escaping () -> Void
) {
    var where_ = address(selector)
    AudioObjectAddPropertyListenerBlock(object, &where_, .main) { _, _ in handler() }
}

let arguments = Array(CommandLine.arguments.dropFirst())
switch arguments.first {
case "--list-apps":
    for app in NSWorkspace.shared.runningApplications where app.activationPolicy == .regular {
        if let bundle = app.bundleIdentifier {
            print("\(bundle)\t\(app.localizedName ?? bundle)")
        }
    }
    exit(0)
case "--check":
    print("system-audio \(systemAudioPermission())")
    print("microphone \(microphonePermission())")
    exit(0)
case "--app" where arguments.count == 2, "--mic", nil:
    break
default:
    fail("error: usage: audiotap [--app <bundle identifier> | --mic | --list-apps | --check]")
}

let useMicrophone = arguments.first == "--mic"
if useMicrophone ? ["denied", "restricted"].contains(microphonePermission())
    : systemAudioPermission() == "denied"
{
    let what = useMicrophone ? "the microphone" : "system audio recording"
    fail("error permission: \(what) is not allowed", code: 2)
}
signal(SIGPIPE, SIG_IGN)
let tap = Tap(bundle: arguments.count == 2 ? arguments[1] : nil)
let capture: Capture = useMicrophone ? Microphone() : tap

func finish(_ code: Int32, _ line: String? = nil) -> Never {
    if let line { status(line) }
    capture.stop()
    exit(code)
}

var signals: [DispatchSourceSignal] = []
for number in [SIGTERM, SIGINT] {
    signal(number, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
    source.setEventHandler { finish(0) }
    source.resume()
    signals.append(source)
}
listen(
    useMicrophone
        ? kAudioHardwarePropertyDefaultInputDevice : kAudioHardwarePropertyDefaultOutputDevice
) { finish(3, "device-changed") }
if let bundle = tap.bundle {
    listen(kAudioHardwarePropertyProcessObjectList) {
        let now = processes(of: bundle)
        if tap.tapped.isEmpty {
            if !now.isEmpty { tap.start() }
        } else if Set(now) != Set(tap.tapped) {
            finish(4, "processes-changed")
        }
    }
}
if useMicrophone && microphonePermission() == "not-determined" {
    AVCaptureDevice.requestAccess(for: .audio) { allowed in
        DispatchQueue.main.async {
            if allowed { capture.start() }
            else { finish(2, "error permission: the microphone is not allowed") }
        }
    }
} else {
    capture.start()
}
dispatchMain()
