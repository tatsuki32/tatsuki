// Tatsuki's Desk — Glance's eyes: one photo from the built-in camera and one picture of the screen, when asked.
// desk/glance.py starts it with `open` so macOS asks for Camera and Screen Recording for this app alone, not for Python.
// Rebuilding changes its identity and loses those permissions, so glance.py builds it only once.
//
//   TatsukiGlance status <folder>     writes <folder>/result.json: {camera: allowed|denied|ask, screen: true|false}
//   TatsukiGlance setup <folder>      lets macOS ask for both permissions (its own prompts), then the same as status
//   TatsukiGlance shoot <folder> [--skip id,id] [--no-face] [--allow-mic] [--face 640] [--screen 1568]
//     writes <folder>/screen.jpg, <folder>/face.jpg (when there is one) and <folder>/result.json
//   TatsukiGlance enroll <folder>     five camera frames with one face each -> <folder>/face.json (numbers that describe
//     the face, never the picture). glance.py moves it to glance/face.json.
//   TatsukiGlance track <folder> --seconds 300 [--match 0.6] [--calib] [--skip id,id] [--allow-mic]
//     the camera at 10 frames a second and the screen once a second, turned into numbers as they come (nothing is
//     recorded as a video): face points, the pointer, clicks, key and scroll counts, the app in front, which part of
//     the screen changed. Three small screen pictures and three small camera pictures for one remark. -> result.json
//     When glance/face.json exists it first checks that the one face in front is that face, and stops at once when it
//     is not. Without it (the default: only the owner uses this Mac) it records whenever there is one face in front.
//   TatsukiGlance activity <folder> --until <epoch> [--skip id,id]
//     runs until then (or until <folder>/stop appears), once a second: the app in front, its window title, key, click
//     and scroll counts, how far the pointer moved, idle seconds. One file a minute, <folder>/m-<minute>.json. No camera,
//     no picture. Counts come from macOS's event counters: which key was pressed is never known.
//
// What it refuses, whoever starts it and with whatever arguments:
// - <folder> must be a ".shot-…" (or, for activity, ".act-…") folder inside a folder named "glance" (the Desk's own
//   work folder): it writes nowhere else. track reads one file besides: glance/face.json.
// - Nothing is taken while the screen is locked, while a never-capture app is in front, while a private browser window
//   is on screen, or while another app is using a camera or a microphone (a call or a recording: other people would be
//   in the picture). All of it is checked before the pictures and again after them, before anything is written.
// - The never-capture apps in `alwaysSkip` cannot be switched off from outside; --skip only adds to them. Their windows
//   are left out of the picture even when they sit behind.
// Pictures are made small before they are written. It sends nothing anywhere and keeps nothing.
// What it cannot do: tell apart the programs of this Mac's own user. Any of them could start it, as with every app that
// holds a permission; the rules above are what such a program would still get.
import AppKit
import AVFoundation
import CoreAudio
import ScreenCaptureKit
import Vision
import CoreImage

let args = CommandLine.arguments
let folder = URL(fileURLWithPath: args[2], isDirectory: true).standardizedFileURL  // read only after main() has checked the arguments

func option(_ name: String) -> String? {
    guard let i = args.firstIndex(of: name), i + 1 < args.count else { return nil }
    return args[i + 1]
}
// LINE, password managers, Keychain Access, System Settings. The same list as SKIP in glance.py; a prefix covers versions and helpers.
let alwaysSkip = ["jp.naver.line.mac", "com.1password", "com.agilebits.onepassword", "com.apple.Passwords", "com.apple.keychainaccess",
                  "com.bitwarden.desktop", "com.apple.systempreferences"]
let skip = alwaysSkip + (option("--skip") ?? "").split(separator: ",").map(String.init).filter { !$0.isEmpty }
let wantFace = !args.contains("--no-face")
let micCounts = !args.contains("--allow-mic")
let faceMax = min(max(Int(option("--face") ?? "") ?? 640, 160), 640)
let screenMax = min(max(Int(option("--screen") ?? "") ?? 1568, 320), 1568)
let privateMarks = ["Incognito", "シークレット", "Private Browsing", "プライベートブラウズ", "InPrivate"]

// Goes up whenever a rule in this file changes. glance.py (APP_VERSION) refuses an app that answers with a lower number,
// because an app built from an older copy of this file would be missing the newer rules.
let version = 3

func finish(_ value: [String: Any], code: Int32 = 0) -> Never {
    // written last and read by glance.py only after this program has ended, so a plain write is enough
    let data = try! JSONSerialization.data(withJSONObject: value.merging(["v": version]) { a, _ in a }, options: [.sortedKeys])
    try? data.write(to: folder.appendingPathComponent("result.json"))
    exit(code)
}

func cameraState() -> String {
    switch AVCaptureDevice.authorizationStatus(for: .video) {
    case .authorized: return "allowed"
    case .denied, .restricted: return "denied"
    default: return "ask"
    }
}
func permissions() -> [String: Any] { ["camera": cameraState(), "screen": CGPreflightScreenCaptureAccess()] }

