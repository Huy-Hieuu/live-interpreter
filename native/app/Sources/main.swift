import AppKit
import Carbon.HIToolbox
import ScreenCaptureKit
import WebKit

/// Written by `li app`: where the Python part and the page are. They stay outside this bundle,
/// so an update does not change the app, and macOS keeps the permissions it was given.
struct Setup: Decodable {
    var brain: [String]
    var page: String

    static func read(_ other: String?) throws -> Setup {
        let file =
            other.map { URL(fileURLWithPath: $0) }
            ?? URL.applicationSupportDirectory.appending(path: "live-interpreter/app.json")
        return try JSONDecoder().decode(Setup.self, from: Data(contentsOf: file))
    }
}

@MainActor
final class App: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    private var window: NSWindow!
    private var page: WKWebView!
    private var brain: Brain?
    private var setup: Setup!
    private var capture: Capture?
    private var phase = "ready"
    private var started = Date()
    private var waiting: [[String: Any]] = []  // events before the page is there
    private var loaded = false
    private var meters: Timer?
    private var wasSilent = false
    private var notes = ""
    private var restarts = 0
    private var ending = false

    private func argument(_ name: String) -> String? {
        let all = CommandLine.arguments
        guard let i = all.firstIndex(of: name), i + 1 < all.count else { return nil }
        return all[i + 1]
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        do { setup = try Setup.read(argument("--setup")) } catch {
            let alert = NSAlert()
            alert.messageText = "Chưa cài xong"
            alert.informativeText = "Mở Terminal ở thư mục live-interpreter và chạy: uv run li app"
            alert.runModal()
            return NSApp.terminate(nil)
        }
        makeMenu()
        makeWindow()
        startBrain()
        registerHotkeys()
    }

    // Window ----------------------------------------------------------------------------------

    private func makeWindow() {
        let settings = WKWebViewConfiguration()
        settings.userContentController.add(self, name: "app")
        page = WKWebView(frame: .zero, configuration: settings)
        page.navigationDelegate = self
        page.setValue(false, forKey: "drawsBackground")
        let screen = NSScreen.main?.visibleFrame ?? .init(x: 0, y: 0, width: 1440, height: 900)
        let size = NSSize(width: 440, height: min(760, screen.height))
        window = NSWindow(
            contentRect: NSRect(
                x: screen.maxX - size.width - 12, y: screen.maxY - size.height - 28,
                width: size.width, height: size.height),
            styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered,
            defer: false)
        window.title = "Trợ lý cuộc gọi"
        window.contentView = page
        window.contentMinSize = NSSize(width: 340, height: 300)
        window.level = .floating  // stays beside the call window
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        window.isReleasedWhenClosed = false
        window.setFrameAutosaveName("main")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
        let file = URL(fileURLWithPath: setup.page)
        page.loadFileURL(file, allowingReadAccessTo: file.deletingLastPathComponent())
    }

    private func show(_ events: [[String: Any]]) {
        guard loaded else { return waiting += events }
        guard let data = try? JSONSerialization.data(withJSONObject: events) else { return }
        page.evaluateJavaScript("show(\(String(decoding: data, as: UTF8.self)))")
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        loaded = false
        webView.reload()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        // Not `terminateLater`: it can wait inside the main queue, where nothing below would run
        guard !ending, brain != nil else { return ending ? .terminateCancel : .terminateNow }
        ending = true
        window.orderOut(nil)
        // macOS can take long to stop a capture. The microphone goes off with this process, and
        // the Python part writes the transcript when its input closes, whatever happens here.
        DispatchQueue.global().asyncAfter(deadline: .now() + 5) { _exit(0) }
        Task {
            await stopListening()
            brain?.end()
            exit(0)
        }
        return .terminateCancel
    }

    // What he presses -------------------------------------------------------------------------

    func userContentController(
        _ controller: WKUserContentController, didReceive message: WKScriptMessage
    ) {
        guard let body = message.body as? [String: Any], let action = body["do"] as? String else {
            return
        }
        switch action {
        case "loaded":
            loaded = true
            show(waiting)
            waiting = []
            if phase != "ready" { setPhase(phase) }  // the page was loaded again
        case "start":
            notes = body["notes"] as? String ?? ""
            Task { await start() }
        case "pause": Task { await pause() }
        case "resume": Task { await resume() }
        case "stop": Task { await stop() }
        case "ready": setPhase("ready")
        case "close": NSApp.terminate(nil)
        case "note": note("page: \(body["text"] ?? "")")
        case "allow":
            CGRequestScreenCaptureAccess()
            NSWorkspace.shared.open(
                URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture")!)
        case "reconnect":
            capture?.rebuild("asked for")
            brain?.send(body)
        default: brain?.send(body)
        }
    }

    private func setPhase(_ new: String) {
        phase = new
        show([["k": "phase", "phase": new]])
    }

    // The call --------------------------------------------------------------------------------

    private func start() async {
        guard phase == "ready" || phase == "stopped" else { return }
        setPhase("starting")
        show([["k": "alert"]])
        started = Date()
        restarts = 0
        brain?.send(["do": "start", "notes": notes])
        let send: ([String: Any]) -> Void = { [weak self] message in
            DispatchQueue.main.async { self?.brain?.send(message) }
        }
        let capture = Capture(
            them: Voice(.them, origin: started, send: send),
            me: Voice(.me, origin: started, send: send),
            microphoneFile: argument("--mic-file").map { URL(fileURLWithPath: $0) },
            soundFile: argument("--sound-file").map { URL(fileURLWithPath: $0) })
        capture.onProblem = { [weak self] in self?.report($0) }
        self.capture = capture
        do {
            // The words begin with the sound; what comes before the recognition is ready waits
            async let them: Void = capture.them.start()
            async let me: Void = capture.me.start()
            _ = try await (them, me)
            note("speech ready after \(Date().timeIntervalSince(started))")
            try await capture.start()
        } catch {
            note("cannot start: \(error)")
            await stopListening()
            brain?.send(["do": "stop"])
            setPhase("ready")
            report(error is Denied || !CGPreflightScreenCaptureAccess() ? .notAllowed : .broken)
            return
        }
        listening()
    }

    private func listening() {
        setPhase("on")
        note("listening \(Date().timeIntervalSince1970)")
        meters = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.measure() }
        }
    }

    private func measure() {
        guard let capture else { return }
        let round = { (v: Float) in Double(Int(v * 100)) / 100 }
        show([
            [
                "k": "level", "them": round(capture.them.readLoudness()),
                "me": round(capture.me.readLoudness()),
            ]
        ])
        let since = capture.them.state().silentSince
        let silent = since.map { Date().timeIntervalSince($0) > 3 } ?? false
        if silent != wasSilent {
            wasSilent = silent
            brain?.send(["silent": silent])
        }
    }

    private func pause() async {
        guard phase == "on" else { return }
        meters?.invalidate()
        await capture?.stop()
        setPhase("paused")
    }

    private func resume() async {
        guard phase == "paused" else { return }
        do {
            try await capture?.start()
            listening()
        } catch { report(.broken) }
    }

    /// The microphone goes off before anything else.
    private func stopListening() async {
        meters?.invalidate()
        meters = nil
        guard let old = capture else { return }
        capture = nil
        wasSilent = false
        await old.stop()
        await old.them.stop()
        await old.me.stop()
    }

    private func stop() async {
        guard phase == "on" || phase == "paused" else { return }
        await stopListening()
        setPhase("stopped")
        brain?.send(["do": "stop"])
    }

    private func report(_ problem: Capture.Problem?) {
        switch problem {
        case nil: show([["k": "alert"]])
        case .notAllowed:
            show([
                [
                    "k": "alert", "button": "Mở cài đặt", "action": "allow",
                    "text": "macOS chưa cho app nghe tiếng máy. Bật “Trợ lý cuộc gọi” trong Cài đặt rồi mở lại app.",
                ]
            ])
        case .broken:
            show([
                [
                    "k": "alert", "button": "Thử lại", "action": "reconnect",
                    "text": "Mất đường tiếng. Đang nối lại.",
                ]
            ])
        }
    }

    // The Python part -------------------------------------------------------------------------

    private func startBrain() {
        do {
            brain = try Brain(command: setup.brain) { [weak self] message in
                MainActor.assumeIsolated { self?.receive(message) }
            } ended: { [weak self] in
                MainActor.assumeIsolated { self?.brainEnded() }
            }
        } catch {
            show([["k": "alert", "text": "Không mở được phần dịch. Chạy lại: uv run li app"]])
        }
    }

    private func receive(_ message: [String: Any]) {
        if let events = message["show"] as? [[String: Any]] { show(events) }
        if message["reconnect"] != nil { capture?.rebuild("silent while somebody speaks") }
        if message["ready"] != nil, let name = argument("--start"), phase == "ready", restarts == 0 {
            // He agrees to send text only by pressing the button
            guard message["agreed"] as? Bool == true else {
                return show([["k": "choose", "name": name]])
            }
            notes = name
            Task { await start() }
        }
    }

    /// It should never happen. The call goes on with a new one.
    private func brainEnded() {
        guard !ending else { return }
        restarts += 1
        guard restarts <= 3 else {
            return show([["k": "alert", "text": "Phần dịch đã dừng. Đóng app rồi mở lại."]])
        }
        startBrain()
        if phase == "on" || phase == "paused" {
            brain?.send(["do": "start", "notes": notes, "again": restarts])
        }
    }

    // Keys that work while another app is in front ----------------------------------------------

    private func registerHotkeys() {
        var kind = EventTypeSpec(
            eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(
            GetApplicationEventTarget(),
            { _, event, _ in
                var id = EventHotKeyID()
                GetEventParameter(
                    event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                    nil, MemoryLayout<EventHotKeyID>.size, nil, &id)
                MainActor.assumeIsolated { (NSApp.delegate as? App)?.pressed(id.id) }
                return noErr
            }, 1, &kind, nil, nil)
        for (id, key) in [(1, kVK_ANSI_H), (2, kVK_ANSI_E)] {
            var reference: EventHotKeyRef?
            RegisterEventHotKey(
                UInt32(key), UInt32(controlKey | optionKey),
                EventHotKeyID(signature: 0x4C49_4E54, id: UInt32(id)), GetApplicationEventTarget(), 0,
                &reference)
        }
    }

    private func pressed(_ id: UInt32) {
        guard phase == "on" else { return }
        if id == 1 { return brain?.send(["do": "help"]) ?? () }
        NSApp.activate()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(page)
        show([["k": "type"]])
    }

    /// Copy, paste and quit only work with a menu.
    private func makeMenu() {
        let bar = NSMenu()
        let app = NSMenu()
        app.addItem(withTitle: "Đóng Trợ lý cuộc gọi", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = NSMenu(title: "Sửa")
        for (title, action, key) in [
            ("Cắt", #selector(NSText.cut(_:)), "x"), ("Chép", #selector(NSText.copy(_:)), "c"),
            ("Dán", #selector(NSText.paste(_:)), "v"), ("Chọn hết", #selector(NSText.selectAll(_:)), "a"),
        ] { edit.addItem(withTitle: title, action: action, keyEquivalent: key) }
        edit.addItem(withTitle: "Đóng cửa sổ", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        for menu in [app, edit] {
            let item = NSMenuItem()
            item.submenu = menu
            bar.addItem(item)
        }
        NSApp.mainMenu = bar
    }
}

let application = NSApplication.shared
let delegate = MainActor.assumeIsolated { App() }
application.delegate = delegate
application.setActivationPolicy(.regular)
signal(SIGTERM, SIG_IGN)
let terminated = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
terminated.setEventHandler { NSApp.terminate(nil) }
terminated.resume()
application.run()
