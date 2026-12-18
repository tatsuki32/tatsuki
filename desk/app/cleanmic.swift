// TatsukiCleanMic: a menu bar app that cleans your voice for calls.
//
// Mic (OpenComm2 or the Mac's default input), read through AVCaptureSession
//   at 48 kHz mono (it converts Bluetooth 16 kHz and anything else)
//   -> a denoiser that removes steady noise (engines, fans, traffic hum)
//   -> a gentle gate that lowers the room between your words
//   -> a virtual loopback device (BlackHole 2ch, or Immersed as a fallback)
// In NativeCamp, Zoom or Meet, pick that loopback device as the microphone.
// Apple's voice processing (AVAudioEngine) did not open with a Bluetooth
// headset whose input and output run at different rates, so it is not used.
//
// Nothing is recorded or sent anywhere. Audio only passes through memory.
//
// Flags:  --tone     send a 440 Hz tone instead of the mic (to test the path)
//         --status   print devices and exit
//         --selftest measure the denoiser on a made-up signal
import AppKit
import AVFoundation
import CoreAudio
import Accelerate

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

// MARK: - The denoiser: removes steady noise (engines, fans, traffic hum)
//
// Spectral subtraction with a learned noise floor per frequency band.
// Frames of 32 ms with half overlap; about 32 ms of delay.
final class Denoiser {
    let n: Int, hop: Int
    private let fwd: vDSP_DFT_Setup, inv: vDSP_DFT_Setup
    private var win: [Float]
    private var inFifo: [Float] = [], outFifo: [Float] = []
    private var overlap: [Float]
    private var noise: [Float], gains: [Float], smooth: [Float]
    private var frames = 0
    var strong = false
    var on = true

    init(rate: Double) {
        let size = rate >= 32000 ? 1024 : 512
        n = size
        hop = size / 2
        fwd = vDSP_DFT_zrop_CreateSetup(nil, vDSP_Length(n), .FORWARD)!
        inv = vDSP_DFT_zrop_CreateSetup(nil, vDSP_Length(n), .INVERSE)!
        // sqrt of a periodic Hann on both sides: overlap-add at 50% gives 1.
        win = (0..<size).map { Float(sqrt(0.5 - 0.5 * cos(2 * Double.pi * Double($0) / Double(size)))) }
        overlap = [Float](repeating: 0, count: size)
        noise = [Float](repeating: 0, count: size / 2 + 1)
        gains = [Float](repeating: 1, count: size / 2 + 1)
        smooth = [Float](repeating: 0, count: size / 2 + 1)
        outFifo = [Float](repeating: 0, count: size / 2)   // the fixed delay
    }
    deinit { vDSP_DFT_DestroySetup(fwd); vDSP_DFT_DestroySetup(inv) }

    /// Takes `count` samples, writes `count` samples (delayed by one frame).
    func run(_ p: UnsafeMutablePointer<Float>, _ count: Int) {
        guard on else { return }
        inFifo.append(contentsOf: UnsafeBufferPointer(start: p, count: count))
        while inFifo.count >= n {
            frame(Array(inFifo[0..<n]))
            inFifo.removeFirst(hop)
        }
        let k = min(count, outFifo.count)
        for i in 0..<k { p[i] = outFifo[i] }
        for i in k..<count { p[i] = 0 }
        outFifo.removeFirst(k)
    }