func isLocked() -> Bool {
    guard let s = CGSessionCopyCurrentDictionary() as? [String: Any] else { return true }  // no session on screen: nobody can be seen
    return (s["CGSSessionScreenIsLocked"] as? Bool ?? false) || (s[kCGSessionOnConsoleKey as String] as? Bool == false)
}

// "com.agilebits.onepassword" also covers "com.agilebits.onepassword7" and an app's helpers
func skipped(_ bundle: String?) -> Bool {
    guard let b = bundle, !b.isEmpty else { return false }
    return skip.contains { b == $0 || b.hasPrefix($0) }
}

// The Mac's own camera only: never an iPhone used as a camera, never an external one.
func builtInCamera() -> AVCaptureDevice? {
    let found = AVCaptureDevice.DiscoverySession(deviceTypes: [.builtInWideAngleCamera], mediaType: .video, position: .unspecified).devices
    return found.first { !$0.isContinuityCamera }
}

// Any camera at all, in use by another app: built-in, external, or an iPhone.
func cameraBusy() -> Bool {
    let kinds: [AVCaptureDevice.DeviceType] = [.builtInWideAngleCamera, .external, .continuityCamera, .deskViewCamera]
    return AVCaptureDevice.DiscoverySession(deviceTypes: kinds, mediaType: .video, position: .unspecified).devices
        .contains { $0.isInUseByAnotherApplication }
}

// Core Audio, read only. Each returns nil when Core Audio will not answer; the callers count that as "in use".
func audioNumber(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector) -> UInt32? {
    var addr = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var value = UInt32(0), size = UInt32(MemoryLayout<UInt32>.size)
    return AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &value) == noErr ? value : nil
}
func audioObjects(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> [AudioObjectID]? {
    var addr = AudioObjectPropertyAddress(mSelector: selector, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    var size = UInt32(0)
    guard AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &size) == noErr else { return nil }
    var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    if ids.isEmpty { return [] }
    guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &ids) == noErr else { return nil }
    return ids
}

// The programs listening to a microphone right now, other than this one; nil when Core Audio will not say.
// macOS 14.2 and later tells it per program, whatever kind of device the sound comes in through. Before that, any device
// that can take sound in and is running counts (a headset playing music too: better to skip one than to take a call).
func microphoneUsers() -> [String]? {
    let system = AudioObjectID(kAudioObjectSystemObject)
    if #available(macOS 14.2, *) {
        guard let programs = audioObjects(system, kAudioHardwarePropertyProcessObjectList) else { return nil }
        var users: [String] = []
        for p in programs {
            guard let listening = audioNumber(p, kAudioProcessPropertyIsRunningInput) else { return nil }
            if listening == 0 { continue }
            guard let pid = audioNumber(p, kAudioProcessPropertyPID) else { return nil }
            if pid_t(bitPattern: pid) == getpid() { continue }
            users.append(NSRunningApplication(processIdentifier: pid_t(bitPattern: pid))?.localizedName ?? "another program")
        }
        return users
    }
    guard let devices = audioObjects(system, kAudioHardwarePropertyDevices) else { return nil }
    for d in devices {
        guard let inputs = audioObjects(d, kAudioDevicePropertyStreams, kAudioObjectPropertyScopeInput) else { return nil }
        if inputs.isEmpty { continue }
        guard let running = audioNumber(d, kAudioDevicePropertyDeviceIsRunningSomewhere) else { return nil }
        if running != 0 { return ["a microphone"] }
    }
    return []
}

// Who makes this a call or a recording: [] when nobody does.
func callers() -> [String] {
    var who: [String] = cameraBusy() ? ["a camera in use"] : []
    if micCounts {
        if let users = microphoneUsers() { who += users } else { who.append("microphone state unknown") }
    }
    return who
}
func onCall() -> Bool { !callers().isEmpty }

// A private browser window anywhere on screen, in front or behind. Browsers that do not say so in the window's title
// (Safari) cannot be told apart.
func privateWindow(in content: SCShareableContent) -> Bool {
    content.windows.contains { w in w.isOnScreen && w.windowLayer == 0 && privateMarks.contains { (w.title ?? "").contains($0) } }
}

func jpeg(_ image: CGImage, maxSide: Int, quality: Double) -> Data? {
    let scale = min(1.0, Double(maxSide) / Double(max(image.width, image.height)))
    let w = max(1, Int(Double(image.width) * scale)), h = max(1, Int(Double(image.height) * scale))
    guard let space = CGColorSpace(name: CGColorSpace.sRGB),
          let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
    ctx.interpolationQuality = .high
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    guard let out = ctx.makeImage() else { return nil }
    return NSBitmapImageRep(cgImage: out).representation(using: .jpeg, properties: [.compressionFactor: quality])
}

final class Shutter: NSObject, AVCapturePhotoCaptureDelegate {
    var done: ((Data?) -> Void)?
    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        done?(error == nil ? photo.fileDataRepresentation() : nil)
        done = nil
    }
}
let shutter = Shutter()

