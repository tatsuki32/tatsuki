// Tatsuki's Desk — prototype: records the other side of a call straight from the app that plays it (Core Audio process tap, macOS 14.4).
// TatsukiAudioTap (ScreenCaptureKit) runs but gets silence from calls in Chrome. This one is kept apart until it is proven.
//
//   TatsukiCallTap record <folder> [seconds]
//     Same files as TatsukiAudioTap: appends 16 kHz mono 16-bit PCM to <folder>/them.pcm, writes <folder>/tap.json every second.
//     Stops after [seconds] (300 at most), on SIGTERM, when <folder>/stop appears, or when <folder>/alive is 60 seconds old.
//   TatsukiCallTap list     prints the apps that use sound now. Records nothing, needs no permission.
// It only listens: what you hear in your earphones does not change. Nothing is sent anywhere.
import Foundation
import CoreAudio
import AVFoundation

let rate = 16000.0
let callApps = ["us.zoom.", "com.google.Chrome", "com.brave.Browser", "com.apple.Safari", "com.apple.WebKit", "com.microsoft.teams",
                "com.microsoft.edgemac", "company.thebrowser.", "org.mozilla.firefox", "com.apple.FaceTime"]
let system = AudioObjectID(kAudioObjectSystemObject)

func address(_ s: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: s, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
}
func number(_ id: AudioObjectID, _ s: AudioObjectPropertySelector) -> UInt32 {
    var a = address(s), v: UInt32 = 0, n = UInt32(4)
    return AudioObjectGetPropertyData(id, &a, 0, nil, &n, &v) == noErr ? v : 0
}
func text(_ id: AudioObjectID, _ s: AudioObjectPropertySelector) -> String {
    var a = address(s), v: Unmanaged<CFString>?, n = UInt32(MemoryLayout<CFString?>.size)
    guard AudioObjectGetPropertyData(id, &a, 0, nil, &n, &v) == noErr, let s = v else { return "" }
    return s.takeRetainedValue() as String
}
func processes() -> [AudioObjectID] {
    var a = address(kAudioHardwarePropertyProcessObjectList), n: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(system, &a, 0, nil, &n) == noErr, n > 0 else { return [] }
    var ids = [AudioObjectID](repeating: 0, count: Int(n) / 4)
    guard AudioObjectGetPropertyData(system, &a, 0, nil, &n, &ids) == noErr else { return [] }
    return Array(ids.prefix(Int(n) / 4))
}
func isCall(_ id: AudioObjectID) -> Bool {
    let b = text(id, kAudioProcessPropertyBundleID)
    return callApps.contains { b.hasPrefix($0) }
}

let args = CommandLine.arguments
if args.count == 2, args[1] == "list" {
    print("output device:", text(number(system, kAudioHardwarePropertyDefaultOutputDevice), kAudioObjectPropertyName))
    for p in processes() {
        print(p, "pid", number(p, kAudioProcessPropertyPID), text(p, kAudioProcessPropertyBundleID),
              "out", number(p, kAudioProcessPropertyIsRunningOutput), "in", number(p, kAudioProcessPropertyIsRunningInput), isCall(p) ? "<- call app" : "")
    }
    exit(0)
}
guard args.count == 3 || args.count == 4, args[1] == "record" else {
    FileHandle.standardError.write("usage: TatsukiCallTap record <folder> [seconds] | list\n".data(using: .utf8)!)
    exit(2)
}
// Any program of this user can start this app and borrow its permission, so it writes only inside the test folder, and never for long.
func real(_ p: String) -> String? { realpath(p, nil).map { c in defer { free(c) }; return String(cString: c) } }
guard let root = real(NSHomeDirectory() + "/TatsukiDesk/desk/data/calltap-test"), let target = real(args[2]), target.hasPrefix(root + "/") else {
    FileHandle.standardError.write("only folders inside desk/data/calltap-test are allowed\n".data(using: .utf8)!)
    exit(2)
}
let folder = URL(fileURLWithPath: target, isDirectory: true)
let limit = args.count == 4 ? (Double(args[3]) ?? 0) : 300
guard limit.isFinite, limit >= 1, limit <= 300 else {
    FileHandle.standardError.write("seconds must be 1 to 300\n".data(using: .utf8)!)
    exit(2)
}
let pcmURL = folder.appendingPathComponent("them.pcm")
let statusURL = folder.appendingPathComponent("tap.json")

struct Trouble: Error { let what: String }
func check(_ s: OSStatus, _ what: String) throws { if s != noErr { throw Trouble(what: "\(what) (\(s))") } }

