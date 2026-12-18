// TatsukiCleanMic: a menu bar app that cleans your voice for calls.
//
// Mic (OpenComm2 or the Mac's default input)
//   -> Apple's voice processing (noise suppression, echo cancel; the Mac's
//      "Voice Isolation" mic mode works on this app)
//   -> a gentle gate that lowers the room between your words
//   -> a virtual loopback device (BlackHole 2ch, or Immersed as a fallback)
// In NativeCamp, Zoom or Meet, pick that loopback device as the microphone.
//
// Nothing is recorded or sent anywhere. Audio only passes through memory.
//
// Flags:  --tone     send a 440 Hz tone instead of the mic (to test the path)
//         --status   print devices and exit
import AppKit
import AVFoundation
import CoreAudio

// MARK: - Core Audio devices

struct Dev { let id: AudioDeviceID; let name: String; let ins: Int; let outs: Int }

func prop<T>(_ id: AudioObjectID, _ sel: AudioObjectPropertySelector,
             _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal, _ empty: T) -> T {
    var addr = AudioObjectPropertyAddress(mSelector: sel, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    var v = empty
    var size = UInt32(MemoryLayout<T>.size)
    AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &v)
    return v
}

func channels(_ id: AudioDeviceID, _ scope: AudioObjectPropertyScope) -> Int {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreamConfiguration, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &size) == noErr, size > 0 else { return 0 }
    let raw = UnsafeMutableRawPointer.allocate(byteCount: Int(size), alignment: 16)
    defer { raw.deallocate() }
    guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, raw) == noErr else { return 0 }
    let list = UnsafeMutableAudioBufferListPointer(raw.assumingMemoryBound(to: AudioBufferList.self))
    return list.reduce(0) { $0 + Int($1.mNumberChannels) }
}

func devices() -> [Dev] {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size)
    var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids)
    return ids.map { id in
        var addr = AudioObjectPropertyAddress(mSelector: kAudioObjectPropertyName, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var cf: Unmanaged<CFString>?
        var sz = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        AudioObjectGetPropertyData(id, &addr, 0, nil, &sz, &cf)
        let name = (cf?.takeRetainedValue() as String?) ?? ""
        return Dev(id: id, name: name, ins: channels(id, kAudioDevicePropertyScopeInput), outs: channels(id, kAudioDevicePropertyScopeOutput))
    }
}

func defaultInput() -> AudioDeviceID {
    prop(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultInputDevice, kAudioObjectPropertyScopeGlobal, AudioDeviceID(0))
}

/// The device the cleaned voice goes to. BlackHole first, then Immersed.
let LOOPBACKS = ["BlackHole", "Immersed"]
func loopback(_ all: [Dev]) -> Dev? {
    for want in LOOPBACKS {
        if let d = all.first(where: { $0.name.localizedCaseInsensitiveContains(want) && $0.outs > 0 && $0.ins > 0 }) { return d }
    }
    return nil
}

/// The real mic: the default input unless it is a loopback or the iPhone.
func micDevice(_ all: [Dev]) -> Dev? {
    let bad = LOOPBACKS + ["iPhone"]
    let ok = all.filter { d in d.ins > 0 && !bad.contains(where: { d.name.localizedCaseInsensitiveContains($0) }) }
    if let d = ok.first(where: { $0.id == defaultInput() }) { return d }
    if let d = ok.first(where: { $0.name.localizedCaseInsensitiveContains("OpenComm") }) { return d }
    return ok.first(where: { $0.name.localizedCaseInsensitiveContains("MacBook") }) ?? ok.first
}

func setDevice(_ unit: AudioUnit?, _ id: AudioDeviceID) -> Bool {
    guard let unit = unit else { return false }
    var dev = id
    return AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0, &dev, UInt32(MemoryLayout<AudioDeviceID>.size)) == noErr
}

/// One line per start or problem, so a broken setup can be seen later. No audio.
func log(_ s: String) {
    let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/tatsuki-cleanmic.log")
    let line = ISO8601DateFormatter().string(from: Date()) + " " + s + "\n"
    if let h = try? FileHandle(forWritingTo: url) { h.seekToEndOfFile(); h.write(line.data(using: .utf8)!); try? h.close() }
    else { try? line.write(to: url, atomically: true, encoding: .utf8) }
}

// MARK: - A small ring buffer between the two engines