// One still. The camera's light is on for about two seconds: macOS shows it, and nothing here tries to hide it.
func takeFace(_ device: AVCaptureDevice) async -> Data? {
    let session = AVCaptureSession()
    if session.canSetSessionPreset(.vga640x480) { session.sessionPreset = .vga640x480 }
    guard let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) else { return nil }
    session.addInput(input)
    let output = AVCapturePhotoOutput()
    guard session.canAddOutput(output) else { return nil }
    session.addOutput(output)
    session.startRunning()
    defer { session.stopRunning() }
    try? await Task.sleep(nanoseconds: 1_500_000_000)  // the first frames are dark until the exposure settles
    let raw: Data? = await withCheckedContinuation { c in
        shutter.done = { c.resume(returning: $0) }
        output.capturePhoto(with: AVCapturePhotoSettings(format: [AVVideoCodecKey: AVVideoCodecType.jpeg]), delegate: shutter)
    }
    guard let raw = raw, let image = NSBitmapImageRep(data: raw)?.cgImage else { return nil }
    return jpeg(image, maxSide: faceMax, quality: 0.7)
}

// The display the window in front is on; the main display when that cannot be told.
func display(for front: NSRunningApplication?, in content: SCShareableContent) -> SCDisplay? {
    if let pid = front?.processIdentifier,
       let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]],
       let top = list.first(where: { ($0[kCGWindowOwnerPID as String] as? Int32) == pid && ($0[kCGWindowLayer as String] as? Int) == 0 }),
       let b = top[kCGWindowBounds as String] as? NSDictionary, let r = CGRect(dictionaryRepresentation: b),
       let d = content.displays.first(where: { $0.frame.contains(CGPoint(x: r.midX, y: r.midY)) }) {
        return d
    }
    return content.displays.first { $0.displayID == CGMainDisplayID() } ?? content.displays.first
}

func shoot() async -> Never {
    if isLocked() { finish(["skipped": "locked"]) }
    let front = NSWorkspace.shared.frontmostApplication
    let frontInfo: [String: Any] = ["bundle": front?.bundleIdentifier ?? "", "name": front?.localizedName ?? ""]
    if skipped(front?.bundleIdentifier) { finish(["skipped": "app", "front": frontInfo]) }
    let who = callers()
    if !who.isEmpty { finish(["skipped": "call", "front": frontInfo, "by": who]) }
    guard CGPreflightScreenCaptureAccess() else { finish(["error": "screen permission", "permissions": permissions()], code: 1) }

    let content: SCShareableContent
    do { content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true) }
    catch { finish(["error": "screen list", "permissions": permissions()], code: 1) }
    if privateWindow(in: content) { finish(["skipped": "private", "front": frontInfo]) }
    guard let disp = display(for: front, in: content) else { finish(["error": "no display"], code: 1) }
    let hide = content.applications.filter { skipped($0.bundleIdentifier) }
    let hidden = Set(content.windows.filter { $0.isOnScreen && $0.windowLayer == 0 && skipped($0.owningApplication?.bundleIdentifier) }
        .compactMap { $0.owningApplication?.applicationName })
    let config = SCStreamConfiguration()
    let mode = CGDisplayCopyDisplayMode(disp.displayID)
    let pw = Double(mode?.pixelWidth ?? disp.width * 2), ph = Double(mode?.pixelHeight ?? disp.height * 2)
    let scale = min(1.0, Double(screenMax) / max(pw, ph))
    config.width = max(1, Int(pw * scale))
    config.height = max(1, Int(ph * scale))
    config.showsCursor = false
    let filter = SCContentFilter(display: disp, excludingApplications: hide, exceptingWindows: [])
    let screen: CGImage
    do { screen = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config) }
    catch { finish(["error": "screen capture", "permissions": permissions()], code: 1) }
    guard let screenData = jpeg(screen, maxSide: screenMax, quality: 0.6) else { finish(["error": "screen encode"], code: 1) }

    var result: [String: Any] = ["ok": true, "front": frontInfo, "screen": "screen.jpg", "hidden": hidden.sorted(), "permissions": permissions()]
    var faceData: Data?
    let cam = builtInCamera()
    if !wantFace { result["faceWhy"] = "off" }
    else if cameraState() != "allowed" { result["faceWhy"] = "permission" }
    else if cam == nil { result["faceWhy"] = "no camera" }  // lid closed, or a Mac without one
    else {
        faceData = await takeFace(cam!)
        if faceData == nil { result["faceWhy"] = "failed" }
    }
    // The screen may have changed while the pictures were taken (a call began, a private window opened, another app came
    // to the front): look at everything once more, and write nothing if any of it is true now.
    if isLocked() { finish(["skipped": "locked"]) }
    if skipped(NSWorkspace.shared.frontmostApplication?.bundleIdentifier) { finish(["skipped": "app", "front": frontInfo]) }
    let whoNow = callers()
    if !whoNow.isEmpty { finish(["skipped": "call", "front": frontInfo, "by": whoNow]) }
    guard let after = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true) else {
        finish(["error": "screen list", "permissions": permissions()], code: 1)
    }
    if privateWindow(in: after) { finish(["skipped": "private", "front": frontInfo]) }
    do {
        try screenData.write(to: folder.appendingPathComponent("screen.jpg"))
        if let f = faceData {
            try f.write(to: folder.appendingPathComponent("face.jpg"))
            result["face"] = "face.jpg"
        }
    } catch { finish(["error": "write"], code: 1) }
    finish(result)
}

