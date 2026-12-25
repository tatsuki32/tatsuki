// Tatsuki's Desk — Screen Nudge (desk/screen_nudge.py writes the rules, this app does the rest).
//
// Every second: which app is in front, and for a browser which site (asked from the browser with AppleScript every
// few seconds). When the front app or site is "Not work" (rules.json: notSites, notApps) inside the hours, the run
// grows; past steps[0] minutes the whole screen turns grayscale (macOS's own filter), past steps[1] a dark frame and a
// small bar come up, past steps[2] the screen is dimmed as well. Going back to anything else brings the colour back
// within about two seconds; the run starts again from 0 after `resetSecs` away from Not work.
//
// Fast mode (2026-12-25): the gray comes after `graySecs` seconds (15) instead of steps[0] minutes, and while it is
// gray a wave of 1…flockMax (150, random) creatures flies across every screen every `critterSecs` seconds (10):
// pegasi, winged zebras, dragons, winged cats and sushi cats; up to three cats meow (a tone made in code, no file).
// A dragon stops in the middle and spreads its wings for a moment. They let every click through and never cover the whole screen.
//
// The frame and the dim let every click through. The bar has two buttons: "Back to work" hides the app in front, and
// "I need 10 min" pauses the nudge (escapePerHour times an hour). Nothing is ever closed or blocked.
//
// Files, all in the folder given with --data (desk/data/glance/nudge):
//   rules.json   read when it changes (written by the server every minute)
//   status.json  written every few seconds: level, run, the key in front, the escape, whether the filter is ours
//   events.jsonl one line per run that reached level 1: start, end, key, genre, highest level, seconds
//   reads/<date>.json  seconds per page title in the browser in front ("<host>\t<title>"), for the title check:
//                the server asks Claude which titles are a waste of work time and sends them back in rules.json
//                (wasteTitles: key -> genre), and those count as Not work too.
// Never a page address (a site is its host name only), never an incognito window.
//
// Usage: TatsukiNudge --data <folder>      run (launchd keeps it running)
//        TatsukiNudge --off                 turn the grayscale filter off and quit (a rescue)
import Cocoa
import QuartzCore

let VERSION = 10
var dataDir = ""
var args = CommandLine.arguments.dropFirst().makeIterator()
var offOnly = false
while let a = args.next() {
    if a == "--data", let d = args.next() { dataDir = d }
    if a == "--off" { offOnly = true }
}

// ---------- the grayscale filter (UniversalAccess, the same switch as Accessibility › Display › Color Filters) ----------

typealias SetFn = @convention(c) (Bool) -> Void
typealias GetFn = @convention(c) () -> Bool
let ua = dlopen("/System/Library/PrivateFrameworks/UniversalAccess.framework/UniversalAccess", RTLD_NOW)
let uaSet: SetFn? = { if let p = dlsym(ua, "UAGrayscaleSetEnabled") { return unsafeBitCast(p, to: SetFn.self) }; return nil }()
let uaGet: GetFn? = { if let p = dlsym(ua, "UAGrayscaleIsEnabled") { return unsafeBitCast(p, to: GetFn.self) }; return nil }()

func grayIsOn() -> Bool { uaGet?() ?? false }
func setGray(_ on: Bool) { uaSet?(on) }

if offOnly {
    setGray(false)
    exit(0)
}
if dataDir.isEmpty {
    FileHandle.standardError.write("usage: TatsukiNudge --data <folder>\n".data(using: .utf8)!)
    exit(2)
}
try? FileManager.default.createDirectory(atPath: dataDir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])

// ---------- rules ----------

struct Rules {
    var on = true
    var days: Set<Int> = [0, 1, 3, 4]     // Monday = 0
    var from = 240, to = 1200            // minutes of the day, Mac clock
    var steps = [5, 10, 15]              // minutes of Not work before level 1, 2, 3
    var graySecs = 15                    // seconds before the gray (level 1); steps[0] is the old way, kept as a cap
    var critters = true                  // a pegasus or a dragon flies across while it is gray
    var escalate = true                  // false: gray only, never the frame, bar or dim (2026-12-25, his choice)
    var critterSecs = 10
    var flockMax = 150                   // each wave is 1…flockMax creatures (3× the first 50, his choice)
    var meow = true                      // cats say nyaa
    var resetSecs = 60.0
    var escapeMin = 10
    var escapePerHour = 1
    var notSites: [String] = []
    var notApps: Set<String> = []
    var workSites: [String] = []         // what the person marked Work wins over a built-in Not-work site
    var waste: [String: String] = [:]    // "<host>\t<title>" -> genre, judged by Claude (or by him) as not work
    var checkTitles = true
    var neverTitles: [String] = []
    var neverWords: [String] = []
    var demoUntil = 0.0
    var pauseUntil = 0.0
}

var rules = Rules()
var rulesStamp: Date? = nil

