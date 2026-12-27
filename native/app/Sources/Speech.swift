import AVFoundation
import Speech

/// One side of the call: turns its sound into words on this Mac, and says when a voice starts
/// and stops. Sound is never written to disk.
final class Voice: @unchecked Sendable {
    enum Side: String { case them, me }

    let side: Side
    let send: ([String: Any]) -> Void
    /// Loudness since it was last read, from 0 to 1.
    private(set) var loudness: Float = 0
    /// Exact digital silence since then; nil while there is sound.
    private(set) var silentSince: Date?
    private(set) var lastBuffer = Date.distantPast

    private let origin: Date
    private let queue: DispatchQueue
    /// The words of the recognition come in steps of about a second. For the client a second one
    /// runs half a step apart, so the last words of a question are there up to half a second
    /// sooner; `client/live/ahead.py` joins the two.
    private static let step = 0.96
    private var analyzers: [SpeechAnalyzer] = []
    private var inputs: [AsyncStream<AnalyzerInput>.Continuation] = []
    private var format: AVAudioFormat?
    private var converter: AVAudioConverter?
    private var fedSeconds = 0.0
    private var fedSince = Date()
    private var behind = false
    private var wordsAt = Date.distantPast  // or when this voice started
    private var slow = false
    private var unheard = false  // a voice that no words have come for yet
    private var segment = 0
    private var speaking = false
    private var above = 0.0, below = 0.0  // seconds over and under the threshold
    private var peakDb: Float = -30  // of recent speech
    private var phraseDb: Float = -120
    private var phraseStart: Int?  // where the voice of this segment began, in ms

    init(_ side: Side, origin: Date, send: @escaping ([String: Any]) -> Void) {
        self.side = side
        self.origin = origin
        self.send = send
        queue = DispatchQueue(label: "voice.\(side.rawValue)", qos: .userInteractive)
    }

    private var nowMs: Int { Int(Date().timeIntervalSince(origin) * 1000) }

    func start() async throws {
        let first = try await recognise(shift: 0) { [weak self] in self?.heard($0) }
        var all = [first]
        if side == .them {
            all.append(try await recognise(shift: Self.step / 2) { [weak self] in self?.ahead($0) })
        }
        queue.sync {
            format = first.format
            analyzers = all.map(\.analyzer)
            inputs = all.map(\.input)
            converter = nil
            fedSeconds = 0
            fedSince = Date()
        }
    }

    private typealias Running = (
        analyzer: SpeechAnalyzer, input: AsyncStream<AnalyzerInput>.Continuation,
        format: AVAudioFormat?
    )