func setup() async -> Never {
    if cameraState() == "ask" { _ = await AVCaptureDevice.requestAccess(for: .video) }
    if !CGPreflightScreenCaptureAccess() { _ = CGRequestScreenCaptureAccess() }  // macOS shows its prompt; the switch is in System Settings
    finish(permissions())
}

// ---------- numbers from the camera (enroll, track) ----------

func now() -> Double { Date().timeIntervalSince1970 }
func r4(_ v: Double) -> Double { (v * 10000).rounded() / 10000 }

final class Camera: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    let session = AVCaptureSession()
    let queue = DispatchQueue(label: "glance.camera")
    var onFrame: ((CVPixelBuffer, Double) -> Void)?
    var lastAt = 0.0
    var every = 0.1
    func start(_ device: AVCaptureDevice) -> Bool {
        if session.canSetSessionPreset(.vga640x480) { session.sessionPreset = .vga640x480 }
        guard let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) else { return false }
        session.addInput(input)
        let out = AVCaptureVideoDataOutput()
        out.alwaysDiscardsLateVideoFrames = true
        out.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        out.setSampleBufferDelegate(self, queue: queue)
        guard session.canAddOutput(out) else { return false }
        session.addOutput(out)
        session.startRunning()
        return true
    }
    func stop() { session.stopRunning() }
    func captureOutput(_ output: AVCaptureOutput, didOutput sb: CMSampleBuffer, from connection: AVCaptureConnection) {
        let t = now()
        if t - lastAt < every { return }
        lastAt = t
        guard let px = CMSampleBufferGetImageBuffer(sb) else { return }
        onFrame?(px, t)
    }
}
let camera = Camera()
let ciContext = CIContext()

func faces(_ px: CVPixelBuffer) -> [VNFaceObservation] {
    let req = VNDetectFaceLandmarksRequest()
    req.revision = VNDetectFaceLandmarksRequestRevision3
    try? VNImageRequestHandler(cvPixelBuffer: px, orientation: .up, options: [:]).perform([req])
    return req.results ?? []
}

func regionBox(_ r: VNFaceLandmarkRegion2D?) -> CGRect? {
    guard let r = r, r.pointCount > 0 else { return nil }
    let ps = r.normalizedPoints
    let xs = ps.map { $0.x }, ys = ps.map { $0.y }
    return CGRect(x: xs.min()!, y: ys.min()!, width: xs.max()! - xs.min()!, height: ys.max()! - ys.min()!)
}

// One camera frame as numbers: [t, faces, cx, cy, w, h, yaw, pitch, roll, lpx, lpy, rpx, rpy, leftOpen, rightOpen, mouth].
// The pupils are placed inside their own eye's box (0..1), which is what moves when the eyes move. -1 = not found.
func frameRow(_ t: Double, _ all: [VNFaceObservation]) -> [Double] {
    guard let f = all.max(by: { $0.boundingBox.width < $1.boundingBox.width }) else { return [r4(t), 0] }
    let b = f.boundingBox, lm = f.landmarks
    let le = regionBox(lm?.leftEye), re = regionBox(lm?.rightEye)
    func rel(_ p: CGPoint?, _ e: CGRect?) -> [Double] {
        guard let p = p, let e = e, e.width > 0, e.height > 0 else { return [-1, -1] }
        return [Double((p.x - e.minX) / e.width), Double((p.y - e.minY) / e.height)]
    }
    let lp = rel(lm?.leftPupil?.normalizedPoints.first, le), rp = rel(lm?.rightPupil?.normalizedPoints.first, re)
    let open = { (e: CGRect?) -> Double in e.map { Double($0.height / max($0.width, 0.0001)) } ?? -1 }
    let ol = regionBox(lm?.outerLips), il = regionBox(lm?.innerLips)
    let mouth = (ol != nil && il != nil && ol!.width > 0) ? Double(il!.height / ol!.width) : -1
    let v: [Double] = [Double(b.midX), Double(b.midY), Double(b.width), Double(b.height), f.yaw?.doubleValue ?? 0, f.pitch?.doubleValue ?? 0,
                       f.roll?.doubleValue ?? 0, lp[0], lp[1], rp[0], rp[1], open(le), open(re), mouth]
    return [r4(t), Double(all.count)] + v.map(r4)
}

func cgImage(_ px: CVPixelBuffer) -> CGImage? {
    let ci = CIImage(cvPixelBuffer: px)
    return ciContext.createCGImage(ci, from: ci.extent)
}