final class Ring {
    private var buf: [Float]
    private var r = 0, w = 0, n = 0
    private var lock = os_unfair_lock()
    let cap: Int
    init(_ cap: Int) { self.cap = cap; buf = [Float](repeating: 0, count: cap) }
    func push(_ p: UnsafePointer<Float>, _ count: Int, maxKeep: Int) {
        os_unfair_lock_lock(&lock); defer { os_unfair_lock_unlock(&lock) }
        for i in 0..<count { buf[w] = p[i]; w = (w + 1) % cap; if n < cap { n += 1 } else { r = (r + 1) % cap } }
        // Keep the delay short: drop the oldest audio if we fall behind.
        while n > maxKeep { r = (r + 1) % cap; n -= 1 }
    }
    func pull(_ out: UnsafeMutablePointer<Float>, _ count: Int) {
        os_unfair_lock_lock(&lock); defer { os_unfair_lock_unlock(&lock) }
        for i in 0..<count {
            if n > 0 { out[i] = buf[r]; r = (r + 1) % cap; n -= 1 } else { out[i] = 0 }
        }
    }
    func clear() { os_unfair_lock_lock(&lock); r = 0; w = 0; n = 0; os_unfair_lock_unlock(&lock) }
}

// MARK: - The gate: lowers what is left between words

final class Gate {
    var on = true
    private var floorDb: Float = -60   // the room's level, learned slowly
    private var gain: Float = 1
    private var hold = 0
    var level: Float = -90             // for the meter
    func run(_ p: UnsafeMutablePointer<Float>, _ count: Int, _ rate: Double) {
        var sum: Float = 0
        for i in 0..<count { sum += p[i] * p[i] }
        let db = 10 * log10(max(sum / Float(max(count, 1)), 1e-12))
        level = db
        // Learn the floor: follow quiet parts quickly, loud parts very slowly.
        floorDb += (db < floorDb ? 0.2 : 0.003) * (db - floorDb)
        floorDb = min(max(floorDb, -75), -30)
        guard on else { return }
        let open = db > floorDb + 9 || db > -32
        if open { hold = Int(rate * 0.25) } else { hold = max(0, hold - count) }
        let target: Float = (open || hold > 0) ? 1 : 0.12   // about -18 dB, not silence
        let step: Float = target > gain ? 0.5 : 0.02
        for i in 0..<count { gain += (target - gain) * step / 32; p[i] *= gain }
    }
}

// MARK: - The pipeline

final class CleanMic {
    let tone: Bool
    var inEngine: AVAudioEngine?
    var outEngine: AVAudioEngine?
    let ring = Ring(48000 * 2)
    let gate = Gate()
    var rate: Double = 48000
    var micName = "", outName = ""
    var running = false
    var problem = ""
    var phase: Double = 0
    var onChange: (() -> Void)?

    init(tone: Bool) { self.tone = tone }

    func start() {
        stop()
        problem = ""
        let all = devices()
        guard let out = loopback(all) else {
            problem = "No virtual mic. Install BlackHole 2ch (see bash desk/cleanmic-setup.sh --help)."
            onChange?(); return
        }
        outName = out.name
        guard let mic = micDevice(all) else { problem = "No microphone found."; onChange?(); return }
        micName = tone ? "Test tone" : mic.name

        // 1) Input: the mic with Apple's voice processing.
        let ie = AVAudioEngine()
        if !tone {
            _ = setDevice(ie.inputNode.audioUnit, mic.id)
            do { try ie.inputNode.setVoiceProcessingEnabled(true) } catch { problem = "Voice processing failed: \(error.localizedDescription)" }
            ie.inputNode.isVoiceProcessingAGCEnabled = true
            ie.mainMixerNode.outputVolume = 0        // never play your mic back to you
            let fmt = ie.inputNode.outputFormat(forBus: 0)
            rate = fmt.sampleRate
            let keep = Int(rate * 0.12)
            ie.inputNode.installTap(onBus: 0, bufferSize: 512, format: fmt) { [weak self] buf, _ in
                guard let self = self, let ch = buf.floatChannelData else { return }
                let n = Int(buf.frameLength)
                self.gate.run(ch[0], n, self.rate)
                self.ring.push(ch[0], n, maxKeep: keep)
            }
            ie.connect(ie.inputNode, to: ie.mainMixerNode, format: fmt)
            do { try ie.start() } catch { problem = "Mic did not start: \(error.localizedDescription)"; onChange?(); return }
            inEngine = ie
        } else {
            rate = 48000
        }

        // 2) Output: whatever is in the ring goes to the virtual device.
        let oe = AVAudioEngine()
        guard setDevice(oe.outputNode.audioUnit, out.id) else { problem = "Could not open \(out.name)."; onChange?(); return }
        let mono = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1)!
        let src = AVAudioSourceNode(format: mono) { [weak self] _, _, frames, abl -> OSStatus in
            guard let self = self else { return noErr }
            let list = UnsafeMutableAudioBufferListPointer(abl)
            guard let p = list[0].mData?.assumingMemoryBound(to: Float.self) else { return noErr }
            let n = Int(frames)
            if self.tone {
                for i in 0..<n { p[i] = Float(sin(self.phase) * 0.2); self.phase += 2 * .pi * 440 / self.rate }
            } else {
                self.ring.pull(p, n)
            }
            for b in 1..<list.count { if let q = list[b].mData { memcpy(q, p, n * 4) } }
            return noErr
        }
        oe.attach(src)
        oe.connect(src, to: oe.mainMixerNode, format: mono)
        do { try oe.start() } catch { problem = "\(out.name) did not start: \(error.localizedDescription)"; onChange?(); return }
        outEngine = oe
        running = true
        log("on: \(micName) -> \(outName) at \(Int(rate)) Hz\(problem.isEmpty ? "" : " (\(problem))")")
        onChange?()
    }

    func stop() {
        inEngine?.inputNode.removeTap(onBus: 0)
        inEngine?.stop(); outEngine?.stop()
        inEngine = nil; outEngine = nil
        ring.clear()
        running = false
        onChange?()
    }
}

