// Voice Type: hold F5 (the microphone key) in any app, talk, let go, and the words are typed where the cursor is.
// English, Russian, Spanish and Japanese are told apart by whisper on this Mac (desk/transcribe/engine/whisper-server,
// large-v3-turbo). With F5 nothing leaves the Mac: the audio stays in memory and is dropped once it is text; whisper-server
// listens on 127.0.0.1 only. The log has start and errors, never what was said.
//
// Keys: hold F5 = record while held. A short tap (< 0.35 s) keeps recording until the next F5. Esc cancels.
//       Shift+F5 = the same, but the words (never the audio) go through the Desk to Claude and come back readable:
//       conclusion first, です・ます (desk/voicetype_tidy.py). Esc while it tidies, or any failure = the words as spoken.
//       Ctrl+Option+Space = start/stop (Carbon hot key, works even without Accessibility).
// Speed: once 2 s of speech is in, the first part goes to whisper to find the language while you keep talking
//        (about 1.8 s on an M1). On release the text is made with that language fixed (about 1.9 s), instead of
//        detect + transcribe after release (about 3.5 s).
// Typing: the text goes on the clipboard, Cmd+V is sent, and the old clipboard comes back 0.6 s later. Nothing is
//         typed while macOS Secure Input is on (password fields).
// Permissions (owned by ~/Applications/TatsukiVoiceType.app; rebuilding drops them, so desk/voicetype-setup.sh only
// builds when the app is missing): Microphone, Accessibility (F5 and Cmd+V).
// Built by desk/voicetype-setup.sh. `--selftest` runs the pure checks and quits.
import AVFoundation
import Carbon
import Cocoa

// MARK: - pure parts (checked by --selftest)

let LANGS = ["auto", "en", "ru", "es", "ja"]
let LANG_NAMES = ["auto": "Auto", "en": "English", "ru": "Русский", "es": "Español", "ja": "日本語"]
let WHISPER_NAMES = ["english": "en", "russian": "ru", "spanish": "es", "japanese": "ja"]

/// whisper's language answer ("japanese" or "ja") -> one of our four codes, or nil.
func ourLang(_ s: String) -> String? {
    let k = s.lowercased().trimmingCharacters(in: .whitespaces)
    if let c = WHISPER_NAMES[k] { return c }
    return ["en", "ru", "es", "ja"].contains(k) ? k : nil
}

/// Words whisper makes up from silence or noise.
let MADE_UP = ["thank you for watching", "thanks for watching", "subtitles by", "ご視聴ありがとうございました",
               "チャンネル登録", "продолжение следует", "субтитры", "subtítulos", "gracias por ver"]

/// whisper's raw text -> what to type ("" for nothing).
func cleanText(_ raw: String, lang: String) -> String {
    // every control character and line/paragraph separator (\r, ESC, U+2028...) becomes a space: only plain text is typed
    var t = String(String.UnicodeScalarView(raw.unicodeScalars.map {
        CharacterSet.controlCharacters.contains($0) || CharacterSet.newlines.contains($0) ? " " : $0
    })).trimmingCharacters(in: .whitespacesAndNewlines)
    while t.contains("  ") { t = t.replacingOccurrences(of: "  ", with: " ") }
    // [Music], (applause) and the like are not words
    if let re = try? NSRegularExpression(pattern: "^[\\[(（【].*[\\])）】]$") , re.firstMatch(in: t, range: NSRange(t.startIndex..., in: t)) != nil { return "" }
    let low = t.lowercased()
    if MADE_UP.contains(where: { low.hasPrefix($0) }) && t.count < 60 { return "" }
    if !t.unicodeScalars.contains(where: { CharacterSet.alphanumerics.contains($0) }) { return "" }
    if lang != "ja" && !t.isEmpty { t += " " }  // the next dictation does not stick to this one
    return t
}

/// Apps where a line break can run a command (terminals, and editors with a terminal inside): text goes in as one line.
let TERMINALS = ["com.apple.terminal", "com.googlecode.iterm2", "dev.warp.", "com.mitchellh.ghostty", "net.kovidgoyal.kitty",
                 "org.alacritty", "io.alacritty", "com.github.wez.wezterm", "co.zeit.hyper", "org.tabby", "com.raphaelamorim.rio",
                 "com.microsoft.vscode", "com.vscodium", "com.todesktop.", "com.exafunction.windsurf", "dev.zed.",
                 "com.jetbrains.", "com.google.android.studio", "com.panic.nova", "org.gnu.emacs", "org.vim."]

func oneLine(_ t: String) -> String {
    t.components(separatedBy: .newlines).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }.joined(separator: " ")
}

/// What may go into the app in front right now. Called at the moment of typing, whichever way the text got here.
func fitText(_ t: String, app: String?) -> String {
    let a = (app ?? "").lowercased()
    return TERMINALS.contains(where: { a.hasPrefix($0) }) ? oneLine(t) : t
}