// What the face looks like, as numbers (Vision's feature print of the face's crop). Never the picture.
func facePrint(_ px: CVPixelBuffer, _ f: VNFaceObservation) -> VNFeaturePrintObservation? {
    let ci = CIImage(cvPixelBuffer: px)
    let W = ci.extent.width, H = ci.extent.height, r = f.boundingBox
    let crop = CGRect(x: r.minX * W, y: r.minY * H, width: r.width * W, height: r.height * H)
        .insetBy(dx: -r.width * W * 0.15, dy: -r.height * H * 0.15).intersection(ci.extent)
    guard !crop.isEmpty, let cg = ciContext.createCGImage(ci.cropped(to: crop), from: crop) else { return nil }
    let req = VNGenerateImageFeaturePrintRequest()
    try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
    return req.results?.first
}

func distance(_ a: VNFeaturePrintObservation, _ b: VNFeaturePrintObservation) -> Float? {
    var d = Float(0)
    return (try? a.computeDistance(&d, to: b)) != nil ? d : nil
}

func enrolled() -> [VNFeaturePrintObservation] {
    let file = folder.deletingLastPathComponent().appendingPathComponent("face.json")
    guard let data = try? Data(contentsOf: file), let rec = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let prints = rec["prints"] as? [String] else { return [] }
    return prints.compactMap { Data(base64Encoded: $0) }.compactMap { try? NSKeyedUnarchiver.unarchivedObject(ofClass: VNFeaturePrintObservation.self, from: $0) }
}

final class Box<T> {  // one value shared between the camera's queue and the loop, behind a lock
    private var v: T
    private let lock = NSLock()
    init(_ v: T) { self.v = v }
    func get() -> T { lock.lock(); defer { lock.unlock() }; return v }
    func change(_ f: (inout T) -> Void) { lock.lock(); f(&v); lock.unlock() }
}

func enroll() async -> Never {
    guard cameraState() == "allowed" else { finish(["error": "camera permission", "permissions": permissions()], code: 1) }
    guard let cam = builtInCamera() else { finish(["error": "no camera"], code: 1) }
    if cameraBusy() { finish(["skipped": "call", "by": ["a camera in use"]]) }
    let got = Box<[VNFeaturePrintObservation]>([]), seen = Box<Int>(0), crowd = Box<Bool>(false)
    camera.every = 0.7
    camera.onFrame = { px, _ in
        let all = faces(px)
        seen.change { $0 += 1 }
        if all.count > 1 { crowd.change { $0 = true }; return }
        guard all.count == 1, let p = facePrint(px, all[0]) else { return }
        got.change { if $0.count < 5 { $0.append(p) } }
    }
    guard camera.start(cam) else { finish(["error": "camera"], code: 1) }
    let end = now() + 12
    while now() < end && got.get().count < 5 { try? await Task.sleep(nanoseconds: 200_000_000) }
    camera.stop()
    let prints = got.get()
    if crowd.get() && prints.count < 5 { finish(["skipped": "others"]) }
    if prints.count < 5 { finish(["error": seen.get() == 0 ? "no frames" : "no face"], code: 1) }
    var ds: [Float] = []
    for i in 0..<prints.count { for j in (i + 1)..<prints.count { if let d = distance(prints[i], prints[j]) { ds.append(d) } } }
    let coded = prints.compactMap { try? NSKeyedArchiver.archivedData(withRootObject: $0, requiringSecureCoding: true).base64EncodedString() }
    let out: [String: Any] = ["prints": coded, "spread": ds.isEmpty ? 0 : Double(ds.reduce(0, +)) / Double(ds.count), "at": Int(now())]
    guard let data = try? JSONSerialization.data(withJSONObject: out) else { finish(["error": "encode"], code: 1) }
    do { try data.write(to: folder.appendingPathComponent("face.json")) } catch { finish(["error": "write"], code: 1) }
    finish(["ok": true, "spread": out["spread"]!])
}

// ---------- the pointer and the event counters (track, activity) ----------

func pointer() -> CGPoint { CGEvent(source: nil)?.location ?? .zero }  // global, top-left origin, in points
func counter(_ t: CGEventType) -> UInt32 { CGEventSource.counterForEventType(.combinedSessionState, eventType: t) }
func clickCount() -> UInt32 { counter(.leftMouseDown) &+ counter(.rightMouseDown) }
func idleSeconds() -> Double { CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: CGEventType(rawValue: ~0)!) }

func builtInDisplay() -> CGDirectDisplayID {
    var ids = [CGDirectDisplayID](repeating: 0, count: 8), n = UInt32(0)
    CGGetOnlineDisplayList(8, &ids, &n)
    return ids.prefix(Int(n)).first { CGDisplayIsBuiltin($0) != 0 } ?? CGMainDisplayID()
}