    private func recognise(
        shift: Double, heard: @escaping (SpeechTranscriber.Result) -> Void
    ) async throws -> Running {
        let transcriber = SpeechTranscriber(
            locale: Locale(identifier: "en-US"), transcriptionOptions: [],
            reportingOptions: [.volatileResults, .fastResults], attributeOptions: [])
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
            try await request.downloadAndInstall()  // once per Mac
        }
        let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber])
        // Without a high priority a busy Mac lets the words of a call wait for many seconds
        let analyzer = SpeechAnalyzer(
            modules: [transcriber],
            options: .init(priority: .userInitiated, modelRetention: .whileInUse))
        let (stream, input) = AsyncStream<AnalyzerInput>.makeStream()
        try await analyzer.start(inputSequence: stream)
        if shift > 0, let format,
            let silence = AVAudioPCMBuffer(
                pcmFormat: format, frameCapacity: AVAudioFrameCount(shift * format.sampleRate))
        {
            silence.frameLength = silence.frameCapacity
            for buffer in UnsafeMutableAudioBufferListPointer(silence.mutableAudioBufferList) {
                memset(buffer.mData, 0, Int(buffer.mDataByteSize))
            }
            input.yield(AnalyzerInput(buffer: silence))
        }
        Task { [weak self] in
            do {
                for try await result in transcriber.results { heard(result) }
            } catch {
                note("\(self?.side.rawValue ?? "") speech: \(error)")
                await self?.restart()
            }
        }
        return (analyzer, input, format)
    }

    private func restart() async {
        // Stopped on purpose, or the other one has failed as well and starts both
        guard queue.sync(execute: { !inputs.isEmpty }) else { return }
        await stop()
        try? await Task.sleep(for: .milliseconds(300))
        do { try await start() } catch { note("speech cannot start again: \(error)") }
    }

    func stop() async {
        let old = queue.sync {
            inputs.forEach { $0.finish() }
            inputs = []
            defer { analyzers = [] }
            return analyzers
        }
        for analyzer in old { await analyzer.cancelAndFinishNow() }
    }

    private func ahead(_ result: SpeechTranscriber.Result) {
        let text = String(result.text.characters).trimmingCharacters(in: .whitespaces)
        queue.async { [self] in
            if text.isEmpty { return }
            let late = fedSeconds + Self.step / 2 - result.range.end.seconds
            let end = nowMs - Int(max(0, late.isFinite ? late : 0) * 1000)
            send(["ahead": text, "final": result.isFinal, "end": end])
        }
    }

    private func heard(_ result: SpeechTranscriber.Result) {
        let text = String(result.text.characters).trimmingCharacters(in: .whitespaces)
        queue.async { [self] in
            if text.isEmpty { return }
            let late = fedSeconds - result.range.end.seconds
            wordsAt = Date()
            unheard = false
            if slow, late < 2 { setSlow(false) }
            let end = nowMs - Int(max(0, late.isFinite ? late : 0) * 1000)
            send([
                "hear": side.rawValue, "seg": segment, "text": text, "final": result.isFinal,
                "start": min(phraseStart ?? end, end), "end": end, "db": Int(phraseDb),
            ])
            if result.isFinal {
                segment += 1
                phraseDb = -120
                phraseStart = speaking ? end : nil
            }
        }
    }

    func feed(_ sample: CMSampleBuffer) {
        guard sample.isValid, var description = sample.formatDescription?.audioStreamBasicDescription,
            let source = AVAudioFormat(streamDescription: &description), sample.numSamples > 0,
            let buffer = AVAudioPCMBuffer(
                pcmFormat: source, frameCapacity: AVAudioFrameCount(sample.numSamples))
        else { return }
        buffer.frameLength = buffer.frameCapacity
        guard
            CMSampleBufferCopyPCMDataIntoAudioBufferList(
                sample, at: 0, frameCount: Int32(sample.numSamples),
                into: buffer.mutableAudioBufferList) == noErr
        else { return }
        feed(buffer)
    }

    func feed(_ buffer: AVAudioPCMBuffer) {
        queue.async { [self] in
            lastBuffer = Date()
            guard let format, !inputs.isEmpty else { return }
            if converter?.inputFormat != buffer.format {
                converter = AVAudioConverter(from: buffer.format, to: format)
            }
            let seconds = Double(buffer.frameLength) / buffer.format.sampleRate
            guard let converter,
                let out = AVAudioPCMBuffer(
                    pcmFormat: format,
                    frameCapacity: AVAudioFrameCount(seconds * format.sampleRate) + 32)
            else { return }
            var used = false
            converter.convert(to: out, error: nil) { _, status in
                status.pointee = used ? .noDataNow : .haveData
                defer { used = true }
                return used ? nil : buffer
            }
            guard out.frameLength > 0 else { return }
            measure(out)
            fedSeconds += Double(out.frameLength) / format.sampleRate
            let lag = Date().timeIntervalSince(fedSince) - fedSeconds
            if behind != (lag > 1) {
                behind.toggle()
                note("\(side.rawValue) sound is \(String(format: "%.1f", lag)) s behind")
            }
            for input in inputs { input.yield(AnalyzerInput(buffer: out)) }
        }
    }

    /// The pause at the end of a sentence comes from the loudness, long before the words are final.
    /// Do not call `finalize` there to get them sooner: it made the recogniser invent words and
    /// lose a question.
    private func measure(_ buffer: AVAudioPCMBuffer) {
        guard let samples = buffer.int16ChannelData?[0] else { return }
        let rate = buffer.format.sampleRate, step = Int(rate / 50)
        var start = 0
        while start < Int(buffer.frameLength) {
            let end = min(start + step, Int(buffer.frameLength))
            var sum: Float = 0
            for i in start..<end { let v = Float(samples[i]) / 32768; sum += v * v }
            let db = 10 * log10(max(sum / Float(end - start), 1e-12))
            silentSince = db <= -110 ? silentSince ?? Date() : nil
            loudness = max(loudness, min(1, max(0, (db + 60) / 50)))
            let seconds = Double(end - start) / rate
            // A voice far below the usual one of this side is background
            if db > max(-55, peakDb - 28) {
                above += seconds
                below = 0
                peakDb = max(db, peakDb - 0.05)
                phraseDb = max(phraseDb, db)
            } else {
                below += seconds
                if below > 0.06 { above = 0 }
                peakDb -= 0.01
            }
            if !speaking, above >= 0.08 { change(true, ago: above) }
            if speaking, below >= 0.2 { change(false, ago: below) }
            start = end
        }
        if speaking || unheard, !slow, Date().timeIntervalSince(wordsAt) > 3 { setSlow(true) }
    }

    /// A voice without words: the recognition of this Mac has fallen behind, and he must know.
    private func setSlow(_ on: Bool) {
        slow = on
        var load = [0.0]
        getloadavg(&load, 1)
        note("\(side.rawValue) words \(on ? "are late" : "are back"), load \(Int(load[0]))")
        send(["slow": side.rawValue, "on": on])
    }

    private func change(_ on: Bool, ago: Double) {
        speaking = on
        if on {
            unheard = true
            if !slow { wordsAt = Date() }
        }
        if on, phraseStart == nil { phraseStart = max(0, nowMs - Int(ago * 1000)) }
        send(["voice": side.rawValue, "on": on, "at": max(0, nowMs - Int(ago * 1000))])
    }

    /// When the capture ends in the middle of a word.
    func quiet() {
        queue.async { [self] in
            if speaking { change(false, ago: 0) }
            above = 0
            loudness = 0
            silentSince = nil
        }
    }

    func readLoudness() -> Float {
        queue.sync {
            defer { loudness = 0 }
            return loudness
        }
    }

    func state() -> (lastBuffer: Date, silentSince: Date?) {
        queue.sync { (lastBuffer, silentSince) }
    }
}

func note(_ text: String) {
    FileHandle.standardError.write(Data("app: \(text)\n".utf8))
}