/// The Desk's answer is checked here too: plain text and line breaks only, never far longer than what was said.
func checkedTidy(_ t: String, raw: String, lang: String) -> String? {
    var s = String(String.UnicodeScalarView(t.unicodeScalars.map {
        $0 != "\n" && (CharacterSet.controlCharacters.contains($0) || CharacterSet.newlines.contains($0)) ? " " : $0
    })).trimmingCharacters(in: .whitespacesAndNewlines)
    if s.isEmpty || s.count > raw.count * 2 + 200 { return nil }
    if lang != "ja" && !s.contains("\n") { s += " " }
    return s
}

/// 16 kHz mono 16-bit PCM -> a WAV file in memory.
func wav(_ pcm: [Int16]) -> Data {
    var d = Data()
    func u32(_ v: UInt32) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 4)) }
    func u16(_ v: UInt16) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 2)) }
    let bytes = UInt32(pcm.count * 2)
    d.append("RIFF".data(using: .ascii)!); u32(36 + bytes); d.append("WAVE".data(using: .ascii)!)
    d.append("fmt ".data(using: .ascii)!); u32(16); u16(1); u16(1); u32(16000); u32(32000); u16(2); u16(16)
    d.append("data".data(using: .ascii)!); u32(bytes)
    pcm.withUnsafeBufferPointer { d.append(Data(buffer: $0)) }
    return d
}

/// Press length -> what the key-up means.
enum Release { case stop, latch }
func releaseKind(held: TimeInterval) -> Release { held < 0.35 ? .latch : .stop }

func selftest() -> Never {
    var bad = 0
    func check(_ ok: Bool, _ what: String) { if !ok { bad += 1; print("FAIL:", what) } }
    check(ourLang("japanese") == "ja", "japanese")
    check(ourLang("Russian") == "ru", "Russian")
    check(ourLang("es") == "es", "es code")
    check(ourLang("german") == nil, "german is not ours")
    check(cleanText(" Hello there.\n", lang: "en") == "Hello there. ", "en gets a space")
    check(cleanText("こんにちは。", lang: "ja") == "こんにちは。", "ja no space")
    check(cleanText("[Music]", lang: "en") == "", "music tag")
    check(cleanText("ご視聴ありがとうございました", lang: "ja") == "", "made up ja")
    check(cleanText("Thank you for watching!", lang: "en") == "", "made up en")
    check(cleanText(" ... ", lang: "en") == "", "only dots")
    check(cleanText("Привет,  мир", lang: "ru") == "Привет, мир ", "double space")
    check(cleanText("a\rb\u{1B}[2Jc\u{2028}d", lang: "en") == "a b [2Jc d ", "control characters")
    check(fitText("a\n\n1. b\n", app: "com.apple.Terminal") == "a 1. b", "one line in a terminal")
    check(fitText("a\nb", app: "com.microsoft.VSCode") == "a b", "one line in an editor with a terminal")
    check(fitText("a\n1. b", app: "com.apple.Notes") == "a\n1. b", "line breaks stay elsewhere")
    check(checkedTidy("a\u{1B}[2J\r\nb", raw: "a b", lang: "ja") == "a [2J \nb", "control characters in the answer")
    check(checkedTidy(String(repeating: "x", count: 500), raw: "a", lang: "ja") == nil, "far too long an answer")
    check(checkedTidy("Hi.", raw: "hi", lang: "en") == "Hi. ", "short en gets a space")
    let w = wav([0, 1, -1])
    check(w.count == 44 + 6, "wav size")
    check(String(data: w.prefix(4), encoding: .ascii) == "RIFF", "wav header")
    check(releaseKind(held: 0.1) == .latch && releaseKind(held: 1.0) == .stop, "tap vs hold")
    print(bad == 0 ? "selftest ok" : "selftest: \(bad) failed")
    exit(bad == 0 ? 0 : 1)
}

if CommandLine.arguments.contains("--selftest") { selftest() }

// MARK: - log (start and errors only)

let logURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/tatsuki-voicetype.log")
func log(_ s: String) {
    let line = "\(ISO8601DateFormatter().string(from: Date())) \(s)\n"
    if let h = try? FileHandle(forWritingTo: logURL) { h.seekToEndOfFile(); h.write(line.data(using: .utf8)!); try? h.close() }
    else { try? line.data(using: .utf8)!.write(to: logURL) }
}

// MARK: - whisper-server (kept warm; stopped after 30 minutes unused)

/// A free port on 127.0.0.1, picked by the system.
func freePort() -> Int {
    let s = socket(AF_INET, SOCK_STREAM, 0); defer { close(s) }
    var a = sockaddr_in(); a.sin_family = sa_family_t(AF_INET); a.sin_addr.s_addr = inet_addr("127.0.0.1"); a.sin_port = 0
    var len = socklen_t(MemoryLayout<sockaddr_in>.size)
    _ = withUnsafePointer(to: &a) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(s, $0, len) } }
    _ = withUnsafeMutablePointer(to: &a) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(s, $0, &len) } }
    let p = Int(UInt16(bigEndian: a.sin_port))
    return p > 0 ? p : 8771
}