func path(_ name: String) -> String { (dataDir as NSString).appendingPathComponent(name) }

func loadRules() {
    let p = path("rules.json")
    guard let attrs = try? FileManager.default.attributesOfItem(atPath: p), let m = attrs[.modificationDate] as? Date else { return }
    if m == rulesStamp { return }
    guard let data = FileManager.default.contents(atPath: p),
          let j = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return }
    rulesStamp = m
    var r = Rules()
    r.on = j["on"] as? Bool ?? true
    if let d = j["days"] as? [Int] { r.days = Set(d) }
    r.from = j["from"] as? Int ?? r.from
    r.to = j["to"] as? Int ?? r.to
    if let s = j["steps"] as? [Int], s.count == 3 { r.steps = s }
    r.graySecs = j["graySecs"] as? Int ?? r.graySecs
    r.critters = j["critters"] as? Bool ?? r.critters
    r.escalate = j["escalate"] as? Bool ?? r.escalate
    r.critterSecs = max(5, j["critterSecs"] as? Int ?? r.critterSecs)
    r.flockMax = max(1, min(150, j["flockMax"] as? Int ?? r.flockMax))
    r.meow = j["meow"] as? Bool ?? r.meow
    r.resetSecs = (j["resetSecs"] as? NSNumber)?.doubleValue ?? r.resetSecs
    r.escapeMin = j["escapeMin"] as? Int ?? r.escapeMin
    r.escapePerHour = j["escapePerHour"] as? Int ?? r.escapePerHour
    r.notSites = (j["notSites"] as? [String] ?? []).map { $0.lowercased() }
    r.notApps = Set(j["notApps"] as? [String] ?? [])
    r.workSites = (j["workSites"] as? [String] ?? []).map { $0.lowercased() }
    r.waste = j["wasteTitles"] as? [String: String] ?? [:]
    r.checkTitles = j["checkTitles"] as? Bool ?? true
    r.neverTitles = (j["neverTitles"] as? [String] ?? []).map { $0.lowercased() }
    r.neverWords = (j["neverWords"] as? [String] ?? []).map { $0.lowercased() }
    r.demoUntil = (j["demoUntil"] as? NSNumber)?.doubleValue ?? 0
    r.pauseUntil = (j["pauseUntil"] as? NSNumber)?.doubleValue ?? 0
    rules = r
}

func matches(_ host: String, _ list: [String]) -> Bool {
    list.contains { host == $0 || host.hasSuffix("." + $0) }
}

func inHours(_ now: Date) -> Bool {
    let c = Calendar.current.dateComponents([.weekday, .hour, .minute], from: now)
    let monday0 = ((c.weekday ?? 1) + 5) % 7   // Calendar: Sunday = 1
    let m = (c.hour ?? 0) * 60 + (c.minute ?? 0)
    return rules.days.contains(monday0) && m >= rules.from && m < rules.to
}

// ---------- what is in front ----------

let BROWSERS: [String: String] = [
    "com.google.Chrome": "Google Chrome", "com.brave.Browser": "Brave Browser", "com.apple.Safari": "Safari",
    "company.thebrowser.Browser": "Arc", "com.microsoft.edgemac": "Microsoft Edge",
]
struct Tab { var host = "", title = "", privateWindow = false }
var tabCache: (bundle: String, tab: Tab, at: Date) = ("", Tab(), .distantPast)

