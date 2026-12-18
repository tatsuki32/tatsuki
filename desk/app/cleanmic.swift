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

/// Real mics a person can pick (no loopbacks, no iPhone).
func micChoices(_ all: [Dev]) -> [Dev] {
    let bad = LOOPBACKS + ["iPhone"]
    return all.filter { d in d.ins > 0 && !bad.contains(where: { d.name.localizedCaseInsensitiveContains($0) }) }
}

/// The real mic: the one picked in the meter window, else the default input
/// unless it is a loopback or the iPhone.
func micDevice(_ all: [Dev]) -> Dev? {
    let ok = micChoices(all)
    if let want = UserDefaults.standard.string(forKey: "mic"), let d = ok.first(where: { $0.name == want }) { return d }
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
    var voice = false                  // someone is talking (used by the meter too)
    func run(_ p: UnsafeMutablePointer<Float>, _ count: Int, _ rate: Double) {
        var sum: Float = 0
        for i in 0..<count { sum += p[i] * p[i] }
        let db = 10 * log10(max(sum / Float(max(count, 1)), 1e-12))
        level = db
        // Learn the floor: follow quiet parts quickly, loud parts very slowly.
        floorDb += (db < floorDb ? 0.2 : 0.003) * (db - floorDb)
        floorDb = min(max(floorDb, -75), -30)
        let open = db > floorDb + 9 || db > -32
        if open { hold = Int(rate * 0.25) } else { hold = max(0, hold - count) }
        voice = open || hold > 0
        guard on else { return }
        let target: Float = voice ? 1 : 0.12   // about -18 dB, not silence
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

// MARK: - The meter: what the mic hears vs what the call hears
//
// Every 0.1 s: the level before cleaning (raw mic) and after (sent to the
// call). The gate says if you were talking, so the room (between words) and
// your voice get their own averages. Numbers only; audio is kept only while
// "Record 5 s" runs, in memory, and is gone when the app quits.
struct Tick { let before: Float, after: Float, voice: Bool }

func dB(_ power: Float) -> Float { power > 0 ? max(-89, 10 * log10(power)) : -89 }  // -90 means "not heard yet"

final class Meter {
    private var lock = os_unfair_lock()
    private var accIn: Float = 0, accOut: Float = 0, accN = 0, accVoice = 0
    private(set) var before: Float = -90, after: Float = -90
    // Averages in dB (the typical level), so the loud tail of a word does
    // not pull the room up. -90 = not heard yet.
    private var roomIn: Float = -90, roomOut: Float = -90, voiceIn: Float = -90, voiceOut: Float = -90
    private(set) var ticks: [Tick] = []
    // A/B recording
    private var recRaw: [Float] = [], recClean: [Float] = [], recLimit = 0
    private(set) var recRate: Double = 48000
    var onRecorded: (([Float], [Float], Double) -> Void)?

    func add(_ raw: UnsafePointer<Float>, _ clean: UnsafePointer<Float>, _ n: Int, voice: Bool, rate: Double) {
        var a: Float = 0, b: Float = 0
        vDSP_svesq(raw, 1, &a, vDSP_Length(n))
        vDSP_svesq(clean, 1, &b, vDSP_Length(n))
        var done: ([Float], [Float])?
        os_unfair_lock_lock(&lock)
        accIn += a; accOut += b; accN += n; if voice { accVoice += n }
        if recLimit > 0 {
            recRaw.append(contentsOf: UnsafeBufferPointer(start: raw, count: n))
            recClean.append(contentsOf: UnsafeBufferPointer(start: clean, count: n))
            recRate = rate
            if recRaw.count >= recLimit { done = (recRaw, recClean); recLimit = 0; recRaw = []; recClean = [] }
        }
        if accN >= Int(rate / 10) {
            let pi = accIn / Float(accN), po = accOut / Float(accN)
            let v = accVoice * 2 > accN
            before = dB(pi); after = dB(po)
            func ema(_ old: Float, _ new: Float, _ k: Float) -> Float { old <= -90 ? new : old + k * (new - old) }
            if v { voiceIn = ema(voiceIn, before, 0.15); voiceOut = ema(voiceOut, after, 0.15) }
            else { roomIn = ema(roomIn, before, 0.1); roomOut = ema(roomOut, after, 0.1) }
            ticks.append(Tick(before: before, after: after, voice: v))
            if ticks.count > 300 { ticks.removeFirst(ticks.count - 300) }
            accIn = 0; accOut = 0; accN = 0; accVoice = 0
        }
        os_unfair_lock_unlock(&lock)
        if let d = done { let r = rate; DispatchQueue.main.async { self.onRecorded?(d.0, d.1, r) } }
    }

    /// (room before, room after, voice before, voice after) in dB; -90 = not heard yet.
    func averages() -> (Float, Float, Float, Float) {
        os_unfair_lock_lock(&lock); defer { os_unfair_lock_unlock(&lock) }
        return (roomIn, roomOut, voiceIn, voiceOut)
    }
    func history() -> [Tick] { os_unfair_lock_lock(&lock); defer { os_unfair_lock_unlock(&lock) }; return ticks }
    func record(seconds: Double, rate: Double) {
        os_unfair_lock_lock(&lock); recRaw = []; recClean = []; recLimit = Int(rate * seconds); os_unfair_lock_unlock(&lock)
    }
    var recording: Bool { os_unfair_lock_lock(&lock); defer { os_unfair_lock_unlock(&lock) }; return recLimit > 0 }
    func reset() {
        os_unfair_lock_lock(&lock)
        accIn = 0; accOut = 0; accN = 0; accVoice = 0; before = -90; after = -90
        roomIn = -90; roomOut = -90; voiceIn = -90; voiceOut = -90; ticks = []; recLimit = 0
        os_unfair_lock_unlock(&lock)
    }
}

/// 16-bit mono WAV in memory, both clips with the same gain so the
/// comparison is fair (the louder raw clip peaks at about -3 dB).
func wavPair(_ a: [Float], _ b: [Float], rate: Double) -> (Data, Data) {
    let peak = max(a.map(abs).max() ?? 0, b.map(abs).max() ?? 0, 1e-4)
    let gain = 0.7 / peak
    func wav(_ s: [Float]) -> Data {
        var d = Data()
        func u32(_ v: UInt32) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 4)) }
        func u16(_ v: UInt16) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 2)) }
        let bytes = UInt32(s.count * 2)
        d.append("RIFF".data(using: .ascii)!); u32(36 + bytes); d.append("WAVEfmt ".data(using: .ascii)!)
        u32(16); u16(1); u16(1); u32(UInt32(rate)); u32(UInt32(rate) * 2); u16(2); u16(16)
        d.append("data".data(using: .ascii)!); u32(bytes)
        var pcm = s.map { Int16(max(-1, min(1, $0 * gain)) * 32767).littleEndian }
        d.append(Data(bytes: &pcm, count: pcm.count * 2))
        return d
    }
    return (wav(a), wav(b))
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
    /// Send the raw mic instead of the cleaned one (to compare on a call).
    var sendRaw = false
    let meter = Meter()
    private var raw = [Float]()
    /// Which mic and virtual mic we started with. A device event only
    /// restarts us when this changes (our own start fires events too, and
    /// restarting on those made a loop every 2 s with Bluetooth headsets).
    var startedKey = ""
    func deviceKey(_ all: [Dev]) -> String { "\(micDevice(all)?.id ?? 0)>\(loopback(all)?.id ?? 0)" }
    /// True when audio is still flowing and the devices are the same.
    var healthy: Bool {
        guard running, outEngine?.isRunning == true else { return false }
        if !tone && session?.isRunning != true { return false }
        return deviceKey(devices()) == startedKey
    }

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
        startedKey = deviceKey(all)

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
        if raw.count < n { raw = [Float](repeating: 0, count: n) }
        raw.withUnsafeMutableBufferPointer { r in
            memcpy(r.baseAddress!, p, n * 4)
            den?.run(p, n)
            gate.run(p, n, rate)
            meter.add(r.baseAddress!, p, n, voice: gate.voice, rate: rate)
            ring.push(sendRaw ? r.baseAddress! : p, n, maxKeep: Int(rate * 0.12))
        }
    }

    func stop() {
        session?.stopRunning(); session = nil
        outEngine?.stop(); outEngine = nil
        ring.clear()
        meter.reset()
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

// MARK: - The live meter window
//
// Desk's look: charcoal, light text, gold only for the main button and the
// "after" line. Text sizes 12/14/16/20/28, spacing 4/8/16/24.
enum C {
    static let bg = NSColor(srgbRed: 0x1c/255, green: 0x1d/255, blue: 0x21/255, alpha: 1)
    static let surface = NSColor(srgbRed: 0x26/255, green: 0x28/255, blue: 0x2d/255, alpha: 1)
    static let surface2 = NSColor(srgbRed: 0x30/255, green: 0x32/255, blue: 0x3a/255, alpha: 1)
    static let ink = NSColor(srgbRed: 0xf2/255, green: 0xf2/255, blue: 0xf4/255, alpha: 1)
    static let muted = NSColor(srgbRed: 0xa0/255, green: 0xa1/255, blue: 0xaa/255, alpha: 1)
    static let gold = NSColor(srgbRed: 0xd9/255, green: 0xb3/255, blue: 0x5b/255, alpha: 1)
    static let before = NSColor(srgbRed: 0x8a/255, green: 0x8c/255, blue: 0x96/255, alpha: 1)
}
let LOW: Float = -80, HIGH: Float = 0
func frac(_ db: Float) -> CGFloat { CGFloat(max(0, min(1, (db - LOW) / (HIGH - LOW)))) }

/// One level bar with a tick for the room level.
final class BarView: NSView {
    var level: Float = -90, room: Float = -90, color = C.before
    override var intrinsicContentSize: NSSize { NSSize(width: NSView.noIntrinsicMetric, height: 16) }
    override func draw(_ r: NSRect) {
        let b = bounds
        C.surface2.setFill(); NSBezierPath(roundedRect: b, xRadius: 4, yRadius: 4).fill()
        color.setFill()
        NSBezierPath(roundedRect: NSRect(x: 0, y: 0, width: b.width * frac(level), height: b.height), xRadius: 4, yRadius: 4).fill()
        if room > -90 {
            C.ink.setFill(); NSRect(x: b.width * frac(room) - 1, y: 0, width: 2, height: b.height).fill()
        }
    }
}

/// The last 30 seconds: before (gray) and after (gold); talking is shaded.
final class GraphView: NSView {
    var ticks: [Tick] = []
    override var intrinsicContentSize: NSSize { NSSize(width: NSView.noIntrinsicMetric, height: 140) }
    override func draw(_ r: NSRect) {
        let b = bounds
        C.surface.setFill(); NSBezierPath(roundedRect: b, xRadius: 8, yRadius: 8).fill()
        let attrs: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 12), .foregroundColor: C.muted]
        for db in stride(from: -80, through: 0, by: 20) {
            let y = b.height * frac(Float(db))
            C.surface2.setFill(); NSRect(x: 0, y: y, width: b.width, height: 1).fill()
            if db > -80 { ("\(db) dB" as NSString).draw(at: NSPoint(x: 4, y: y - 15), withAttributes: attrs) }
        }
        guard ticks.count > 1 else {
            ("Waiting for sound…" as NSString).draw(at: NSPoint(x: 16, y: b.height / 2), withAttributes: attrs); return
        }
        let step = b.width / 299
        let x0 = b.width - CGFloat(ticks.count - 1) * step
        NSColor(white: 1, alpha: 0.06).setFill()
        for (i, t) in ticks.enumerated() where t.voice { NSRect(x: x0 + CGFloat(i) * step - step / 2, y: 0, width: step + 0.5, height: b.height).fill() }
        func line(_ v: (Tick) -> Float, _ c: NSColor) {
            let p = NSBezierPath(); p.lineWidth = 2
            for (i, t) in ticks.enumerated() {
                let pt = NSPoint(x: x0 + CGFloat(i) * step, y: b.height * frac(v(t)))
                i == 0 ? p.move(to: pt) : p.line(to: pt)
            }
            c.setStroke(); p.stroke()
        }
        line({ $0.before }, C.before)
        line({ $0.after }, C.gold)
    }
}