/// The server has no login, and any web page in a browser can send requests to 127.0.0.1. So each start gets a
/// random port and a secret path (--request-path) that a page cannot guess: it can neither plant settings for the
/// next dictation (the server keeps the last request's values) nor read what was said, nor call /load.
final class Whisper {
    var port = 0
    var secret = ""
    let engine: String
    var proc: Process?
    var lastUse = Date()
    var ready = false
    var reap = true  // the app stops a leftover server of ours; the --transcribe test leaves the app's alone
    init(engine: String) { self.engine = engine }

    var exe: String { engine + "/whisper-server" }
    var model: String { engine + "/models/ggml-large-v3-turbo.bin" }
    var vad: String { engine + "/models/ggml-silero-v5.1.2.bin" }
    var missing: String? {
        FileManager.default.isExecutableFile(atPath: exe) && FileManager.default.fileExists(atPath: model)
            ? nil : "whisper-server is missing. Run bash desk/voicetype-setup.sh"
    }

    func warm() {
        lastUse = Date()
        if let p = proc, p.isRunning { return }
        if missing != nil { return }
        // an old one of ours from a crash holds 1.6 GB: stop it
        let k = Process(); k.launchPath = "/usr/bin/pkill"; k.arguments = ["-f", "\(exe) .*--request-path /vt"]
        if reap { try? k.run(); k.waitUntilExit() }
        port = freePort()
        secret = "/vt" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let p = Process()
        p.executableURL = URL(fileURLWithPath: exe)
        var a = ["-m", model, "--host", "127.0.0.1", "--port", "\(port)", "--request-path", secret, "-l", "auto", "-t", "4", "-nlp"]
        if FileManager.default.fileExists(atPath: vad) { a += ["--vad", "-vm", vad] }
        p.arguments = a
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        p.terminationHandler = { [weak self] _ in DispatchQueue.main.async { self?.ready = false; self?.proc = nil } }
        do { try p.run(); proc = p; ready = false; log("whisper-server started") }
        catch { log("error: whisper-server did not start: \(error)") }
    }

    func idleCheck() {
        if let p = proc, p.isRunning, Date().timeIntervalSince(lastUse) > 1800 {
            p.terminate(); proc = nil; ready = false
        }
    }

    func stop() { proc?.terminate(); proc = nil }

    /// The process ids listening on 127.0.0.1:port.
    func listeners() -> Set<Int32> {
        let q = Process(); let out = Pipe()
        q.executableURL = URL(fileURLWithPath: "/usr/sbin/lsof")
        q.arguments = ["-nP", "-t", "-iTCP@127.0.0.1:\(port)", "-sTCP:LISTEN"]
        q.standardOutput = out; q.standardError = FileHandle.nullDevice
        guard (try? q.run()) != nil else { return [] }
        let d = out.fileHandleForReading.readDataToEndOfFile(); q.waitUntilExit()
        return Set(String(decoding: d, as: UTF8.self).split(separator: "\n").compactMap { Int32($0) })
    }

    /// Waits until the server answers (model loaded), up to `limit` seconds. Call off the main thread.
    func waitReady(limit: TimeInterval = 40) -> Bool {
        let end = Date().addingTimeInterval(limit)
        while Date() < end {
            // only our own child, still running, answering on its secret path
            guard let p = proc, p.isRunning, port > 0 else { ready = false; return false }
            // checked before every request, not only the first: nothing is sent (not even the secret path) unless the
            // only listener on the port is our own child. Another program on the port (first, or later through
            // SO_REUSEPORT) would otherwise get the audio and choose what is typed
            let owners = listeners()
            if owners.isEmpty { ready = false; Thread.sleep(forTimeInterval: 0.3); continue }  // still loading the model
            if owners != [p.processIdentifier] {
                log("error: another program listens on the speech engine's port; starting over on a new one")
                p.terminate(); proc = nil; ready = false
                return false
            }
            if ready { return true }
            var req = URLRequest(url: URL(string: "http://127.0.0.1:\(port)\(secret)/")!); req.timeoutInterval = 1
            let sem = DispatchSemaphore(value: 0); var ok = false
            URLSession.shared.dataTask(with: req) { _, r, _ in ok = (r as? HTTPURLResponse)?.statusCode == 200; sem.signal() }.resume()
            sem.wait()
            if ok { ready = true; return true }
            Thread.sleep(forTimeInterval: 0.3)
        }
        return false
    }