/// The title as the server keys it: no "(3) " unread count in front, one space between words, 120 characters.
func cleanTitle(_ t: String) -> String {
    var x = t.trimmingCharacters(in: .whitespacesAndNewlines)
    if let r = x.range(of: #"^\(\d+\+?\)\s*"#, options: .regularExpression) { x.removeSubrange(r) }
    x = x.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    return String(x.prefix(120))
}

func browserTab(_ bundle: String) -> Tab {
    if tabCache.bundle == bundle && Date().timeIntervalSince(tabCache.at) < 3 { return tabCache.tab }
    guard let name = BROWSERS[bundle] else { return Tab() }
    let script = bundle == "com.apple.Safari"
        ? "tell application \"Safari\" to return \"normal\" & linefeed & (URL of front document) & linefeed & (name of front document)"
        : """
          tell application "\(name)"
            set w to front window
            set m to "unknown"
            try
              set m to mode of w
            end try
            return m & linefeed & (URL of active tab of w) & linefeed & (title of active tab of w)
          end tell
          """
    var err: NSDictionary?
    var tab = Tab()
    if let out = NSAppleScript(source: script)?.executeAndReturnError(&err).stringValue {
        let parts = out.components(separatedBy: "\n")
        if parts.count >= 2 {
            // fail closed: a title is recorded only when the browser says the window is a normal one. Safari cannot
            // tell its private windows apart, so its titles are never recorded (its site still counts).
            tab.privateWindow = parts[0] != "normal" || bundle == "com.apple.Safari"
            if let comps = URLComponents(string: parts[1]), ["http", "https"].contains(comps.scheme ?? ""), let h = comps.host?.lowercased() {
                tab.host = h.hasPrefix("www.") ? String(h.dropFirst(4)) : h
            }
            if parts.count >= 3 { tab.title = cleanTitle(parts[2...].joined(separator: " ")) }
        }
    }
    tabCache = (bundle, tab, Date())
    return tab
}

// ---------- reads: seconds per title, flushed every 30 seconds ----------

var reads: [String: (host: String, title: String, secs: Double, first: Double, last: Double)] = [:]
var readsDay = ""
var readsFlushed = Date()

func dayString(_ d: Date) -> String {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.dateFormat = "yyyy-MM-dd"
    return f.string(from: d)
}

func flushReads(force: Bool = false) {
    if reads.isEmpty || (!force && Date().timeIntervalSince(readsFlushed) < 30) { return }
    readsFlushed = Date()
    let dir = path("reads")
    try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    let file = (dir as NSString).appendingPathComponent("\(readsDay).json")
    var all = (FileManager.default.contents(atPath: file).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: [String: Any]]) ?? [:]
    for (k, r) in reads {
        var e = all[k] ?? ["s": r.host, "t": r.title, "secs": 0, "first": Int(r.first)]
        e["secs"] = ((e["secs"] as? NSNumber)?.doubleValue ?? 0) + r.secs
        e["last"] = Int(r.last)
        all[k] = e
    }
    reads.removeAll()
    if let data = try? JSONSerialization.data(withJSONObject: all) {
        let tmp = (dir as NSString).appendingPathComponent(".reads.tmp")
        FileManager.default.createFile(atPath: tmp, contents: data, attributes: [.posixPermissions: 0o600])
        _ = try? FileManager.default.replaceItemAt(URL(fileURLWithPath: file), withItemAt: URL(fileURLWithPath: tmp))
    }
}

/// Sites whose titles say private things (mail, messages, money, health, passwords, documents): never written down.
/// The full list comes from the server (rules.json neverTitles / neverWords, screen_nudge.NEVER_TITLES); this short
/// one is used on top, and alone until the first rules file is read.
let NEVER_TITLES = ["mail.google.com", "gmail.com", "outlook.live.com", "outlook.office.com", "mail.yahoo.co.jp", "mail.yahoo.com",
    "icloud.com", "proton.me", "web.whatsapp.com", "messenger.com", "web.telegram.org", "discord.com", "app.slack.com",
    "line.me", "chat.google.com", "docs.google.com", "drive.google.com", "accounts.google.com", "myaccount.google.com",
    "calendar.google.com", "wise.com", "paypal.com", "1password.com", "bitwarden.com", "claude.ai", "notion.so",
    "github.com", "dash.cloudflare.com", "mynumber.go.jp", "nenkin.go.jp"]
let NEVER_WORDS = ["bank", "card", "pay", "mail", "health", "clinic", "hospital", "pharmacy", "insurance", "password", "login", "signin"]