// The window in front: [bundle, app name, window title]. The title is left empty for a never-capture app or a private window.
func frontWindow() -> (bundle: String, name: String, title: String, hidden: Bool, notice: Bool) {
    let app = NSWorkspace.shared.frontmostApplication
    let bundle = app?.bundleIdentifier ?? "", name = app?.localizedName ?? ""
    let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
    let top = list.first { ($0[kCGWindowOwnerPID as String] as? Int32) == app?.processIdentifier && ($0[kCGWindowLayer as String] as? Int) == 0 }
    let title = (top?[kCGWindowName as String] as? String) ?? ""
    let notice = list.contains { w in
        let owner = (w[kCGWindowOwnerName as String] as? String) ?? ""
        return (owner == "NotificationCenter" || owner == "Notification Center") && ((w[kCGWindowLayer as String] as? Int) ?? 0) > 0
    }
    let hidden = skipped(bundle) || privateMarks.contains { title.contains($0) }
    return (hidden ? "" : bundle, hidden ? "" : name, hidden ? "" : String(title.prefix(120)), hidden, notice)
}

// ---------- the screen, small (track) ----------

func gray(_ image: CGImage, _ w: Int, _ h: Int) -> [UInt8]? {
    var px = [UInt8](repeating: 0, count: w * h)
    guard let ctx = CGContext(data: &px, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w, space: CGColorSpaceCreateDeviceGray(),
                              bitmapInfo: CGImageAlphaInfo.none.rawValue) else { return nil }
    ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
    return px
}

// How much each ninth of the screen changed since the last second, 0..255, row by row from the top left.
func changed(_ a: [UInt8], _ b: [UInt8], _ w: Int, _ h: Int) -> [Int] {
    var sum = [Int](repeating: 0, count: 9), n = [Int](repeating: 0, count: 9)
    for y in 0..<h { for x in 0..<w {
        let cell = min(2, (h - 1 - y) * 3 / h) * 3 + min(2, x * 3 / w)  // CGContext rows start at the bottom
        sum[cell] += abs(Int(a[y * w + x]) - Int(b[y * w + x])); n[cell] += 1
    } }
    return (0..<9).map { n[$0] > 0 ? sum[$0] / n[$0] : 0 }
}