// MARK: - Menu bar

final class App: NSObject, NSApplicationDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu()
    let mic: CleanMic
    var meterTimer: Timer?
    var restartWork: DispatchWorkItem?

    init(tone: Bool) { mic = CleanMic(tone: tone) }

    func applicationDidFinishLaunching(_ n: Notification) {
        mic.onChange = { [weak self] in DispatchQueue.main.async { self?.redraw() } }
        item.menu = menu
        AVCaptureDevice.requestAccess(for: .audio) { ok in
            DispatchQueue.main.async {
                if ok || self.mic.tone { self.mic.start() } else { self.mic.problem = "Allow the microphone in System Settings > Privacy > Microphone."; self.redraw() }
            }
        }
        // Restart when a device comes or goes (Bluetooth reconnects, etc.).
        var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &addr, DispatchQueue.main) { [weak self] _, _ in self?.restartSoon() }
        var addr2 = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultInputDevice, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &addr2, DispatchQueue.main) { [weak self] _, _ in self?.restartSoon() }
        NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: nil, queue: .main) { [weak self] _ in self?.restartSoon() }
        meterTimer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.redraw() }
        redraw()
    }

    func restartSoon() {
        guard mic.running || !mic.problem.isEmpty else { return }
        restartWork?.cancel()
        let w = DispatchWorkItem { [weak self] in self?.mic.start() }
        restartWork = w
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5, execute: w)
    }

    func redraw() {
        item.button?.title = mic.running ? "🎙✨" : (mic.problem.isEmpty ? "🎙" : "🎙!")
        menu.removeAllItems()
        func line(_ s: String) { let i = NSMenuItem(title: s, action: nil, keyEquivalent: ""); i.isEnabled = false; menu.addItem(i) }
        if mic.running {
            line("Cleaning: \(mic.micName)")
            line("Pick “\(mic.outName)” as the mic in NativeCamp / Zoom / Meet")
            let bars = max(0, min(10, Int((mic.gate.level + 60) / 5)))
            line("Level " + String(repeating: "▮", count: bars) + String(repeating: "▯", count: 10 - bars))
            line("Mic mode: \(AVCaptureDevice.activeMicrophoneMode.label)")
        } else {
            line(mic.problem.isEmpty ? "Off" : mic.problem)
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: mic.running ? "Turn off" : "Turn on", action: #selector(toggle), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Choose Voice Isolation…", action: #selector(modes), keyEquivalent: "").target = self
        let g = menu.addItem(withTitle: "Lower the room between words", action: #selector(gateToggle), keyEquivalent: "")
        g.target = self; g.state = mic.gate.on ? .on : .off
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit", action: #selector(quit), keyEquivalent: "q").target = self
    }

    @objc func toggle() { mic.running ? mic.stop() : mic.start() }
    @objc func modes() { AVCaptureDevice.showSystemUserInterface(.microphoneModes) }
    @objc func gateToggle() { mic.gate.on.toggle(); redraw() }
    @objc func quit() { mic.stop(); NSApp.terminate(nil) }
}

extension AVCaptureDevice.MicrophoneMode {
    var label: String {
        switch self {
        case .voiceIsolation: return "Voice Isolation"
        case .wideSpectrum: return "Wide Spectrum"
        default: return "Standard"
        }
    }
}

let args = CommandLine.arguments
if args.contains("--status") {
    let all = devices()
    for d in all { print("\(d.name)\tin:\(d.ins)\tout:\(d.outs)\(d.id == defaultInput() ? "\tdefault input" : "")") }
    print("mic:", micDevice(all)?.name ?? "-")
    print("virtual mic:", loopback(all)?.name ?? "-")
    exit(0)
}
let app = NSApplication.shared
let delegate = App(tone: args.contains("--tone"))
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