    /// POST /inference. Every field is sent each time: the server keeps the last request's values.
    func infer(_ pcm: [Int16], language: String, detect: Bool) -> [String: Any]? {
        lastUse = Date()
        guard waitReady() else { return nil }
        let b = "vt\(UUID().uuidString)"
        var body = Data()
        func field(_ n: String, _ v: String) {
            body.append("--\(b)\r\nContent-Disposition: form-data; name=\"\(n)\"\r\n\r\n\(v)\r\n".data(using: .utf8)!)
        }
        for (n, v) in [("response_format", "json"), ("language", language), ("detect_language", detect ? "true" : "false"),
                       ("temperature", "0"), ("best_of", "1"), ("no_timestamps", "true"), ("translate", "false"),
                       ("prompt", ""), ("carry_initial_prompt", "false"), ("offset_t", "0"), ("offset_n", "0"),
                       ("duration", "0"), ("audio_ctx", "0"), ("diarize", "false"), ("tinydiarize", "false")] { field(n, v) }
        body.append("--\(b)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\nContent-Type: audio/wav\r\n\r\n".data(using: .utf8)!)
        body.append(wav(pcm)); body.append("\r\n--\(b)--\r\n".data(using: .utf8)!)
        var req = URLRequest(url: URL(string: "http://127.0.0.1:\(port)\(secret)/inference")!)
        req.httpMethod = "POST"; req.timeoutInterval = 120
        req.setValue("multipart/form-data; boundary=\(b)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        let sem = DispatchSemaphore(value: 0); var out: [String: Any]?
        URLSession.shared.dataTask(with: req) { d, _, e in
            if let d = d { out = try? JSONSerialization.jsonObject(with: d) as? [String: Any] }
            if let e = e { log("error: whisper request: \(e.localizedDescription)") }
            sem.signal()
        }.resume()
        sem.wait()
        return out
    }
}

// MARK: - bubble at the bottom of the screen (never takes focus)

final class Bubble {
    let panel: NSPanel
    let label = NSTextField(labelWithString: "")
    let bar = NSView()
    var hideWork: DispatchWorkItem?

    init() {
        panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 420, height: 58), styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: true)
        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.ignoresMouseEvents = true
        panel.hasShadow = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        let bg = NSVisualEffectView(frame: panel.contentView!.bounds)
        bg.material = .hudWindow; bg.state = .active; bg.wantsLayer = true; bg.layer?.cornerRadius = 14
        bg.autoresizingMask = [.width, .height]
        panel.contentView?.addSubview(bg)
        label.frame = NSRect(x: 16, y: 18, width: 388, height: 30)
        label.font = .systemFont(ofSize: 14)
        label.textColor = .white
        label.lineBreakMode = .byTruncatingHead
        bg.addSubview(label)
        bar.frame = NSRect(x: 16, y: 10, width: 0, height: 4)
        bar.wantsLayer = true; bar.layer?.backgroundColor = NSColor(calibratedRed: 0.85, green: 0.68, blue: 0.25, alpha: 1).cgColor
        bar.layer?.cornerRadius = 2
        bg.addSubview(bar)
    }

    func show(_ text: String, level: Float = 0, hideAfter: TimeInterval? = nil) {
        hideWork?.cancel()
        label.stringValue = text
        bar.frame.size.width = CGFloat(max(0, min(1, level))) * 388
        if let s = NSScreen.main {
            let f = s.visibleFrame
            panel.setFrameOrigin(NSPoint(x: f.midX - 210, y: f.minY + 48))
        }
        panel.orderFrontRegardless()
        if let t = hideAfter {
            let w = DispatchWorkItem { [weak self] in self?.panel.orderOut(nil) }
            hideWork = w
            DispatchQueue.main.asyncAfter(deadline: .now() + t, execute: w)
        }
    }

    func hide() { hideWork?.cancel(); panel.orderOut(nil) }
}

// MARK: - tidying (the Desk's server on this Mac asks Claude)

func askDesk(_ text: String, lang: String, done: @escaping (String?, String) -> Void) -> URLSessionDataTask? {
    guard let url = URL(string: ProcessInfo.processInfo.environment["VOICETYPE_DESK"] ?? "http://127.0.0.1:4747/api/voicetype/tidy"),
          let body = try? JSONSerialization.data(withJSONObject: ["text": text, "lang": lang]) else { done(nil, "bad request"); return nil }
    var q = URLRequest(url: url, timeoutInterval: 45)
    q.httpMethod = "POST"
    q.setValue("application/json", forHTTPHeaderField: "Content-Type")
    q.httpBody = body
    let task = URLSession.shared.dataTask(with: q) { data, resp, err in
        let d = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
        let ok = (resp as? HTTPURLResponse)?.statusCode == 200
        let why = err != nil ? "the Desk did not answer" : (d["error"] as? String ?? "no answer")
        DispatchQueue.main.async { done(ok ? d["text"] as? String : nil, why) }
    }
    task.resume()
    return task
}

// MARK: - the app