    private func frame(_ x: [Float]) {
        let h = n / 2
        var re = [Float](repeating: 0, count: h), im = [Float](repeating: 0, count: h)
        for i in 0..<h { re[i] = x[2 * i] * win[2 * i]; im[i] = x[2 * i + 1] * win[2 * i + 1] }
        var oRe = [Float](repeating: 0, count: h), oIm = [Float](repeating: 0, count: h)
        vDSP_DFT_Execute(fwd, re, im, &oRe, &oIm)
        // Bin k: k=0 is oRe[0] (DC), k=h is oIm[0] (Nyquist), else oRe[k] + i*oIm[k].
        var power = [Float](repeating: 0, count: h + 1)
        power[0] = oRe[0] * oRe[0]; power[h] = oIm[0] * oIm[0]
        for k in 1..<h { power[k] = oRe[k] * oRe[k] + oIm[k] * oIm[k] }
        frames += 1
        let over: Float = strong ? 3.0 : 2.0, floorG: Float = strong ? 0.06 : 0.12
        for k in 0...h {
            // Smooth over time first: raw noise power jumps around a lot.
            smooth[k] = frames == 1 ? power[k] : smooth[k] * 0.75 + power[k] * 0.25
            if frames <= 10 { noise[k] = smooth[k] }
            else if smooth[k] < noise[k] { noise[k] += 0.08 * (smooth[k] - noise[k]) }
            else { noise[k] += 0.006 * (smooth[k] - noise[k]) }      // rises over ~3 s: speech does not teach it
            let p = max(smooth[k] * 0.5 + power[k] * 0.5, 1e-12)
            var g = 1 - over * noise[k] / p
            g = max(floorG, min(1, g))
            // Open fast, close slowly: fewer "watery" artifacts.
            gains[k] = g > gains[k] ? g : gains[k] * 0.6 + g * 0.4
        }
        oRe[0] *= gains[0]; oIm[0] *= gains[h]
        for k in 1..<h { oRe[k] *= gains[k]; oIm[k] *= gains[k] }
        var bRe = [Float](repeating: 0, count: h), bIm = [Float](repeating: 0, count: h)
        vDSP_DFT_Execute(inv, oRe, oIm, &bRe, &bIm)
        let scale = 1 / Float(2 * n)
        for i in 0..<h {
            overlap[2 * i] += bRe[i] * scale * win[2 * i]
            overlap[2 * i + 1] += bIm[i] * scale * win[2 * i + 1]
        }
        outFifo.append(contentsOf: overlap[0..<hop])
        overlap.removeFirst(hop)
        overlap.append(contentsOf: [Float](repeating: 0, count: hop))
    }
}

// MARK: - The pipeline

final class CleanMic {
    let tone: Bool
    var outEngine: AVAudioEngine?
    let ring = Ring(48000 * 2)
    let gate = Gate()
    var rate: Double = 48000
    var micName = "", outName = ""
    var running = false
    var problem = ""
    var phase: Double = 0
    var onChange: (() -> Void)?
    var den: Denoiser?
    var strong = UserDefaults.standard.bool(forKey: "strong") { didSet { den?.strong = strong; UserDefaults.standard.set(strong, forKey: "strong") } }
    var denoiseOn = true { didSet { den?.on = denoiseOn } }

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

        // 1) Input: the mic, cleaned in process().
        rate = 48000
        if !tone {
            var err = ""
            guard openMic(mic, &err) else { problem = "Mic did not start: \(err)"; onChange?(); return }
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

    var session: AVCaptureSession?
    let capQueue = DispatchQueue(label: "cleanmic.capture")
    lazy var catcher = Catcher(self)

    /// Opens the mic through AVCaptureSession, which converts any headset
    /// format (Bluetooth 16 kHz, built-in 96 kHz) to 48 kHz mono float.
    func openMic(_ mic: Dev, _ err: inout String) -> Bool {
        let all = AVCaptureDevice.DiscoverySession(deviceTypes: [.microphone, .externalUnknown], mediaType: .audio, position: .unspecified).devices
        guard let dev = all.first(where: { $0.localizedName == mic.name }) ?? AVCaptureDevice.default(for: .audio) else { err = "mic not found"; return false }
        let s = AVCaptureSession()
        do {
            let input = try AVCaptureDeviceInput(device: dev)
            guard s.canAddInput(input) else { err = "cannot use \(dev.localizedName)"; return false }
            s.addInput(input)
        } catch { err = error.localizedDescription; return false }
        let out = AVCaptureAudioDataOutput()
        out.audioSettings = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 1,
                             AVLinearPCMBitDepthKey: 32, AVLinearPCMIsFloatKey: true, AVLinearPCMIsNonInterleaved: true]
        out.setSampleBufferDelegate(catcher, queue: capQueue)
        guard s.canAddOutput(out) else { err = "cannot read the mic"; return false }
        s.addOutput(out)
        s.startRunning()
        guard s.isRunning else { err = "mic did not start"; return false }
        session = s
        micName = dev.localizedName
        return true
    }

    func process(_ p: UnsafeMutablePointer<Float>, _ n: Int) {
        if den == nil { let d = Denoiser(rate: rate); d.strong = strong; d.on = denoiseOn; den = d }
        den?.run(p, n)
        gate.run(p, n, rate)
        ring.push(p, n, maxKeep: Int(rate * 0.12))
    }

    func stop() {
        session?.stopRunning(); session = nil
        outEngine?.stop(); outEngine = nil
        ring.clear()
        den = nil
        running = false
        onChange?()
    }
}