func label(_ s: String, _ size: CGFloat = 14, bold: Bool = false, color: NSColor = C.ink) -> NSTextField {
    let l = NSTextField(labelWithString: s)
    l.font = bold ? .boldSystemFont(ofSize: size) : .systemFont(ofSize: size)
    l.textColor = color
    l.lineBreakMode = .byWordWrapping
    l.maximumNumberOfLines = 0
    return l
}

final class MeterWindow: NSObject, NSWindowDelegate {
    let mic: CleanMic
    let win: NSWindow
    var timer: Timer?
    let micPop = NSPopUpButton()
    let barBefore = BarView(), barAfter = BarView()
    let numBefore = label("–", 14), numAfter = label("–", 14)
    let graph = GraphView()
    var cells: [[NSTextField]] = []
    let removed = label("–", 28, bold: true)
    let removedNote = label("Talk for a few seconds, then stay quiet for a few seconds.", 12, color: C.muted)
    let sendSeg = NSSegmentedControl(labels: ["Cleaned", "Raw mic"], trackingMode: .selectOne, target: nil, action: nil)
    let denBox = NSButton(checkboxWithTitle: "Remove steady noise", target: nil, action: nil)
    let strongBox = NSButton(checkboxWithTitle: "Strong", target: nil, action: nil)
    let gateBox = NSButton(checkboxWithTitle: "Lower the room between words", target: nil, action: nil)
    let recBtn = NSButton(title: "Record 5 s", target: nil, action: nil)
    let playA = NSButton(title: "Play before", target: nil, action: nil)
    let playB = NSButton(title: "Play after", target: nil, action: nil)
    let recNote = label("Say a sentence with the noise around you. Kept in memory only.", 12, color: C.muted)
    var clips: (Data, Data)?
    var player: AVAudioPlayer?
    let results = label("", 12, color: C.muted)
    var onChange: (() -> Void)?