final class App: NSObject, NSApplicationDelegate {
    let engine: String
    let whisper: Whisper
    let bubble = Bubble()
    var item: NSStatusItem!
    var tap: CFMachPort?
    var hotKey: EventHotKeyRef?
    let audio = AVAudioEngine()
    var converter: AVAudioConverter?
    let outFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!
    let lock = NSLock()
    var pcm: [Int16] = []           // touched under `lock`
    var level: Float = 0
    var recording = false
    var latched = false
    var downAt = Date()
    var ignoreUp = false
    var pressed = false             // F5 is down; its key-up is ours even if Shift was let go first
    var tidy = false                // this recording was started (or ended) with Shift
    var tidyJob: URLSessionDataTask?
    var tidyRaw: (() -> Void)?      // types the words as spoken; set while Claude is working
    var started = Date()
    var detected: String?           // language found while speaking
    var detecting = false
    var lastText = ""
    var meter: Timer?
    var askedAccess = false

    var lang: String {
        get { UserDefaults.standard.string(forKey: "lang") ?? "auto" }
        set { UserDefaults.standard.set(newValue, forKey: "lang"); buildMenu() }
    }
    var lastLang: String {
        get { UserDefaults.standard.string(forKey: "lastLang") ?? "en" }
        set { UserDefaults.standard.set(newValue, forKey: "lastLang") }
    }
    var sounds: Bool {
        get { UserDefaults.standard.object(forKey: "sounds") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "sounds"); buildMenu() }
    }

    init(engine: String) { self.engine = engine; whisper = Whisper(engine: engine) }

    func applicationDidFinishLaunching(_ n: Notification) {
        log("Voice Type started")
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        setIcon()
        buildMenu()
        installHotKey()
        installTap()
        AVCaptureDevice.requestAccess(for: .audio) { ok in if !ok { log("error: microphone not allowed") } }
        whisper.warm()
        Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.whisper.idleCheck() }
        if let why = whisper.missing { log("error: \(why)") }
    }

    func applicationWillTerminate(_ n: Notification) { whisper.stop() }

    func setIcon() {
        item.button?.title = recording ? "● Voice" : "🎙"
    }

    func buildMenu() {
        let m = NSMenu()
        let head = NSMenuItem(title: "Hold F5 and talk · tap F5 to keep going · Esc cancels", action: nil, keyEquivalent: "")
        head.isEnabled = false; m.addItem(head)
        let th = NSMenuItem(title: "Shift+F5: Claude tidies it (conclusion first, です・ます)", action: nil, keyEquivalent: "")
        th.isEnabled = false; m.addItem(th)
        if tap == nil {
            let a = NSMenuItem(title: "Allow Accessibility for F5…", action: #selector(askAccess), keyEquivalent: "")
            a.target = self; m.addItem(a)
        }
        m.addItem(.separator())
        let lh = NSMenuItem(title: "Language", action: nil, keyEquivalent: ""); lh.isEnabled = false; m.addItem(lh)
        for code in LANGS {
            let i = NSMenuItem(title: LANG_NAMES[code]! + (code == "auto" ? " (English, Русский, Español, 日本語)" : ""),
                               action: #selector(pickLang(_:)), keyEquivalent: "")
            i.representedObject = code; i.target = self; i.state = (code == lang) ? .on : .off
            m.addItem(i)
        }
        m.addItem(.separator())
        let s = NSMenuItem(title: "Sounds", action: #selector(toggleSounds), keyEquivalent: ""); s.target = self
        s.state = sounds ? .on : .off; m.addItem(s)
        let again = NSMenuItem(title: "Type the last text again", action: #selector(typeAgain), keyEquivalent: "")
        again.target = self; again.isEnabled = !lastText.isEmpty; m.addItem(again)
        let lg = NSMenuItem(title: "Open log", action: #selector(openLog), keyEquivalent: ""); lg.target = self; m.addItem(lg)
        m.addItem(.separator())
        m.addItem(NSMenuItem(title: "Quit Voice Type", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))
        item.menu = m
    }

    @objc func pickLang(_ s: NSMenuItem) { lang = s.representedObject as? String ?? "auto" }
    @objc func toggleSounds() { sounds.toggle() }
    @objc func openLog() { NSWorkspace.shared.open(logURL) }
    @objc func typeAgain() { if !lastText.isEmpty { type(lastText) } }
    @objc func askAccess() {
        _ = AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
    }

    // MARK: keys

    func installHotKey() {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, ctx in
            let me = Unmanaged<App>.fromOpaque(ctx!).takeUnretainedValue()
            DispatchQueue.main.async { if me.recording { me.finish() } else { me.tidy = false; me.begin() } }
            return noErr
        }, 1, &spec, Unmanaged.passUnretained(self).toOpaque(), nil)
        let id = EventHotKeyID(signature: OSType(0x5654_5950), id: 1)  // "VTYP"
        RegisterEventHotKey(UInt32(kVK_Space), UInt32(controlKey | optionKey), id, GetApplicationEventTarget(), 0, &hotKey)
    }

    /// F5 (96) and the MacBook microphone key (176) come through an event tap, which needs Accessibility.
    func installTap() {
        let mask = (1 << CGEventType.keyDown.rawValue) | (1 << CGEventType.keyUp.rawValue)
        let cb: CGEventTapCallBack = { _, type, event, ctx in
            let me = Unmanaged<App>.fromOpaque(ctx!).takeUnretainedValue()
            if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
                if let t = me.tap { CGEvent.tapEnable(tap: t, enable: true) }
                return Unmanaged.passUnretained(event)
            }
            let code = event.getIntegerValueField(.keyboardEventKeycode)
            let repeatKey = event.getIntegerValueField(.keyboardEventAutorepeat) != 0
            let mods = event.flags.intersection([.maskCommand, .maskControl, .maskAlternate, .maskShift])
            if code == 96 || code == 176 {
                let shift = mods == .maskShift
                if type == .keyDown && (mods.isEmpty || shift || me.pressed) {
                    if !repeatKey { me.pressed = true; DispatchQueue.main.async { me.keyDown(shift: shift) } }
                    return nil  // F5 is ours: the Mac's own dictation does not also start
                }
                if type == .keyUp && me.pressed {
                    me.pressed = false
                    DispatchQueue.main.async { me.keyUp() }
                    return nil
                }
            }
            if code == 53 && type == .keyDown && !me.recording && me.tidyRaw != nil {
                DispatchQueue.main.async { me.tidyJob?.cancel(); me.tidyRaw?() }
                return nil
            }
            if code == 53 && type == .keyDown && me.recording {
                DispatchQueue.main.async { me.cancel() }
                return nil
            }
            return Unmanaged.passUnretained(event)
        }
        guard let t = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap,
                                        eventsOfInterest: CGEventMask(mask), callback: cb,
                                        userInfo: Unmanaged.passUnretained(self).toOpaque()) else {
            if !AXIsProcessTrusted() && !askedAccess {
                askedAccess = true  // macOS's own prompt once; the menu has the way back to it
                askAccess()
                log("error: Accessibility not allowed yet, F5 waits; Ctrl+Option+Space works")
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in self?.installTap() }
            return
        }
        tap = t
        let src = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, t, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), src, .commonModes)
        CGEvent.tapEnable(tap: t, enable: true)
        buildMenu()
    }

    func keyDown(shift: Bool) {
        if recording { if shift { tidy = true }; ignoreUp = true; finish(); return }  // the tap that ends a latched recording
        ignoreUp = false
        downAt = Date()
        tidy = shift
        begin()
    }

    func keyUp() {
        if ignoreUp { ignoreUp = false; return }
        guard recording, !latched else { return }
        if releaseKind(held: Date().timeIntervalSince(downAt)) == .latch {
            latched = true
            bubble.show("Listening… press F5 again to finish", level: level)
        } else {
            finish()
        }
    }

    // MARK: recording

    func begin() {
        guard !recording else { return }
        if tidyRaw != nil { bubble.show("Still tidying the last one. Esc types it as you said it.", hideAfter: 3); return }
        if let why = whisper.missing { bubble.show(why, hideAfter: 4); return }
        whisper.warm()
        lock.lock(); pcm = []; lock.unlock()
        detected = lang == "auto" ? nil : lang
        detecting = false
        latched = false
        let input = audio.inputNode
        let inFormat = input.outputFormat(forBus: 0)
        guard inFormat.sampleRate > 0, let conv = AVAudioConverter(from: inFormat, to: outFormat) else {
            bubble.show("No microphone", hideAfter: 3); log("error: no microphone input"); return
        }
        converter = conv
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 2048, format: inFormat) { [weak self] buf, _ in self?.take(buf) }
        do { try audio.start() } catch {
            bubble.show("The microphone could not start", hideAfter: 3); log("error: mic start: \(error)"); return
        }
        recording = true
        started = Date()
        if sounds { NSSound(named: "Tink")?.play() }
        setIcon()
        bubble.show(whisper.ready ? "Listening…" : "Listening… (loading the speech engine)")
        meter = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in self?.tick() }
    }

    func take(_ buf: AVAudioPCMBuffer) {
        guard let conv = converter else { return }
        let ratio = outFormat.sampleRate / buf.format.sampleRate
        guard let out = AVAudioPCMBuffer(pcmFormat: outFormat, frameCapacity: AVAudioFrameCount(Double(buf.frameLength) * ratio) + 32) else { return }
        var fed = false
        var err: NSError?
        conv.convert(to: out, error: &err) { _, status in
            if fed { status.pointee = .noDataNow; return nil }
            fed = true; status.pointee = .haveData; return buf
        }
        let n = Int(out.frameLength)
        guard n > 0, let p = out.int16ChannelData?[0] else { return }
        var sum: Float = 0
        for i in 0..<n { let v = Float(p[i]) / 32768; sum += v * v }
        lock.lock()
        pcm.append(contentsOf: UnsafeBufferPointer(start: p, count: n))
        level = min(1, sqrt(sum / Float(n)) * 6)
        lock.unlock()
    }

    func tick() {
        guard recording else { return }
        let secs = Date().timeIntervalSince(started)
        if secs > 300 { finish(); return }  // 5 minutes at most
        lock.lock(); let lv = level; let count = pcm.count; lock.unlock()
        let where_ = detected.map { " · " + (LANG_NAMES[$0] ?? $0) } ?? ""
        bubble.show((tidy ? "✦ " : "") + (latched ? "Listening… press F5 to finish" : "Listening…") + where_ + String(format: "  %.0fs", secs), level: lv)
        // find the language while he keeps talking
        if detected == nil && !detecting && count >= 32000 {
            detecting = true
            lock.lock(); let head = Array(pcm.prefix(16000 * 6)); lock.unlock()
            DispatchQueue.global().async { [weak self] in
                guard let self = self else { return }
                let r = self.whisper.infer(head, language: "auto", detect: true)
                let code = ourLang(r?["language"] as? String ?? "")
                DispatchQueue.main.async { if self.detected == nil, let c = code { self.detected = c } }
            }
        }
    }

    func stopMic() {
        meter?.invalidate(); meter = nil
        audio.inputNode.removeTap(onBus: 0)
        audio.stop()
        recording = false
        latched = false
        setIcon()
    }

    func cancel() {
        guard recording else { return }
        stopMic()
        lock.lock(); pcm = []; lock.unlock()
        bubble.show("Cancelled", hideAfter: 0.8)
    }

    func finish() {
        guard recording else { return }
        stopMic()
        if sounds { NSSound(named: "Pop")?.play() }
        lock.lock(); let audioData = pcm; pcm = []; lock.unlock()
        if audioData.count < 6400 { bubble.show("Too short", hideAfter: 0.8); return }  // under 0.4 s
        bubble.show(whisper.ready ? "Writing…" : "Writing… (the speech engine is loading)")
        let fixed = lang == "auto" ? nil : lang
        let wantTidy = tidy
        let front = NSWorkspace.shared.frontmostApplication
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            // the language found while speaking; a short clip may still be waiting for it
            var code = fixed ?? DispatchQueue.main.sync { self.detected }
            if code == nil && DispatchQueue.main.sync(execute: { self.detecting }) {
                let end = Date().addingTimeInterval(4)
                while code == nil && Date() < end { Thread.sleep(forTimeInterval: 0.05); code = DispatchQueue.main.sync { self.detected } }
            }
            var language = code ?? "auto"
            var r = self.whisper.infer(audioData, language: language, detect: false)
            if language == "auto" {
                // whisper picked the language on its own: keep it only when it is one of the four
                let picked = ourLang(r?["language"] as? String ?? "")
                if r != nil && picked == nil && r?["language"] != nil {
                    language = self.lastLang
                    r = self.whisper.infer(audioData, language: language, detect: false)
                } else if let p = picked { language = p }
            }
            DispatchQueue.main.async {
                guard let r = r else {
                    self.bubble.show("The speech engine did not answer. Try again.", hideAfter: 3)
                    log("error: no answer from whisper-server")
                    return
                }
                if language != "auto" { self.lastLang = language }
                let text = cleanText(r["text"] as? String ?? "", lang: language == "auto" ? self.lastLang : language)
                if text.isEmpty { self.bubble.show("Nothing heard", hideAfter: 1); return }
                self.lastText = text
                self.buildMenu()
                let used = language == "auto" ? self.lastLang : language
                if wantTidy { self.tidyUp(text, lang: used, front: front) } else { self.type(text) }
            }
        }
    }

    // MARK: tidying

    func tidyUp(_ raw: String, lang: String, front: NSRunningApplication?) {
        var over = false  // exactly one of: Claude's text, or the words as spoken
        let end: (String, String?) -> Void = { [weak self] text, note in
            guard let self = self, !over else { return }
            over = true
            self.tidyRaw = nil; self.tidyJob = nil
            self.lastText = text
            self.buildMenu()
            let now = NSWorkspace.shared.frontmostApplication
            if let f = front, now?.processIdentifier != f.processIdentifier {
                // another app came to the front while waiting: never type into the wrong place
                let pb = NSPasteboard.general
                pb.prepareForNewContents(with: .currentHostOnly)  // not sent to the iPhone; clipboard managers skip it
                pb.setString(oneLine(text), forType: .string)  // where it will be pasted is unknown; the menu's "Type the last text again" keeps the lines
                pb.setString("", forType: NSPasteboard.PasteboardType("org.nspasteboard.TransientType"))
                self.bubble.show("Ready. You moved to another app: press ⌘V where you want it", hideAfter: 5)
                return
            }
            self.type(text)
            if let n = note { self.bubble.show(n, hideAfter: 3) }
        }
        bubble.show("✦ Tidying… Esc types it as you said it")
        tidyRaw = { end(raw, "Typed as you said it") }
        tidyJob = askDesk(raw, lang: lang) { text, why in
            if let t = text.flatMap({ checkedTidy($0, raw: raw, lang: lang) }) { end(t, nil) } else {
                if !over { log("error: tidy: \(why)") }
                end(raw, "Could not tidy it, so it is typed as you said it")
            }
        }
    }

    // MARK: typing

    func type(_ whole: String) {
        let text = fitText(whole, app: NSWorkspace.shared.frontmostApplication?.bundleIdentifier)
        if IsSecureEventInputEnabled() {
            bubble.show("A password field is open: nothing typed", hideAfter: 2.5)
            return
        }
        guard AXIsProcessTrusted() else {
            bubble.show("Allow Accessibility for Voice Type to type (menu 🎙)", hideAfter: 4)
            return
        }
        let pb = NSPasteboard.general
        // keep what was on the clipboard, every type of every item
        let saved: [[NSPasteboard.PasteboardType: Data]] = (pb.pasteboardItems ?? []).map { it in
            var d: [NSPasteboard.PasteboardType: Data] = [:]
            for t in it.types { if let v = it.data(forType: t) { d[t] = v } }
            return d
        }
        pb.prepareForNewContents(with: .currentHostOnly)  // not sent to the iPhone by Universal Clipboard
        pb.setString(text, forType: .string)
        pb.setString("", forType: NSPasteboard.PasteboardType("org.nspasteboard.TransientType"))  // clipboard managers skip it
        let mine = pb.changeCount
        let src = CGEventSource(stateID: .combinedSessionState)
        let down = CGEvent(keyboardEventSource: src, virtualKey: CGKeyCode(kVK_ANSI_V), keyDown: true)
        let up = CGEvent(keyboardEventSource: src, virtualKey: CGKeyCode(kVK_ANSI_V), keyDown: false)
        down?.flags = .maskCommand; up?.flags = .maskCommand
        down?.post(tap: .cghidEventTap); up?.post(tap: .cghidEventTap)
        bubble.show(text, hideAfter: 1.2)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) {
            guard pb.changeCount == mine else { return }  // something else copied meanwhile: leave it
            // a password a password manager copied (Concealed/Transient) is not put back: its own timer cleared it
            let secretTypes = [NSPasteboard.PasteboardType("org.nspasteboard.ConcealedType"),
                               NSPasteboard.PasteboardType("org.nspasteboard.TransientType")]
            let saved = saved.contains { d in secretTypes.contains { d[$0] != nil } } ? [] : saved
            pb.prepareForNewContents(with: .currentHostOnly)
            let items: [NSPasteboardItem] = saved.map { d in
                let it = NSPasteboardItem(); for (t, v) in d { it.setData(v, forType: t) }; return it
            }
            if !items.isEmpty { pb.writeObjects(items) }
        }
    }
}