func track() async -> Never {
    let seconds = min(max(Double(option("--seconds") ?? "") ?? 300, 10), 600)
    let calib = args.contains("--calib")
    let match = Float(option("--match") ?? "") ?? 0.6
    if isLocked() { finish(["skipped": "locked"]) }
    let front0 = NSWorkspace.shared.frontmostApplication
    if skipped(front0?.bundleIdentifier) { finish(["skipped": "app"]) }
    let who = callers()
    if !who.isEmpty { finish(["skipped": "call", "by": who]) }
    guard cameraState() == "allowed" else { finish(["error": "camera permission", "permissions": permissions()], code: 1) }
    guard CGPreflightScreenCaptureAccess() else { finish(["error": "screen permission", "permissions": permissions()], code: 1) }
    guard let cam = builtInCamera() else { finish(["skipped": "no camera"]) }  // the lid is closed, or no built-in camera
    let mine = enrolled()  // optional: with no registered face, any one face in front is recorded (only the owner uses this Mac)
    let faceFile = folder.deletingLastPathComponent().appendingPathComponent("face.json").path
    if mine.isEmpty && (FileManager.default.fileExists(atPath: faceFile) || option("--match") != nil) {
        finish(["error": "face unreadable"], code: 1)  // a face was registered but cannot be read: record nothing rather than anyone
    }

    let rows = Box<[[Double]]>([]), me = Box<Float?>(nil), crowd = Box<Int>(0), faceShot = Box<Int>(-1), faceShots = Box<[String]>([])
    camera.every = 0.1
    camera.onFrame = { px, t in
        let all = faces(px)
        rows.change { $0.append(frameRow(t, all)) }
        if me.get() == nil && !mine.isEmpty && all.count >= 1 {
            if all.count > 1 { crowd.change { $0 += 1 } }
            else if let p = facePrint(px, all[0]) { me.change { $0 = mine.compactMap { distance(p, $0) }.min() } }
        }
        let want = faceShot.get()
        if want >= 0 && all.count <= 1, let cg = cgImage(px), let data = jpeg(cg, maxSide: 640, quality: 0.6) {
            let name = "face-\(want).jpg"
            if (try? data.write(to: folder.appendingPathComponent(name))) != nil { faceShots.change { $0.append(name) } }
            faceShot.change { $0 = -1 }
        }
    }
    guard camera.start(cam) else { finish(["error": "camera"], code: 1) }
    let t0 = now()
    while now() - t0 < 4 && rows.get().isEmpty { try? await Task.sleep(nanoseconds: 100_000_000) }
    if rows.get().isEmpty { camera.stop(); finish(["skipped": "no camera"]) }
    if mine.isEmpty {  // no registered face: still never record a crowd
        while now() - t0 < 8 && crowd.get() < 10 && !rows.get().contains(where: { $0.count > 1 && $0[1] == 1 }) { try? await Task.sleep(nanoseconds: 100_000_000) }
        if !rows.get().contains(where: { $0.count > 1 && $0[1] == 1 }) {
            camera.stop()
            finish(["skipped": rows.get().contains(where: { $0.count > 1 && $0[1] > 1 }) ? "others" : "no face"])
        }
    } else {  // the face in front must be the registered one: otherwise nothing at all is kept
        while now() - t0 < 8 && me.get() == nil && crowd.get() < 10 { try? await Task.sleep(nanoseconds: 100_000_000) }
        let d = me.get()
        if d == nil || d! > match {
            camera.stop()
            finish(["skipped": d == nil ? (crowd.get() > 0 ? "others" : "no face") : "not me", "me": d.map { Double($0) } ?? -1])
        }
    }

    // the pointer 20 times a second; a click is a step in macOS's click counter, placed where the pointer is
    let mouse = Box<[[Double]]>([]), clicks = Box<[[Double]]>([]), running = Box<Bool>(true)
    Thread.detachNewThread {
        var last = clickCount(), n = 0
        while running.get() {
            let p = pointer(), t = now(), c = clickCount()
            if c != last { clicks.change { $0.append([r4(t), Double(p.x).rounded(), Double(p.y).rounded()]) }; last = c }
            if n % 2 == 0 { mouse.change { $0.append([r4(t), Double(p.x).rounded(), Double(p.y).rounded()]) } }
            n += 1
            Thread.sleep(forTimeInterval: 0.05)
        }
    }

    let disp = builtInDisplay()
    let bounds = CGDisplayBounds(disp), mm = CGDisplayScreenSize(disp)
    var screenRows: [[Double]] = [], fronts: [[Any]] = [], counts: [[Double]] = [], shots: [String] = []
    var prev: [UInt8]? = nil, lastFront = "", lastKeys = counter(.keyDown), lastScroll = counter(.scrollWheel), lastClicks = clickCount()
    var stop = "", second = 0
    let marks = [0.2, 0.5, 0.8].map { Int(seconds * $0) }
    let gw = 96, gh = 60
    while Double(second) < seconds {
        let tick = t0 + 8 + Double(second)
        let wait = tick - now()
        if wait > 0 { try? await Task.sleep(nanoseconds: UInt64(wait * 1e9)) }
        let t = now()
        if FileManager.default.fileExists(atPath: folder.appendingPathComponent("stop").path) { stop = "stopped"; break }
        if isLocked() { stop = "locked"; break }
        let f = frontWindow()
        if f.hidden { stop = "app"; break }
        if second % 3 == 0 && !callers().isEmpty { stop = "call"; break }
        if let last = rows.get().last, t - last[0] > 5 { stop = "no camera"; break }  // the lid was closed
        let recent = rows.get().suffix(1200)
        if second > 120 && !recent.isEmpty && recent.filter({ $0[0] > t - 120 && $0[1] > 0 }).isEmpty { stop = "away"; break }
        if f.bundle != lastFront { fronts.append([r4(t), f.bundle, f.name]); lastFront = f.bundle }
        let k = counter(.keyDown), sc = counter(.scrollWheel), cl = clickCount()
        counts.append([r4(t), Double(k &- lastKeys), Double(cl &- lastClicks), Double(sc &- lastScroll), r4(idleSeconds())])
        lastKeys = k; lastScroll = sc; lastClicks = cl
        if second % 5 == 0, let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true),
           privateWindow(in: content) { stop = "private"; break }
        if let content = try? await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true),
           let d = content.displays.first(where: { $0.displayID == disp }) ?? content.displays.first {
            let hide = content.applications.filter { skipped($0.bundleIdentifier) }
            let filter = SCContentFilter(display: d, excludingApplications: hide, exceptingWindows: [])
            let big = marks.contains(second) && (rows.get().last?[1] ?? 0) <= 1
            let config = SCStreamConfiguration()
            config.width = big ? 1280 : gw * 4; config.height = big ? 800 : gh * 4; config.showsCursor = false
            if let img = try? await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config) {
                if let g = gray(img, gw, gh) {
                    if let p = prev { screenRows.append([r4(t)] + changed(p, g, gw, gh).map(Double.init)) }
                    prev = g
                }
                if big, let data = jpeg(img, maxSide: 640, quality: 0.6) {
                    let i = marks.firstIndex(of: second)!
                    if (try? data.write(to: folder.appendingPathComponent("screen-\(i).jpg"))) != nil { shots.append("screen-\(i).jpg") }
                    faceShot.change { $0 = i }
                }
            }
        }
        second += 1
    }
    running.change { $0 = false }
    camera.stop()
    try? await Task.sleep(nanoseconds: 150_000_000)
    finish(["ok": true, "start": r4(t0 + 8), "end": r4(now()), "stop": stop, "calib": calib, "me": me.get().map { Double($0) } ?? -1,
            "display": ["x": Double(bounds.minX), "y": Double(bounds.minY), "w": Double(bounds.width), "h": Double(bounds.height),
                        "mmw": Double(mm.width), "mmh": Double(mm.height)],
            "cam": rows.get(), "mouse": mouse.get(), "clicks": clicks.get(), "screen": screenRows, "front": fronts, "counts": counts,
            "screens": shots, "faces": faceShots.get()])
}