func titleAllowed(_ host: String) -> Bool {
    if ["localhost", "127.0.0.1"].contains(host) || host.hasSuffix(".local") || host.hasSuffix(".localhost") { return false }
    if host.range(of: #"^\d+\.\d+\.\d+\.\d+$"#, options: .regularExpression) != nil { return false }
    if matches(host, NEVER_TITLES) || matches(host, rules.neverTitles) { return false }
    return !(NEVER_WORDS + rules.neverWords).contains { host.contains($0) }
}

func addRead(_ tab: Tab, _ dt: Double, _ now: Date) {
    guard rules.checkTitles, !tab.privateWindow, !tab.host.isEmpty, !tab.title.isEmpty, titleAllowed(tab.host) else { return }
    let d = dayString(now)
    if d != readsDay { flushReads(force: true); readsDay = d }
    let k = tab.host + "\t" + tab.title
    let t = now.timeIntervalSince1970
    var r = reads[k] ?? (tab.host, tab.title, 0, t, t)
    r.secs += dt
    r.last = t
    reads[k] = r
}

func screenLocked() -> Bool {
    guard let d = CGSessionCopyCurrentDictionary() as? [String: Any] else { return false }
    return (d["CGSSessionScreenIsLocked"] as? Bool) ?? false
}

/// ("site:<host>" or "app:<bundle>", is it Not work, the genre when a wasteful title made it so, the tab)
func front() -> (String, Bool, String, Tab?) {
    guard let app = NSWorkspace.shared.frontmostApplication, let b = app.bundleIdentifier else { return ("", false, "", nil) }
    if b == Bundle.main.bundleIdentifier { return (lastKey, lastNot, lastGenre, nil) }  // our own bar was clicked: nothing changed
    if BROWSERS[b] != nil {
        let tab = browserTab(b)
        let h = tab.host
        if !h.isEmpty {
            if matches(h, rules.workSites) { return ("site:" + h, false, "", tab) }
            if matches(h, rules.notSites) { return ("site:" + h, true, "", tab) }
            if rules.checkTitles, let g = rules.waste[h + "\t" + tab.title] { return ("site:" + h, true, g, tab) }
            return ("site:" + h, false, "", tab)
        }
    }
    return ("app:" + b, rules.notApps.contains(b), "", nil)
}

// ---------- the overlay: a dark frame and a dim on every screen, clicks pass through ----------

final class Shade: NSView {
    var frameAlpha: CGFloat = 0 { didSet { needsDisplay = true } }
    var dim: CGFloat = 0 { didSet { needsDisplay = true } }
    override func draw(_ r: NSRect) {
        NSColor.clear.set()
        bounds.fill()
        if dim > 0 {
            NSColor(white: 0, alpha: dim).set()
            bounds.fill(using: .sourceOver)
        }
        if frameAlpha > 0 {
            let c = NSPoint(x: bounds.midX, y: bounds.midY)
            let radius = hypot(bounds.width, bounds.height) / 2
            let g = NSGradient(colorsAndLocations: (NSColor(white: 0, alpha: 0), 0.55), (NSColor(white: 0, alpha: 0.55 * frameAlpha), 0.85),
                               (NSColor(white: 0, alpha: 0.85 * frameAlpha), 1.0))
            g?.draw(fromCenter: c, radius: 0, toCenter: c, radius: radius, options: [])
        }
    }
}

func makeWindow(_ rect: NSRect, clicks: Bool) -> NSWindow {
    let w = NSPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    w.level = .screenSaver
    w.isOpaque = false
    w.backgroundColor = .clear
    w.hasShadow = false
    w.ignoresMouseEvents = !clicks
    w.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
    w.isReleasedWhenClosed = false
    return w
}

var shades: [NSWindow] = []
func layoutShades() {
    shades.forEach { $0.orderOut(nil) }
    shades = NSScreen.screens.map { s in
        let w = makeWindow(s.frame, clicks: false)
        w.contentView = Shade(frame: NSRect(origin: .zero, size: s.frame.size))
        return w
    }
}

// ---------- the meow: made with numbers once, no sound file ----------

/// A short "nyaa": a rising then falling tone with a little vibrato and a few overtones, as a WAV in memory.
func meowWAV(pitch: Double) -> Data {
    let rate = 44100.0, dur = 0.75
    let n = Int(rate * dur)
    var pcm = [Int16](repeating: 0, count: n)
    var phase = 0.0
    for i in 0..<n {
        let t = Double(i) / rate, p = t / dur
        // "n" → "ya" up → "a" down
        let base = p < 0.3 ? 520 + 420 * (p / 0.3) : 940 - 480 * ((p - 0.3) / 0.7)
        let f = (base + 18 * sin(2 * .pi * 6 * t)) * pitch
        phase += 2 * .pi * f / rate
        let env = min(1, t / 0.06) * (p > 0.75 ? max(0, (1 - p) / 0.25) : 1) * (p < 0.12 ? 0.35 + 0.65 * p / 0.12 : 1)
        let open = p < 0.12 ? 0.3 : 1.0  // the mouth opens after the "n": overtones come in
        var v = sin(phase) + open * (0.55 * sin(2 * phase) + 0.35 * sin(3 * phase) + 0.18 * sin(4 * phase) + 0.08 * sin(5 * phase))
        v *= env * 0.33
        pcm[i] = Int16(max(-1, min(1, v)) * 32767)
    }
    var d = Data()
    func u32(_ x: UInt32) { var v = x.littleEndian; d.append(Data(bytes: &v, count: 4)) }
    func u16(_ x: UInt16) { var v = x.littleEndian; d.append(Data(bytes: &v, count: 2)) }
    d.append("RIFF".data(using: .ascii)!); u32(UInt32(36 + n * 2)); d.append("WAVE".data(using: .ascii)!)
    d.append("fmt ".data(using: .ascii)!); u32(16); u16(1); u16(1); u32(44100); u32(88200); u16(2); u16(16)
    d.append("data".data(using: .ascii)!); u32(UInt32(n * 2))
    pcm.withUnsafeBufferPointer { d.append(Data(buffer: $0)) }
    return d
}
let meows: [Data] = [0.8, 0.95, 1.1, 1.3].map { meowWAV(pitch: $0) }
var playing: [NSSound] = []
func meow() {
    guard rules.meow, let s = NSSound(data: meows.randomElement()!) else { return }
    s.volume = 0.6
    playing = playing.filter { $0.isPlaying }
    playing.append(s)
    s.play()
}

// ---------- the critters: pegasus, winged zebra, dragon, winged cats, sushi cats; clicks pass through ----------

struct Kind { let body: String; let hat: String; let dragon: Bool; let cat: Bool }
let KINDS: [(Kind, Int)] = [   // (kind, weight): mostly cats
    (Kind(body: "🦄", hat: "", dragon: false, cat: false), 2),
    (Kind(body: "🦓", hat: "", dragon: false, cat: false), 2),
    (Kind(body: "🐉", hat: "", dragon: true, cat: false), 1),
    (Kind(body: "🐲", hat: "", dragon: true, cat: false), 1),
    (Kind(body: "🐈", hat: "", dragon: false, cat: true), 4),
    (Kind(body: "🐱", hat: "", dragon: false, cat: true), 3),
    (Kind(body: "🐈‍⬛", hat: "", dragon: false, cat: true), 3),
    (Kind(body: "🐱", hat: "🍣", dragon: false, cat: true), 3),
    (Kind(body: "🐈", hat: "🍣", dragon: false, cat: true), 2),
]
func pickKind() -> Kind {
    var r = Int.random(in: 0..<KINDS.reduce(0) { $0 + $1.1 })
    for (k, w) in KINDS { if r < w { return k }; r -= w }
    return KINDS[0].0
}

// ---------- the critters, light version (2026-12-25): one clear window per screen, Core Animation moves everything ----------
// Before, every creature had its own window redrawn by the CPU 30 times a second; 150 of them made the whole Mac
// stutter. Now each emoji is drawn once into a picture, each creature is a few layers, and the GPU flies and flaps
// them. The app's own code runs only when a wave starts and when it is cleaned up.

var emojiCache: [String: CGImage] = [:]
/// An emoji drawn once at 160 pt (2× pixels); layers only scale it.
func emojiImage(_ s: String) -> CGImage? {
    if let c = emojiCache[s] { return c }
    let a = NSAttributedString(string: s, attributes: [.font: NSFont.systemFont(ofSize: 160)])
    let sz = a.size()
    let w = Int(ceil(sz.width * 2)), h = Int(ceil(sz.height * 2))
    guard w > 0, h > 0, let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
    ctx.scaleBy(x: 2, y: 2)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(cgContext: ctx, flipped: false)
    a.draw(at: .zero)
    NSGraphicsContext.restoreGraphicsState()
    let img = ctx.makeImage()
    emojiCache[s] = img
    return img
}

struct Sky { let frame: NSRect; let window: NSWindow; let root: CALayer }
var skies: [Sky] = []
var flying = 0
func layoutSkies() {
    skies.forEach { $0.window.orderOut(nil) }
    skies = NSScreen.screens.map { s in
        let w = makeWindow(s.frame, clicks: false)
        let v = NSView(frame: NSRect(origin: .zero, size: s.frame.size))
        v.wantsLayer = true
        let root = CALayer()
        root.frame = v.bounds
        root.opacity = 0.92
        v.layer = root
        w.contentView = v
        return Sky(frame: s.frame, window: w, root: root)
    }
    flying = 0
}

func imageLayer(_ s: String, _ size: CGFloat, _ scale: CGFloat) -> CALayer {
    let l = CALayer()
    l.contents = emojiImage(s)
    l.contentsGravity = .resizeAspect
    l.contentsScale = scale
    l.bounds = CGRect(x: 0, y: 0, width: size * 1.25, height: size * 1.25)
    return l
}

/// One creature: layers plus animations handed to the GPU, then removed when the flight ends.
func launch(_ k: Kind, in sky: Sky, scale sc: CGFloat, delay: Double) {
    let s = sky.frame.size
    let dragon = k.dragon
    let size = min(s.width, s.height) * (dragon ? 0.34 : 0.28) * sc
    let box = size * (dragon ? 3.6 : 2.4)
    let px = sky.window.backingScaleFactor
    let duration = dragon ? 7.0 : Double.random(in: 3.5...6)
    let fromRight = Bool.random()

    let holder = CALayer()                 // moves along the path
    holder.bounds = CGRect(x: 0, y: 0, width: box, height: box)
    let flip = CALayer()                   // the emoji look left; mirror when flying to the right
    flip.frame = holder.bounds
    if !fromRight { flip.transform = CATransform3DMakeScale(-1, 1, 1) }
    holder.addSublayer(flip)
    let c = CGPoint(x: box / 2, y: box / 2)

    let flapSpeed = dragon ? 7.0 : Double.random(in: 9...14)
    for side in [-1.0, 1.0] as [CGFloat] {
        let w = imageLayer("🪽", size * 0.75, px)
        w.anchorPoint = CGPoint(x: 0.1, y: 0.25)
        w.position = CGPoint(x: c.x + side * size * 0.08, y: c.y + size * 0.18)
        w.transform = CATransform3DMakeScale(side, 1, 1)
        let flap = CABasicAnimation(keyPath: "transform.rotation.z")
        flap.fromValue = -0.5 * side
        flap.toValue = 0.5 * side
        flap.duration = .pi / flapSpeed
        flap.autoreverses = true
        flap.repeatCount = .infinity
        w.add(flap, forKey: "flap")
        if dragon {  // the wings open wide in the middle of the flight
            let spread = CAKeyframeAnimation(keyPath: "transform.scale.y")
            spread.values = [1, 1, 1.9, 1.9, 1, 1]
            spread.keyTimes = [0, 0.314, 0.371, 0.629, 0.686, 1]
            spread.duration = duration
            spread.beginTime = CACurrentMediaTime() + delay
            w.add(spread, forKey: "spread")
        }
        flip.addSublayer(w)
    }
    let body = imageLayer(k.body, size, px)
    body.position = c
    flip.addSublayer(body)
    if !k.hat.isEmpty {
        let h = imageLayer(k.hat, size * 0.55, px)
        h.position = CGPoint(x: c.x, y: c.y + size * 0.55)
        flip.addSublayer(h)
    }

    // the path: in from one side, out the other, bobbing; a dragon stops in the middle
    let y0 = s.height * CGFloat.random(in: 0.1...0.85), y1 = s.height * CGFloat.random(in: 0.1...0.85)
    let x0 = fromRight ? s.width + box / 2 : -box / 2, x1 = fromRight ? -box / 2 : s.width + box / 2
    let wobble = Double.random(in: 2...4)
    var pts: [NSValue] = [], times: [NSNumber] = []
    let steps = 24
    for i in 0...steps {
        let f = Double(i) / Double(steps) * duration
        var p: CGFloat
        if dragon { p = f < 2.2 ? CGFloat(f / 2.2) * 0.5 : f < 4.8 ? 0.5 : 0.5 + CGFloat((f - 4.8) / 2.2) * 0.5 }
        else { p = CGFloat(f / duration) }
        let bob = CGFloat(sin(f * wobble)) * s.height * 0.04
        pts.append(NSValue(point: NSPoint(x: x0 + (x1 - x0) * p, y: y0 + (y1 - y0) * p + bob)))
        times.append(NSNumber(value: Double(i) / Double(steps)))
    }
    let move = CAKeyframeAnimation(keyPath: "position")
    move.values = pts
    move.keyTimes = times
    move.calculationMode = .cubic
    move.duration = duration
    move.beginTime = CACurrentMediaTime() + delay
    move.fillMode = .both
    move.isRemovedOnCompletion = false

    CATransaction.begin()
    CATransaction.setDisableActions(true)
    holder.position = CGPoint(x: x0, y: -box * 2)   // off screen until its turn
    holder.add(move, forKey: "move")
    sky.root.addSublayer(holder)
    CATransaction.commit()
    flying += 1
    if !sky.window.isVisible { sky.window.orderFrontRegardless() }
    DispatchQueue.main.asyncAfter(deadline: .now() + delay + duration + 0.1) {
        holder.removeFromSuperlayer()
        flying -= 1
        if flying <= 0 { flying = 0; skies.forEach { $0.window.orderOut(nil) } }
    }
}

var lastCritter = 0.0
/// One wave: 1…flockMax creatures (random), spread over every screen and over a few seconds. A few cats meow.
func sendCritters(_ count: Int? = nil) {
    if skies.count != NSScreen.screens.count { layoutSkies() }
    guard !skies.isEmpty else { return }
    let n = count ?? Int.random(in: 1...max(1, rules.flockMax))
    let scale: CGFloat = n <= 3 ? 1 : n <= 10 ? 0.7 : n <= 25 ? 0.5 : n <= 60 ? 0.38 : 0.3
    var meowed = 0
    for i in 0..<n {
        let k = pickKind()
        let delay = i == 0 ? 0 : Double.random(in: 0...min(4, 0.4 + Double(n) * 0.05))
        launch(k, in: skies.randomElement()!, scale: scale * CGFloat.random(in: 0.75...1.15), delay: delay)
        if k.cat && meowed < 3 {   // 150 meows at once is noise: three at most, a beat apart
            meowed += 1
            DispatchQueue.main.asyncAfter(deadline: .now() + delay + 0.3) { meow() }
        }
    }
}
/// While it is gray: one wave every critterSecs, the first one right when the gray comes.
func critterTick(_ level: Int, _ now: Double) {
    guard level >= 1, rules.critters else { lastCritter = 0; return }
    if lastCritter == 0 { lastCritter = now - Double(rules.critterSecs) + 1.5 }
    if now - lastCritter >= Double(rules.critterSecs) && flying < 400 {
        lastCritter = now
        sendCritters()
    }
}

// ---------- the bar ----------

final class Bar: NSObject {
    let window: NSWindow
    let label = NSTextField(labelWithString: "")
    let back = NSButton(title: "Back to work", target: nil, action: nil)
    let pause = NSButton(title: "I need 10 min", target: nil, action: nil)

    override init() {
        window = makeWindow(NSRect(x: 0, y: 0, width: 640, height: 52), clicks: true)
        super.init()
        let v = NSView(frame: window.contentView!.bounds)
        v.wantsLayer = true
        v.layer?.backgroundColor = NSColor(red: 0.11, green: 0.114, blue: 0.13, alpha: 0.97).cgColor  // Desk's --bg
        v.layer?.cornerRadius = 12
        v.layer?.borderWidth = 1
        v.layer?.borderColor = NSColor(white: 1, alpha: 0.15).cgColor
        v.autoresizingMask = [.width, .height]
        window.contentView = v
        label.font = .systemFont(ofSize: 16, weight: .bold)
        label.textColor = NSColor(red: 0.95, green: 0.95, blue: 0.957, alpha: 1)
        label.lineBreakMode = .byTruncatingTail
        back.bezelStyle = .rounded
        back.keyEquivalent = "\r"
        back.target = self
        back.action = #selector(goBack)
        pause.bezelStyle = .rounded
        pause.target = self
        pause.action = #selector(takeBreak)
        let row = NSStackView(views: [label, pause, back])
        row.orientation = .horizontal
        row.spacing = 8
        row.edgeInsets = NSEdgeInsets(top: 8, left: 16, bottom: 8, right: 8)
        row.frame = v.bounds
        row.autoresizingMask = [.width, .height]
        label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        v.addSubview(row)
    }

    func show(_ text: String, canPause: Bool) {
        label.stringValue = text
        pause.title = canPause ? "I need \(rules.escapeMin) min" : "Break used this hour"
        pause.isEnabled = canPause
        if let s = NSScreen.main {
            let f = s.visibleFrame
            window.setFrameOrigin(NSPoint(x: f.midX - window.frame.width / 2, y: f.maxY - window.frame.height - 16))
        }
        if !window.isVisible { window.orderFrontRegardless() }
    }

    func hide() { if window.isVisible { window.orderOut(nil) } }

    @objc func goBack() {
        NSWorkspace.shared.frontmostApplication?.hide()
        state.notSecs = 0
        hide()
    }

    @objc func takeBreak() {
        let now = Date().timeIntervalSince1970
        state.escapes = state.escapes.filter { now - $0 < 3600 }
        guard state.escapes.count < rules.escapePerHour else { return }
        state.escapes.append(now)
        state.escapeUntil = now + Double(rules.escapeMin * 60)
        writeStatus(force: true)
    }
}

// ---------- the run ----------

struct State {
    var notSecs = 0.0, awaySecs = 0.0
    var level = 0, shown = 0, peak = 0
    var runStart = 0.0, key = "", genre = ""
    var escapeUntil = 0.0
    var escapes: [Double] = []
    var grayOurs = false
}
var state = State()
var lastKey = "", lastNot = false, lastGenre = ""
var lastTick = Date()
var lastStatus = Date.distantPast
let bar = Bar()

func readStatus() {
    guard let data = FileManager.default.contents(atPath: path("status.json")),
          let j = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return }
    state.escapeUntil = (j["escapeUntil"] as? NSNumber)?.doubleValue ?? 0
    state.escapes = (j["escapes"] as? [NSNumber] ?? []).map { $0.doubleValue }
    if (j["grayOurs"] as? Bool) == true { setGray(false) }  // left on by a crash: give the colour back
}