// MARK: - main

var engine = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("TatsukiDesk/desk/transcribe/engine").path
if let i = CommandLine.arguments.firstIndex(of: "--engine"), i + 1 < CommandLine.arguments.count { engine = CommandLine.arguments[i + 1] }
if let i = CommandLine.arguments.firstIndex(of: "--transcribe"), i + 1 < CommandLine.arguments.count {
    // --transcribe <16 kHz mono 16-bit wav>: detect the language on the first part, then write with it fixed
    let d = (try? Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[i + 1]))) ?? Data()
    let pcm: [Int16] = d.count > 44 ? d.dropFirst(44).withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) } : []
    let w = Whisper(engine: engine); w.reap = false; w.warm()
    guard w.waitReady() else { print("whisper-server did not start"); exit(1) }
    let t0 = Date()
    let lang = ourLang(w.infer(Array(pcm.prefix(16000 * 6)), language: "auto", detect: true)?["language"] as? String ?? "") ?? "en"
    let t1 = Date()
    let r = w.infer(pcm, language: lang, detect: false)
    print(String(format: "lang=%@ detect=%.2fs write=%.2fs", lang, t1.timeIntervalSince(t0), Date().timeIntervalSince(t1)))
    print(cleanText(r?["text"] as? String ?? "", lang: lang))
    w.stop()
    exit(0)
}
if let i = CommandLine.arguments.firstIndex(of: "--tidy"), i + 1 < CommandLine.arguments.count {
    // --tidy "<spoken words>" [lang]: the same trip to the Desk and back as Shift+F5, printed
    let lang = i + 2 < CommandLine.arguments.count ? CommandLine.arguments[i + 2] : "ja"
    let t0 = Date()
    _ = askDesk(CommandLine.arguments[i + 1], lang: lang) { text, why in
        print(text ?? "failed: \(why)")
        print(String(format: "%.1fs", Date().timeIntervalSince(t0)))
        exit(text == nil ? 1 : 0)
    }
    RunLoop.main.run()
}
let app = NSApplication.shared
let delegate = App(engine: engine)
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