final class Catcher: NSObject, AVCaptureAudioDataOutputSampleBufferDelegate {
    weak var mic: CleanMic?
    init(_ m: CleanMic) { mic = m }
    func captureOutput(_ o: AVCaptureOutput, didOutput sb: CMSampleBuffer, from c: AVCaptureConnection) {
        var abl = AudioBufferList()
        var block: CMBlockBuffer?
        guard CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(sb, bufferListSizeNeededOut: nil, bufferListOut: &abl,
            bufferListSize: MemoryLayout<AudioBufferList>.size, blockBufferAllocator: nil, blockBufferMemoryAllocator: nil,
            flags: 0, blockBufferOut: &block) == noErr, let data = abl.mBuffers.mData else { return }
        let n = Int(abl.mBuffers.mDataByteSize) / 4
        mic?.process(data.assumingMemoryBound(to: Float.self), n)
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
        log("launch, mic access: \(AVCaptureDevice.authorizationStatus(for: .audio).rawValue)")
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

    var lastProblem = ""
    func redraw() {
        if mic.problem != lastProblem { lastProblem = mic.problem; if !mic.problem.isEmpty { log("problem: " + mic.problem) } }
        item.button?.title = mic.running ? "🎙✨" : (mic.problem.isEmpty ? "🎙" : "🎙!")
        menu.removeAllItems()
        func line(_ s: String) { let i = NSMenuItem(title: s, action: nil, keyEquivalent: ""); i.isEnabled = false; menu.addItem(i) }
        if mic.running {
            line("Cleaning: \(mic.micName)")
            line("Pick “\(mic.outName)” as the mic in NativeCamp / Zoom / Meet")
            let bars = max(0, min(10, Int((mic.gate.level + 60) / 5)))
            line("Level " + String(repeating: "▮", count: bars) + String(repeating: "▯", count: 10 - bars))
        } else {
            line(mic.problem.isEmpty ? "Off" : mic.problem)
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: mic.running ? "Turn off" : "Turn on", action: #selector(toggle), keyEquivalent: "").target = self
        let d = menu.addItem(withTitle: "Remove steady noise (engines, fans)", action: #selector(denToggle), keyEquivalent: "")
        d.target = self; d.state = mic.denoiseOn ? .on : .off
        let st = menu.addItem(withTitle: "Strong", action: #selector(strongToggle), keyEquivalent: "")
        st.target = self; st.state = mic.strong ? .on : .off; st.indentationLevel = 1
        let g = menu.addItem(withTitle: "Lower the room between words", action: #selector(gateToggle), keyEquivalent: "")
        g.target = self; g.state = mic.gate.on ? .on : .off
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit", action: #selector(quit), keyEquivalent: "q").target = self
    }

    @objc func toggle() { mic.running ? mic.stop() : mic.start() }
    @objc func denToggle() { mic.denoiseOn.toggle(); redraw() }
    @objc func strongToggle() { mic.strong.toggle(); redraw() }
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
if args.contains("--selftest") {
    // A 300 Hz "voice" that comes and goes, over steady noise. Prints the
    // level of the voice parts and the noise-only parts, before and after.
    let rate = 16000.0, len = Int(rate * 6)
    var x = [Float](repeating: 0, count: len), voiceOn = [Bool](repeating: false, count: len)
    var seed: UInt32 = 1
    for i in 0..<len {
        seed = seed &* 1664525 &+ 1013904223
        let noise = (Float(seed >> 8) / Float(1 << 24) - 0.5) * 0.1
        let t = Double(i) / rate
        voiceOn[i] = Int(t * 2) % 2 == 1 && t > 1.5
        x[i] = noise + (voiceOn[i] ? Float(sin(2 * .pi * 300 * t)) * 0.3 : 0)
    }
    let orig = x
    let d = Denoiser(rate: rate)
    x.withUnsafeMutableBufferPointer { p in
        var i = 0
        while i < len { let c = min(512, len - i); d.run(p.baseAddress! + i, c); i += c }
    }
    func db(_ a: [Float], _ pick: (Int) -> Bool, shift: Int) -> Float {
        var s: Float = 0, c = 0
        for i in Int(rate * 3)..<(len - shift) where pick(i) { s += a[i + shift] * a[i + shift]; c += 1 }
        return 10 * log10(s / Float(max(c, 1)) + 1e-12)
    }
    let delay = d.hop
    print(String(format: "noise only: %.1f dB -> %.1f dB", db(orig, { !voiceOn[$0] }, shift: 0), db(x, { !voiceOn[$0] }, shift: delay)))
    print(String(format: "with voice: %.1f dB -> %.1f dB", db(orig, { voiceOn[$0] }, shift: 0), db(x, { voiceOn[$0] }, shift: delay)))
    exit(0)
}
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