func writeStatus(force: Bool = false) {
    if !force && Date().timeIntervalSince(lastStatus) < 5 { return }
    lastStatus = Date()
    let j: [String: Any] = ["at": Date().timeIntervalSince1970, "version": VERSION, "pid": getpid(), "level": state.shown,
                            "notSecs": Int(state.notSecs), "key": lastNot ? lastKey : "", "escapeUntil": state.escapeUntil,
                            "escapes": state.escapes, "grayOurs": state.grayOurs, "grayOK": uaSet != nil, "grayNow": grayIsOn()]
    if let data = try? JSONSerialization.data(withJSONObject: j) {
        let tmp = path(".status.tmp")
        FileManager.default.createFile(atPath: tmp, contents: data, attributes: [.posixPermissions: 0o600])
        _ = try? FileManager.default.replaceItemAt(URL(fileURLWithPath: path("status.json")), withItemAt: URL(fileURLWithPath: tmp))
    }
}

func logRun(end: Double) {
    guard state.peak > 0 else { return }
    let j: [String: Any] = ["start": Int(state.runStart), "end": Int(end), "key": state.key, "genre": state.genre, "peak": state.peak,
                            "secs": Int(state.notSecs)]
    guard let data = try? JSONSerialization.data(withJSONObject: j), let line = String(data: data, encoding: .utf8) else { return }
    let p = path("events.jsonl")
    if !FileManager.default.fileExists(atPath: p) { FileManager.default.createFile(atPath: p, contents: nil, attributes: [.posixPermissions: 0o600]) }
    if let h = FileHandle(forWritingAtPath: p) {
        h.seekToEndOfFile()
        h.write((line + "\n").data(using: .utf8)!)
        h.closeFile()
    }
}