// ---------- the whole day, without the camera (activity) ----------

func activity() async -> Never {
    let until = min(Double(option("--until") ?? "") ?? 0, now() + 17 * 3600)
    let alive = folder.appendingPathComponent("alive"), stopFile = folder.appendingPathComponent("stop")
    if let a = try? FileManager.default.attributesOfItem(atPath: alive.path), let m = a[.modificationDate] as? Date,
       now() - m.timeIntervalSince1970 < 25, let s = try? String(contentsOf: alive), let pid = Int32(s), pid != getpid(), kill(pid, 0) == 0 {
        finish(["skipped": "running"])  // one is already counting
    }
    let moved = Box<Double>(0), running = Box<Bool>(true)
    Thread.detachNewThread {
        var last = pointer()
        while running.get() {
            Thread.sleep(forTimeInterval: 0.1)
            let p = pointer()
            moved.change { $0 += Double(hypot(p.x - last.x, p.y - last.y)) }
            last = p
        }
    }
    var minute = floor(now() / 60), secs: [[String: Any]] = []
    var lastKeys = counter(.keyDown), lastScroll = counter(.scrollWheel), lastClicks = clickCount()
    func flush() {
        if secs.isEmpty { return }
        let rec: [String: Any] = ["v": version, "m": Int(minute), "s": secs]
        if let data = try? JSONSerialization.data(withJSONObject: rec) {
            let tmp = folder.appendingPathComponent(".m-\(Int(minute)).tmp")
            if (try? data.write(to: tmp)) != nil { try? FileManager.default.moveItem(at: tmp, to: folder.appendingPathComponent("m-\(Int(minute)).json")) }
        }
        secs = []
    }
    var n = 0
    while true {
        let next = floor(now()) + 1
        try? await Task.sleep(nanoseconds: UInt64(max(0.01, next - now()) * 1e9))
        let t = now()
        if n % 10 == 0 { try? String(getpid()).write(to: alive, atomically: true, encoding: .utf8) }
        n += 1
        if t >= until || FileManager.default.fileExists(atPath: stopFile.path) || !FileManager.default.fileExists(atPath: folder.path) { break }
        if floor(t / 60) != minute { flush(); minute = floor(t / 60) }
        let k = counter(.keyDown), sc = counter(.scrollWheel), cl = clickCount()
        var d = 0.0
        moved.change { d = $0; $0 = 0 }
        var rec: [String: Any] = ["t": Int(t) % 60]
        if isLocked() { rec["l"] = 1 }
        else {
            let f = frontWindow()
            if f.hidden { rec["x"] = 1 } else { rec["b"] = f.bundle; rec["n"] = f.name; rec["w"] = f.title }
            if f.notice { rec["nt"] = 1 }
            rec["k"] = Int(k &- lastKeys); rec["c"] = Int(cl &- lastClicks); rec["s"] = Int(sc &- lastScroll); rec["d"] = Int(d); rec["i"] = Int(idleSeconds())
        }
        lastKeys = k; lastScroll = sc; lastClicks = cl
        secs.append(rec)
    }
    flush()
    running.change { $0 = false }
    try? FileManager.default.removeItem(at: alive)
    finish(["ok": true, "end": Int(now())])
}

@main struct Main {
    static func main() async {
        let cmds = ["status", "setup", "shoot", "enroll", "track", "activity"]
        guard args.count >= 3, cmds.contains(args[1]) else {
            FileHandle.standardError.write("usage: TatsukiGlance status|setup|shoot|enroll|track|activity <folder> [options]\n".data(using: .utf8)!)
            exit(2)
        }
        // only the Desk's own work folders: <…>/glance/.shot-<something>, and <…>/glance/.act-<something> for activity
        let prefix = args[1] == "activity" ? ".act-" : ".shot-"
        guard folder.lastPathComponent.hasPrefix(prefix), folder.deletingLastPathComponent().lastPathComponent == "glance" else {
            FileHandle.standardError.write("TatsukiGlance writes only into a \(prefix) folder inside a folder named glance\n".data(using: .utf8)!)
            exit(2)
        }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        // never hang: glance.py waits for this program, and a camera that does not answer must not hold it
        let limit: Double
        switch args[1] {
        case "setup": limit = 110
        case "enroll": limit = 40
        case "track": limit = min(max(Double(option("--seconds") ?? "") ?? 300, 10), 600) + 45
        case "activity": limit = max(60, min(Double(option("--until") ?? "") ?? 0, now() + 17 * 3600) - now() + 60)
        default: limit = 25
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + limit) { finish(["error": "timeout", "permissions": permissions()], code: 1) }
        switch args[1] {
        case "status": finish(permissions().merging(["call": callers()]) { a, _ in a })  // "call": who is using a camera or microphone right now
        case "setup": await setup()
        case "enroll": await enroll()
        case "track": await track()
        case "activity": await activity()
        default: await shoot()
        }
    }
}