    init(_ m: CleanMic) {
        mic = m
        win = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 560, height: 760), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        super.init()
        win.title = "Clean Mic · Live meter"
        win.appearance = NSAppearance(named: .darkAqua)
        win.backgroundColor = C.bg
        win.isReleasedWhenClosed = false
        win.delegate = self
        win.minSize = NSSize(width: 420, height: 600)
        build()
        mic.meter.onRecorded = { [weak self] a, b, rate in
            guard let self = self else { return }
            self.clips = wavPair(a, b, rate: rate)
            self.recBtn.isEnabled = true; self.playA.isEnabled = true; self.playB.isEnabled = true
            self.recNote.stringValue = "Recorded. Play before, then after. Same volume for both."
        }
    }

    func show() {
        refreshControls()
        win.center()
        NSApp.activate(ignoringOtherApps: true)
        win.makeKeyAndOrderFront(nil)
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in self?.tick() }
    }
    func windowWillClose(_ n: Notification) { timer?.invalidate(); timer = nil; player?.stop() }

    private func section(_ title: String) -> NSTextField { label(title, 16, bold: true) }

    private func build() {
        let stack = NSStackView()
        stack.orientation = .vertical; stack.alignment = .leading; stack.spacing = 16
        stack.edgeInsets = NSEdgeInsets(top: 24, left: 24, bottom: 24, right: 24)
        stack.translatesAutoresizingMaskIntoConstraints = false

        // Mic
        micPop.target = self; micPop.action = #selector(pickMic)
        let micRow = NSStackView(views: [label("Mic", 14, color: C.muted), micPop])
        micRow.spacing = 8
        stack.addArrangedSubview(micRow)

        // Bars
        for (name, bar, num, color) in [("Before · what the mic hears", barBefore, numBefore, C.before), ("After · what the call hears", barAfter, numAfter, C.gold)] {
            bar.color = color
            let head = NSStackView(views: [label(name, 14), NSView(), num]); head.spacing = 8
            let col = NSStackView(views: [head, bar]); col.orientation = .vertical; col.alignment = .leading; col.spacing = 4
            stack.addArrangedSubview(col)
            head.widthAnchor.constraint(equalTo: col.widthAnchor).isActive = true
            bar.widthAnchor.constraint(equalTo: col.widthAnchor).isActive = true
            col.widthAnchor.constraint(equalTo: stack.widthAnchor, constant: -48).isActive = true
        }
        let tickNote: NSTextField = label("The white tick is the room between your words.", 12, color: C.muted)
        stack.addArrangedSubview(tickNote)

        // Graph
        stack.addArrangedSubview(graph)
        graph.widthAnchor.constraint(equalTo: stack.widthAnchor, constant: -48).isActive = true
        stack.addArrangedSubview(label("Last 30 seconds. Gray = before, gold = after. Lighter band = you were talking.", 12, color: C.muted))

        // Numbers
        stack.addArrangedSubview(section("How much it removes"))
        let big = NSStackView(views: [removed, label("of room noise removed", 14, color: C.muted)])
        big.spacing = 8; big.alignment = .lastBaseline
        stack.addArrangedSubview(big)
        stack.addArrangedSubview(removedNote)
        let rows = ["", "Room noise (between words)", "Your voice", "Voice over room"]
        var gridRows: [[NSView]] = []
        for (i, name) in rows.enumerated() {
            let r = i == 0 ? [label("", 12), label("Before", 12, color: C.muted), label("After", 12, color: C.muted), label("Change", 12, color: C.muted)]
                           : [label(name, 14), label("–", 14), label("–", 14), label("–", 14)]
            cells.append(r); gridRows.append(r)
        }
        let grid = NSGridView(views: gridRows)
        grid.rowSpacing = 8; grid.columnSpacing = 16
        for c in 1..<4 { grid.column(at: c).xPlacement = .trailing; grid.column(at: c).width = 72 }
        stack.addArrangedSubview(grid)
        stack.addArrangedSubview(label("Levels are digital (dBFS), not a sound meter in dB SPL. Compare mics by the numbers in the same place.", 12, color: C.muted))

        // Controls
        stack.addArrangedSubview(section("Settings"))
        sendSeg.target = self; sendSeg.action = #selector(sendPick)
        let sendRow = NSStackView(views: [label("The call hears", 14, color: C.muted), sendSeg]); sendRow.spacing = 8
        stack.addArrangedSubview(sendRow)
        for (b, sel) in [(denBox, #selector(denToggle)), (strongBox, #selector(strongToggle)), (gateBox, #selector(gateToggle))] {
            b.target = self; b.action = sel
        }
        let boxes = NSStackView(views: [denBox, strongBox, gateBox]); boxes.spacing = 16
        stack.addArrangedSubview(boxes)

        // A/B
        stack.addArrangedSubview(section("Hear the difference"))
        recBtn.target = self; recBtn.action = #selector(record)
        recBtn.bezelColor = C.gold; recBtn.keyEquivalent = "\r"
        playA.target = self; playA.action = #selector(playBefore); playA.isEnabled = false
        playB.target = self; playB.action = #selector(playAfter); playB.isEnabled = false
        let ab = NSStackView(views: [recBtn, playA, playB]); ab.spacing = 8
        stack.addArrangedSubview(ab)
        stack.addArrangedSubview(recNote)

        // Results per mic
        stack.addArrangedSubview(section("Compare mics"))
        let save = NSButton(title: "Save result for this mic", target: self, action: #selector(saveResult))
        let clear = NSButton(title: "Clear", target: self, action: #selector(clearResults))
        let rrow = NSStackView(views: [save, clear]); rrow.spacing = 8
        stack.addArrangedSubview(rrow)
        stack.addArrangedSubview(results)
        for case let t as NSTextField in stack.arrangedSubviews where t.maximumNumberOfLines == 0 {
            t.widthAnchor.constraint(equalTo: stack.widthAnchor, constant: -48).isActive = true
        }

        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true; scroll.drawsBackground = false
        let doc = FlippedView()
        doc.translatesAutoresizingMaskIntoConstraints = false
        doc.addSubview(stack)
        scroll.documentView = doc
        win.contentView = scroll
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: doc.topAnchor), stack.leadingAnchor.constraint(equalTo: doc.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: doc.trailingAnchor), stack.bottomAnchor.constraint(equalTo: doc.bottomAnchor),
            doc.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
        ])
        showResults()
    }

    func refreshControls() {
        micPop.removeAllItems()
        micPop.addItem(withTitle: "Automatic (System Settings input)")
        let want = UserDefaults.standard.string(forKey: "mic")
        for d in micChoices(devices()) { micPop.addItem(withTitle: d.name) }
        if let w = want, micPop.item(withTitle: w) != nil { micPop.selectItem(withTitle: w) } else { micPop.selectItem(at: 0) }
        sendSeg.selectedSegment = mic.sendRaw ? 1 : 0
        denBox.state = mic.denoiseOn ? .on : .off
        strongBox.state = mic.strong ? .on : .off
        strongBox.isEnabled = mic.denoiseOn
        gateBox.state = mic.gate.on ? .on : .off
    }

    private func f(_ v: Float) -> String { v <= -90 ? "–" : String(format: "%.0f dB", v) }
    private func change(_ v: Float) -> String { String(format: "%+.0f dB", v) }

    func tick() {
        let m = mic.meter
        barBefore.level = m.before; barAfter.level = m.after
        let (ri, ro, vi, vo) = m.averages()
        barBefore.room = ri; barAfter.room = ro
        numBefore.stringValue = mic.running ? f(m.before) : "off"; numAfter.stringValue = mic.running ? f(m.after) : "off"
        barBefore.needsDisplay = true; barAfter.needsDisplay = true
        graph.ticks = m.history(); graph.needsDisplay = true
        func set(_ row: Int, _ a: Float, _ b: Float, _ c: String) { cells[row][1].stringValue = f(a); cells[row][2].stringValue = f(b); cells[row][3].stringValue = c }
        set(1, ri, ro, ri > -90 && ro > -90 ? change(ro - ri) : "–")
        set(2, vi, vo, vi > -90 && vo > -90 ? change(vo - vi) : "–")
        if ri > -90 && vi > -90 && ro > -90 && vo > -90 {
            let a = vi - ri, b = vo - ro
            cells[3][1].stringValue = String(format: "%.0f dB", a); cells[3][2].stringValue = String(format: "%.0f dB", b); cells[3][3].stringValue = change(b - a)
        } else { for c in 1...3 { cells[3][c].stringValue = "–" } }
        if ri > -90 && ro > -90 {
            let cut = ri - ro
            let kept = vi > -90 && vo > -90 ? vo - vi : 0
            removed.stringValue = String(format: "%.0f dB", max(0, cut))
            var note = cut >= 10 ? String(format: "Room noise is about %.0f× quieter for the call.", pow(10, cut / 20)) : "Little steady noise to remove right now."
            if vi > -90 && vo > -90 { note += String(format: " Your voice changed by %+.0f dB.", kept) }
            if mic.sendRaw { note += " The call hears the raw mic now." }
            removedNote.stringValue = note
        } else {
            removed.stringValue = "–"
            removedNote.stringValue = mic.running ? "Talk for a few seconds, then stay quiet for a few seconds." : "Clean Mic is off. Turn it on from the menu bar."
        }
    }

    @objc func pickMic() {
        if micPop.indexOfSelectedItem == 0 { UserDefaults.standard.removeObject(forKey: "mic") }
        else { UserDefaults.standard.set(micPop.titleOfSelectedItem, forKey: "mic") }
        mic.start()
        onChange?()
    }
    @objc func sendPick() { mic.sendRaw = sendSeg.selectedSegment == 1; onChange?() }
    @objc func denToggle() { mic.denoiseOn = denBox.state == .on; mic.meter.reset(); refreshControls(); onChange?() }
    @objc func strongToggle() { mic.strong = strongBox.state == .on; mic.meter.reset(); onChange?() }
    @objc func gateToggle() { mic.gate.on = gateBox.state == .on; mic.meter.reset(); onChange?() }
    @objc func record() {
        guard mic.running else { recNote.stringValue = "Turn Clean Mic on first."; return }
        player?.stop()
        mic.meter.record(seconds: 5, rate: mic.rate)
        recBtn.isEnabled = false; playA.isEnabled = false; playB.isEnabled = false
        recNote.stringValue = "Recording… talk now."
    }
    private func play(_ d: Data?) {
        guard let d = d else { return }
        player?.stop()
        player = try? AVAudioPlayer(data: d)
        player?.play()
    }
    @objc func playBefore() { play(clips?.0) }
    @objc func playAfter() { play(clips?.1) }

    private var saved: [[String: Any]] {
        get { UserDefaults.standard.array(forKey: "results") as? [[String: Any]] ?? [] }
        set { UserDefaults.standard.set(newValue, forKey: "results") }
    }
    @objc func saveResult() {
        let (ri, ro, vi, vo) = mic.meter.averages()
        guard ri > -90, ro > -90 else { results.stringValue = "Talk and stay quiet for a few seconds first."; return }
        var s = saved
        s.insert(["mic": mic.micName, "ri": ri, "ro": ro, "vi": vi, "vo": vo, "at": Date().timeIntervalSince1970,
                  "strong": mic.strong, "den": mic.denoiseOn, "gate": mic.gate.on], at: 0)
        saved = Array(s.prefix(12))
        showResults()
    }
    @objc func clearResults() { saved = []; showResults() }
    func showResults() {
        let s = saved
        guard !s.isEmpty else { results.stringValue = "Save one result per mic in the same place (e.g. the café), then switch the mic and save again."; return }
        let df = DateFormatter(); df.dateFormat = "MMM d, HH:mm"
        results.stringValue = s.map { r in
            let ri = r["ri"] as? Float ?? -90, ro = r["ro"] as? Float ?? -90, vi = r["vi"] as? Float ?? -90, vo = r["vo"] as? Float ?? -90
            let when = df.string(from: Date(timeIntervalSince1970: r["at"] as? Double ?? 0))
            let mode = (r["den"] as? Bool ?? true) ? ((r["strong"] as? Bool ?? false) ? "strong" : "normal") : "no denoise"
            let voice = vi > -90 && vo > -90 ? String(format: " · voice over room %.0f → %.0f dB", vi - ri, vo - ro) : ""
            return String(format: "%@ · %@ · %@\n   room %.0f → %.0f dB (−%.0f dB)", r["mic"] as? String ?? "?", when, mode, ri, ro, ri - ro) + voice
        }.joined(separator: "\n")
    }
}