func endRun(_ now: Double) {
    logRun(end: now)
    state.notSecs = 0
    state.peak = 0
    state.key = ""
    state.genre = ""
}

func apply(_ level: Int, text: String) {
    // grayscale: only switch it off when this app switched it on (a person may use the filter on purpose)
    if level >= 1 && !state.grayOurs && !grayIsOn() {
        setGray(true)
        state.grayOurs = true
    } else if level == 0 && state.grayOurs {
        setGray(false)
        state.grayOurs = false
    }
    let frameA: CGFloat = level >= 2 ? 1 : 0
    let dimA: CGFloat = level >= 3 ? 0.4 : 0
    for w in shades {
        guard let v = w.contentView as? Shade else { continue }
        if v.frameAlpha != frameA || v.dim != dimA {
            v.frameAlpha = frameA
            v.dim = dimA
        }
        if level >= 2 { if !w.isVisible { w.orderFrontRegardless() } } else if w.isVisible { w.orderOut(nil) }
    }
    if level >= 2 {
        let now = Date().timeIntervalSince1970
        let can = state.escapes.filter { now - $0 < 3600 }.count < rules.escapePerHour
        bar.show(text, canPause: can)
    } else {
        bar.hide()
    }
    state.shown = level
}

func shortName(_ key: String) -> String {
    if key.hasPrefix("site:") { return String(key.dropFirst(5)) }
    let b = String(key.dropFirst(4))
    return NSRunningApplication.runningApplications(withBundleIdentifier: b).first?.localizedName ?? b
}