final class Tap {
    let queue = DispatchQueue(label: "calltap")   // everything below is touched only on this queue
    var tapID = AudioObjectID(kAudioObjectUnknown), aggregate = AudioObjectID(kAudioObjectUnknown)
    var proc: AudioDeviceIOProcID?
    var converter: AVAudioConverter?, input: AVAudioFormat?
    let output = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate, channels: 1, interleaved: false)!
    var tapped: [AudioObjectID] = [], device: AudioObjectID = 0
    var file: FileHandle?
    var written: Int64 = 0, started = Date().timeIntervalSince1970
    var origin = 0.0                               // host-clock second of sample 0
    var peak: Float = 0, topPeak: Float = 0, callbacks = 0
    // Ways to connect the tap. If one brings no sound data for 4 seconds while a call app is playing, the next is tried.
    let ways = ["output+autostart", "output", "tap-only", "speaker-clock"]
    var way = 0, builtAt = 0.0, rawCalls = 0, wayCallbacks = 0, wayPeak: Float = 0, layout = "", tries: [[String: Any]] = [], lastApps: [String] = []
    func note() {
        if builtAt > 0 { tries.append(["way": ways[way], "calls": rawCalls, "used": wayCallbacks, "max": Double(wayPeak), "layout": layout]) }
        if tries.count > 40 { tries.removeFirst() }
        rawCalls = 0; wayCallbacks = 0; wayPeak = 0; layout = ""; builtAt = 0
    }
    var state = "starting", error: String?

    func hostNow() -> Double { AVAudioTime.seconds(forHostTime: mach_absolute_time()) }

    func open() throws {
        if FileManager.default.fileExists(atPath: pcmURL.path) {
            let bytes = (try? FileManager.default.attributesOfItem(atPath: pcmURL.path)[.size] as? Int64) ?? 0
            written = bytes / 2
            if let d = try? Data(contentsOf: statusURL), let old = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any],
               let s = old["started"] as? Double { started = s }
        } else { FileManager.default.createFile(atPath: pcmURL.path, contents: nil) }
        file = try FileHandle(forWritingTo: pcmURL)
        file?.seekToEndOfFile()
        origin = hostNow() - (Date().timeIntervalSince1970 - started)
    }

    func status() {
        var o: [String: Any] = ["state": state, "pid": Int(getpid()), "level": Double(peak), "maxLevel": Double(topPeak), "callbacks": callbacks,
                                "apps": lastApps, "way": ways[way], "calls": rawCalls, "layout": layout, "tries": tries, "started": started,
                                "device": text(device, kAudioObjectPropertyName), "sourceRate": input?.sampleRate ?? 0,
                                "updated": Date().timeIntervalSince1970, "seconds": Double(written) / rate, "engine": "coreaudio-tap"]
        if let e = error { o["error"] = e }
        peak = 0
        if let d = try? JSONSerialization.data(withJSONObject: o) { try? d.write(to: statusURL, options: .atomic) }
    }

    func close() {
        note()
        if aggregate != kAudioObjectUnknown {
            if let p = proc { AudioDeviceStop(aggregate, p); AudioDeviceDestroyIOProcID(aggregate, p) }
            AudioHardwareDestroyAggregateDevice(aggregate)
        }
        if tapID != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tapID) }
        proc = nil; aggregate = AudioObjectID(kAudioObjectUnknown); tapID = AudioObjectID(kAudioObjectUnknown); tapped = []
    }

    // Chrome starts a new sound process, or earphones are plugged in: build the tap again. Otherwise leave it alone.
    func refresh() {
        let now = processes().filter(isCall).sorted(), out = number(system, kAudioHardwarePropertyDefaultOutputDevice)
        if now == tapped && out == device && error == nil {
            let playing = now.contains { number($0, kAudioProcessPropertyIsRunningOutput) != 0 }
            guard playing, wayCallbacks == 0, builtAt > 0, hostNow() - builtAt > 4 else { return }
            close(); way = (way + 1) % ways.count
        } else { close() }
        device = out
        guard !now.isEmpty else { state = "recording"; error = nil; return }   // no call yet: keep looking
        do { try build(now, out); state = "recording"; error = nil } catch {
            close(); self.error = (error as? Trouble)?.what ?? error.localizedDescription; state = "error"
        }
    }

    func build(_ ids: [AudioObjectID], _ out: AudioObjectID) throws {
        let d = CATapDescription(monoMixdownOfProcesses: ids)
        d.uuid = UUID(); d.name = "Tatsuki call"; d.isPrivate = true; d.muteBehavior = .unmuted
        try check(AudioHardwareCreateProcessTap(d, &tapID), "Could not make the tap")
        var a = address(kAudioTapPropertyFormat), f = AudioStreamBasicDescription(), n = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        try check(AudioObjectGetPropertyData(tapID, &a, 0, nil, &n, &f), "Could not read the tap's format")
        let uid = text(out, kAudioDevicePropertyDeviceUID)
        var desc: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Tatsuki call", kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: uid, kAudioAggregateDeviceIsPrivateKey: true, kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: uid]],
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: d.uuid.uuidString, kAudioSubTapDriftCompensationKey: true]]]
        if way > 0 { desc[kAudioAggregateDeviceTapAutoStartKey] = false }
        if way == 2 { desc[kAudioAggregateDeviceMainSubDeviceKey] = nil; desc[kAudioAggregateDeviceSubDeviceListKey] = nil }
        if way == 3 {
            desc[kAudioAggregateDeviceMainSubDeviceKey] = "BuiltInSpeakerDevice"
            desc[kAudioAggregateDeviceSubDeviceListKey] = [[kAudioSubDeviceUIDKey: "BuiltInSpeakerDevice"]]
        }
        try check(AudioHardwareCreateAggregateDevice(desc as CFDictionary, &aggregate), "Could not make the device")
        guard let inFormat = AVAudioFormat(streamDescription: &f), let c = AVAudioConverter(from: inFormat, to: output) else {
            throw Trouble(what: "Unknown sound format")
        }
        input = inFormat; converter = c
        try check(AudioDeviceCreateIOProcIDWithBlock(&proc, aggregate, queue) { [weak self] _, data, time, _, _ in
            self?.take(data, time.pointee)
        }, "Could not listen")
        try check(AudioDeviceStart(aggregate, proc), "Could not start")
        tapped = ids; builtAt = hostNow()
        lastApps = Array(Set(ids.map { text($0, kAudioProcessPropertyBundleID) })).sorted()
    }

    func take(_ data: UnsafePointer<AudioBufferList>, _ time: AudioTimeStamp) {
        rawCalls += 1
        if layout.isEmpty {
            layout = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: data)).map { "\($0.mNumberChannels)ch/\($0.mDataByteSize)b\($0.mData == nil ? "/nil" : "")" }.joined(separator: " ")
        }
        guard let inFormat = input, let c = converter, let file = file else { return }
        // A headset's own microphone comes first in the list; the tap is always the last buffer.
        guard let b = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: data)).last, let src = b.mData else { return }
        let frames = AVAudioFrameCount(b.mDataByteSize / inFormat.streamDescription.pointee.mBytesPerFrame)
        guard frames > 0, let inBuf = AVAudioPCMBuffer(pcmFormat: inFormat, frameCapacity: frames) else { return }
        inBuf.frameLength = frames
        guard let dst = inBuf.mutableAudioBufferList.pointee.mBuffers.mData else { return }
        memcpy(dst, src, min(Int(b.mDataByteSize), Int(inBuf.mutableAudioBufferList.pointee.mBuffers.mDataByteSize)))
        callbacks += 1; wayCallbacks += 1
        guard let outBuf = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: AVAudioFrameCount(Double(frames) * rate / inFormat.sampleRate) + 64) else { return }
        var given = false
        var bad: NSError?
        c.convert(to: outBuf, error: &bad) { _, s in
            if given { s.pointee = .noDataNow; return nil }
            given = true; s.pointee = .haveData; return inBuf
        }
        guard bad == nil, let p = outBuf.floatChannelData?[0] else { return }
        let count = Int(outBuf.frameLength)
        let at = time.mFlags.contains(.hostTimeValid) ? AVAudioTime.seconds(forHostTime: time.mHostTime) : hostNow()
        pad(to: Int64((at - origin) * rate))
        var samples = [Int16](repeating: 0, count: count)
        for i in 0..<count {
            let v = max(-1, min(1, p[i]))
            peak = max(peak, abs(v))
            samples[i] = Int16(v * 32767).littleEndian
        }
        topPeak = max(topPeak, peak); wayPeak = max(wayPeak, peak)
        written += Int64(count)
        samples.withUnsafeBytes { file.write(Data($0)) }
    }

    // Keep the file in step with the clock so the two voices line up
    func pad(to expected: Int64) {
        guard expected > written + Int64(rate / 10) else { return }
        var left = Int(expected - written) * 2
        written = expected
        while left > 0 { let n = min(left, 1 << 20); file?.write(Data(count: n)); left -= n }
    }

    func finish() {
        queue.sync {
            close()
            pad(to: Int64((hostNow() - origin) * rate))
            try? file?.synchronize(); try? file?.close(); file = nil
            state = "stopped"; status()
        }
        exit(0)
    }
}

let tap = Tap()
do { try tap.open() } catch { FileHandle.standardError.write("cannot write to the folder\n".data(using: .utf8)!); exit(1) }
signal(SIGTERM, SIG_IGN)
let term = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
term.setEventHandler { tap.finish() }
term.resume()
tap.queue.async { tap.refresh(); tap.status() }

let launched = Date()
Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in
    let fm = FileManager.default
    if fm.fileExists(atPath: folder.appendingPathComponent("stop").path) { tap.finish() }
    if Date().timeIntervalSince(launched) >= limit { tap.finish() }
    let alive = (try? fm.attributesOfItem(atPath: folder.appendingPathComponent("alive").path)[.modificationDate] as? Date) ?? launched
    if Date().timeIntervalSince(max(alive, launched)) > 60 { tap.finish() }
    tap.queue.async { tap.refresh(); tap.status() }
}
RunLoop.main.run()