final class FlippedView: NSView {
    override var isFlipped: Bool { true }
    override func draw(_ r: NSRect) { C.bg.setFill(); r.fill() }
}

// MARK: - Menu bar

final class App: NSObject, NSApplicationDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu()
    let mic: CleanMic
    var meterTimer: Timer?
    var restartWork: DispatchWorkItem?
    lazy var meterWin: MeterWindow = { let w = MeterWindow(mic); w.onChange = { [weak self] in self?.redraw() }; return w }()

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
        if CommandLine.arguments.contains("--meter") { DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.meterWin.show() } }
        // Test aid: --snapshot <file.png> saves the meter window after 15 s (SNAP_SECONDS) and quits.
        if let i = CommandLine.arguments.firstIndex(of: "--snapshot"), i + 1 < CommandLine.arguments.count {
            let path = CommandLine.arguments[i + 1]
            let wait = Double(ProcessInfo.processInfo.environment["SNAP_SECONDS"] ?? "") ?? 15
            DispatchQueue.main.asyncAfter(deadline: .now() + wait) {
                if let v = self.meterWin.win.contentView, let rep = v.bitmapImageRepForCachingDisplay(in: v.bounds) {
                    v.cacheDisplay(in: v.bounds, to: rep)
                    try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
                }
                let (ri, ro, vi, vo) = self.mic.meter.averages()
                print(String(format: "room %.1f -> %.1f, voice %.1f -> %.1f", ri, ro, vi, vo))
                self.mic.stop(); exit(0)
            }
        }
        meterTimer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.redraw() }
        redraw()
    }

    func restartSoon() {
        guard mic.running || !mic.problem.isEmpty else { return }
        restartWork?.cancel()
        let w = DispatchWorkItem { [weak self] in
            guard let self = self else { return }
            if self.mic.healthy { return }
            self.mic.start()
        }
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
        menu.addItem(withTitle: "Live meter…", action: #selector(openMeter), keyEquivalent: "m").target = self
        if mic.sendRaw { line("Sending the raw mic (compare mode)") }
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
    @objc func openMeter() { meterWin.show() }
    @objc func denToggle() { mic.denoiseOn.toggle(); redraw() }
    @objc func strongToggle() { mic.strong.toggle(); redraw() }
    @objc func gateToggle() { mic.gate.on.toggle(); redraw() }
    @objc func quit() { mic.stop(); NSApp.terminate(nil) }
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