func tick() {
    loadRules()
    let nowD = Date()
    let now = nowD.timeIntervalSince1970
    let dt = min(5, nowD.timeIntervalSince(lastTick))  // a sleep in between does not count as time on a site
    lastTick = nowD

    if now < rules.demoUntil {  // "Try it" on the Desk: each level for 5 seconds
        let left = rules.demoUntil - now
        let lvl = left > 10 ? 1 : left > 5 ? 2 : 3
        apply(lvl, text: "Test. Gone in \(Int(left)) s.")
        if rules.critters && flying == 0 && left > 13 { sendCritters(rules.flockMax) }
        writeStatus()
        return
    }
    let active = rules.on && now >= rules.pauseUntil && now >= state.escapeUntil && inHours(nowD) && !screenLocked()
    if !active {
        flushReads(force: true)
        if state.notSecs > 0 { endRun(now) }
        if state.shown != 0 { apply(0, text: "") }
        critterTick(0, now)
        writeStatus()
        return
    }
    let (key, isNot, genre, tab) = front()
    lastKey = key
    lastNot = isNot
    lastGenre = genre
    if let tab = tab { addRead(tab, dt, nowD) }
    flushReads()
    if isNot {
        if state.notSecs == 0 { state.runStart = now }
        state.notSecs += dt
        state.awaySecs = 0
        state.key = key
        if !genre.isEmpty { state.genre = genre }
    } else if state.notSecs > 0 {
        state.awaySecs += dt
        if state.awaySecs >= rules.resetSecs { endRun(now) }
    }
    let m = state.notSecs / 60
    let grayAt = min(Double(rules.graySecs), Double(rules.steps[0]) * 60)
    var level = m >= Double(rules.steps[2]) ? 3 : m >= Double(rules.steps[1]) ? 2 : state.notSecs > 0 && state.notSecs >= grayAt ? 1 : 0
    if !rules.escalate { level = min(level, 1) }
    state.peak = max(state.peak, level)
    // the colour comes back two seconds after leaving; the run itself is kept for resetSecs
    let show = isNot || state.awaySecs < 2 ? level : 0
    let what = state.genre.isEmpty ? shortName(state.key) : "\(state.genre) (\(shortName(state.key)))"
    apply(show, text: "\(Int(m)) min on \(what)")
    critterTick(show, now)
    writeStatus()
}

// ---------- start ----------

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
readStatus()
layoutShades()
NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { _ in
    layoutShades()
    layoutSkies()
}
for sig in [SIGTERM, SIGINT, SIGHUP] {
    signal(sig, SIG_IGN)
    let src = DispatchSource.makeSignalSource(signal: sig, queue: .main)
    src.setEventHandler {
        if state.grayOurs { setGray(false); state.grayOurs = false }
        flushReads(force: true)
        endRun(Date().timeIntervalSince1970)
        writeStatus(force: true)
        exit(0)
    }
    src.resume()
    _ = Unmanaged.passRetained(src)
}
Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in tick() }
tick()
app.run()
