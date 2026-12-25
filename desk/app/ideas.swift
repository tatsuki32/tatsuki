// Idea Ears — the 💡 in the menu bar. Press it (or ⌃⌥I) to listen for an hour; the ideas heard come back here.
// Talks only to the Desk server on this Mac (desk/ideaears.py): GET /api/ideaears/menu every 5 seconds,
// POST toggle / extend / settings / ideas/<id>/build|talk. The microphone is not used by this app: the Desk server
// records through TatsukiMeetWatch, which already has the permission. The global key is Carbon's RegisterEventHotKey,
// which needs no Accessibility permission. Notifications ("Mocks ready") come from here so a click opens that idea in the
// Desk (tatsukidesk://go/heard/<id>); macOS asks once to allow them. Built and started at login by desk/ideas-setup.sh.
import Carbon
import Cocoa

let port = ProcessInfo.processInfo.environment["DESK_PORT"] ?? "4747"
let base = "http://127.0.0.1:\(port)/api/ideaears"

let session: URLSession = {
    let c = URLSessionConfiguration.ephemeral
    c.connectionProxyDictionary = [:]   // FocusBlock may point the system proxy at itself
    c.timeoutIntervalForRequest = 8
    return URLSession(configuration: c)
}()

struct Idea { let id: String; let title: String; let status: String; let recommend: String }

func cut(_ s: String, _ n: Int) -> String {
    let t = s.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "\n", with: " ")
    return t.count > n ? String(t.prefix(n)) + "…" : t
}

let recName = ["build": "Build?", "use": "use existing", "park": "park a week", "skip": "skip"]

final class Ears: NSObject, NSApplicationDelegate, NSMenuDelegate {
    var item: NSStatusItem!
    var hotKey: EventHotKeyRef?
    var listening = false
    var left = 0
    var found = 0
    var waiting = 0
    var working = 0
    var meetings = true
    var night = false
    var deskOff = false
    var ideas: [Idea] = []

    func applicationDidFinishLaunching(_ n: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        let menu = NSMenu(); menu.delegate = self; menu.autoenablesItems = false
        item.menu = menu
        draw()
        fetch()
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { _ in self.fetch() }
        Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in
            if self.listening && self.left > 0 { self.left -= 1; self.draw() }
        }
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { _ in self.fetch() }
        registerHotKey()
        if CommandLine.arguments.contains("--pop") {   // try the card: TatsukiIdeas --pop
            Pop(title: "💡 Mocks ready: test", body: "3 screens drawn · Claude says: Build. Open to see them and press Build.", hash: "heard/test", ears: self).show()
        }
    }

    /// the Desk's notices: each pops up top right with a sound, then the Desk is told it was shown
    func show(_ notices: [[String: Any]]) {
        var keys: [String] = []
        for n in notices {
            guard let key = n["key"] as? String else { continue }
            Pop(title: n["title"] as? String ?? "Idea Ears", body: n["body"] as? String ?? "",
                hash: n["hash"] as? String ?? "heard", ears: self).show()
            keys.append(key)
        }
        if !keys.isEmpty { post("/noticed", ["keys": keys]) }
    }

    func registerHotKey() {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, _, data in
            guard let data = data else { return noErr }
            let this = Unmanaged<Ears>.fromOpaque(data).takeUnretainedValue()
            DispatchQueue.main.async { this.toggle() }
            return noErr
        }, 1, &spec, me, nil)
        let id = EventHotKeyID(signature: OSType(0x49444541), id: 1)  // 'IDEA'
        RegisterEventHotKey(UInt32(kVK_ANSI_I), UInt32(controlKey | optionKey), id, GetApplicationEventTarget(), 0, &hotKey)
    }

    func fetch() {
        session.dataTask(with: URL(string: base + "/menu")!) { data, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
            let o = ok ? (data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) : nil
            DispatchQueue.main.async {
                if let o = o { self.read(o); self.deskOff = false; self.show(o["notices"] as? [[String: Any]] ?? []) } else { self.deskOff = true }
                self.draw()
            }
        }.resume()
    }

    func read(_ o: [String: Any]) {
        let L = o["listening"] as? [String: Any]
        listening = L != nil
        left = (L?["left"] as? NSNumber)?.intValue ?? 0
        found = (L?["found"] as? NSNumber)?.intValue ?? 0
        waiting = (o["waiting"] as? NSNumber)?.intValue ?? 0
        working = (o["working"] as? NSNumber)?.intValue ?? 0
        meetings = o["meetings"] as? Bool ?? true
        night = o["night"] as? Bool ?? false
        ideas = (o["ideas"] as? [[String: Any]] ?? []).map {
            Idea(id: $0["id"] as? String ?? "", title: $0["title"] as? String ?? "", status: $0["status"] as? String ?? "",
                 recommend: $0["recommend"] as? String ?? "")
        }
    }

    func draw() {
        guard let b = item.button else { return }
        var s = "💡"
        if listening { s += " " + String(format: "%d:%02d", left / 60, left % 60) }
        if waiting > 0 { s += " · \(waiting)" }
        b.title = s
        b.toolTip = deskOff ? "Idea Ears: the Desk is not running" : (listening ? "Listening" : "Press to listen for an hour (⌃⌥I)")
        b.appearsDisabled = deskOff
    }

    func post(_ path: String, _ body: [String: Any] = [:], then: ((Bool, String) -> Void)? = nil) {
        var r = URLRequest(url: URL(string: base + path)!)
        r.httpMethod = path == "/settings" ? "PUT" : "POST"
        r.timeoutInterval = 8
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try? JSONSerialization.data(withJSONObject: body)
        session.dataTask(with: r) { data, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
            let msg = (data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any])?["error"] as? String ?? ""
            DispatchQueue.main.async { then?(ok, msg); self.fetch() }
        }.resume()
    }

    func say(_ text: String) {
        let a = NSAlert(); a.messageText = "Idea Ears"; a.informativeText = text
        NSApp.activate(ignoringOtherApps: true)
        a.runModal()
    }

    @objc func toggle() {
        post("/toggle") { ok, msg in if !ok && !msg.isEmpty { self.say(msg) } }
    }
    @objc func extend() { post("/extend", ["minutes": 60]) }
    @objc func flipMeetings() { post("/settings", ["meetings": !meetings]) }
    @objc func build(_ s: NSMenuItem) {
        guard let id = s.representedObject as? String else { return }
        post("/ideas/\(id)/build") { ok, msg in if !ok { self.say(msg.isEmpty ? "Could not start." : msg) } }
    }
    @objc func talk(_ s: NSMenuItem) {
        guard let id = s.representedObject as? String else { return }
        post("/ideas/\(id)/talk")
    }
    @objc func openDesk(_ s: NSMenuItem) {
        let hash = s.representedObject as? String ?? "heard"
        var c = URLComponents(); c.scheme = "tatsukidesk"; c.host = "go"; c.path = "/" + hash
        if let url = c.url, NSWorkspace.shared.urlForApplication(toOpen: url) != nil {
            NSWorkspace.shared.open(url)
        } else if let u = URL(string: "http://localhost:\(port)/#\(hash)") {
            NSWorkspace.shared.open(u)
        }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        func add(_ t: String, _ sel: Selector?, _ obj: Any? = nil, on: Bool = true) {
            let m = NSMenuItem(title: t, action: sel, keyEquivalent: "")
            m.target = self; m.representedObject = obj; m.isEnabled = on && sel != nil
            menu.addItem(m)
        }
        if deskOff {
            add("The Desk is not running", nil)
        } else if listening {
            add(String(format: "● Listening · %d min left · %d idea%@", (left + 59) / 60, found, found == 1 ? "" : "s"), nil)
            add("Stop listening", #selector(toggle))
            add("+1 hour", #selector(extend))
        } else {
            add(night ? "Off at night (21:30–4:30)" : "Listen for an hour   ⌃⌥I", night ? nil : #selector(toggle))
        }
        menu.addItem(.separator())
        if working > 0 { add("Researching \(working) idea\(working == 1 ? "" : "s")…", nil) }
        let shown = ideas.filter { ["ready", "seen", "building"].contains($0.status) }
        if shown.isEmpty && working == 0 { add("No ideas waiting", nil) }
        for x in shown.prefix(6) {
            let head = NSMenuItem(title: cut(x.title, 40) + (x.status == "building" ? " · building" : " · " + (recName[x.recommend] ?? "")),
                                  action: nil, keyEquivalent: "")
            let sub = NSMenu()
            let open = NSMenuItem(title: "Open in Desk (mocks and spec)", action: #selector(openDesk(_:)), keyEquivalent: "")
            open.target = self; open.representedObject = "heard/" + x.id; sub.addItem(open)
            if x.status == "building" {
                let t = NSMenuItem(title: "Open talk", action: #selector(talk(_:)), keyEquivalent: "")
                t.target = self; t.representedObject = x.id; sub.addItem(t)
            } else {
                let b = NSMenuItem(title: "Build", action: #selector(build(_:)), keyEquivalent: "")
                b.target = self; b.representedObject = x.id; sub.addItem(b)
            }
            head.submenu = sub
            menu.addItem(head)
        }
        add("Open all ideas in Desk", #selector(openDesk(_:)), "heard")
        menu.addItem(.separator())
        let m = NSMenuItem(title: "Meetings: listen automatically", action: #selector(flipMeetings), keyEquivalent: "")
        m.target = self; m.state = meetings ? .on : .off
        menu.addItem(m)
        let q = NSMenuItem(title: "Quit Idea Ears", action: #selector(quit), keyEquivalent: "")
        q.target = self
        menu.addItem(q)
    }

    @objc func quit() { NSApp.terminate(nil) }
}

// ---------- our own pop-up (top right, with a sound, gone after 20 s) ----------
// macOS notifications pile up silently in the Notification Center (or are not allowed at all), so the 💡 app draws its own
// card: it floats over every app and every desktop, plays a sound, and offers the choice right there. It does not take
// the keyboard from the app he is in. Hovering stops the 20-second clock.

final class PopView: NSView {
    var onHover: ((Bool) -> Void)?
    override func updateTrackingAreas() {
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: bounds, options: [.mouseEnteredAndExited, .activeAlways], owner: self))
    }
    override func mouseEntered(with e: NSEvent) { onHover?(true) }
    override func mouseExited(with e: NSEvent) { onHover?(false) }
}

final class Pop: NSObject {
    static var open: [Pop] = []
    let panel: NSPanel
    let bar = NSView()
    var left = 20.0, hover = false, timer: Timer?
    let target: String, idea: String?
    weak var ears: Ears?

    init(title: String, body: String, hash: String, ears: Ears) {
        self.target = hash; self.ears = ears
        idea = hash.hasPrefix("heard/") ? String(hash.dropFirst(6)) : nil
        let w: CGFloat = 400, h: CGFloat = 156
        panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: w, height: h), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        super.init()
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.isOpaque = false; panel.backgroundColor = .clear; panel.hasShadow = true
        let v = PopView(frame: NSRect(x: 0, y: 0, width: w, height: h))
        v.wantsLayer = true
        v.layer?.backgroundColor = NSColor(red: 0.149, green: 0.157, blue: 0.176, alpha: 1).cgColor   // Desk --surface
        v.layer?.cornerRadius = 12
        v.layer?.borderWidth = 1; v.layer?.borderColor = NSColor(red: 0.886, green: 0.722, blue: 0.4, alpha: 0.6).cgColor   // gold
        v.onHover = { [weak self] on in self?.hover = on }
        panel.contentView = v
        let t = NSTextField(labelWithString: title)
        t.font = .boldSystemFont(ofSize: 14); t.textColor = NSColor(white: 0.95, alpha: 1)
        t.lineBreakMode = .byTruncatingTail; t.frame = NSRect(x: 16, y: h - 36, width: w - 48, height: 20)
        let b = NSTextField(wrappingLabelWithString: body)
        b.font = .systemFont(ofSize: 12); b.textColor = NSColor(white: 0.78, alpha: 1)
        b.frame = NSRect(x: 16, y: 56, width: w - 32, height: 50); b.maximumNumberOfLines = 3
        let x = NSButton(title: "×", target: self, action: #selector(close))
        x.isBordered = false; x.font = .systemFont(ofSize: 16); x.contentTintColor = NSColor(white: 0.6, alpha: 1)
        x.frame = NSRect(x: w - 32, y: h - 36, width: 24, height: 24)
        [t, b, x].forEach(v.addSubview)
        var bx: CGFloat = 16
        func button(_ s: String, _ sel: Selector, main: Bool) {
            let gold = NSColor(red: 0.886, green: 0.722, blue: 0.4, alpha: 1)
            let k = NSButton(title: "", target: self, action: sel)
            k.isBordered = false; k.wantsLayer = true
            k.attributedTitle = NSAttributedString(string: s, attributes: [
                .font: main ? NSFont.boldSystemFont(ofSize: 13) : NSFont.systemFont(ofSize: 13),
                .foregroundColor: main ? NSColor(red: 0.10, green: 0.08, blue: 0.03, alpha: 1) : NSColor(white: 0.95, alpha: 1)])
            k.layer?.cornerRadius = 8
            k.layer?.backgroundColor = main ? gold.cgColor : NSColor.clear.cgColor
            k.layer?.borderWidth = 1
            k.layer?.borderColor = main ? gold.cgColor : NSColor(red: 0.30, green: 0.31, blue: 0.35, alpha: 1).cgColor
            let tw = (s as NSString).size(withAttributes: [.font: NSFont.boldSystemFont(ofSize: 13)]).width
            k.frame = NSRect(x: bx, y: 14, width: tw + 32, height: 32); bx += k.frame.width + 8
            v.addSubview(k)
        }
        button("Open", #selector(openIt), main: true)
        if idea != nil { button("Build", #selector(buildIt), main: false) }
        button("Later", #selector(laterIt), main: false)
        if idea != nil { button("Not doing", #selector(skipIt), main: false) }
        bar.wantsLayer = true; bar.layer?.backgroundColor = NSColor(red: 0.886, green: 0.722, blue: 0.4, alpha: 0.8).cgColor
        bar.frame = NSRect(x: 12, y: 4, width: w - 24, height: 2); v.addSubview(bar)
    }

    func show() {
        Pop.open.append(self)
        Pop.layout()
        panel.alphaValue = 0
        panel.orderFrontRegardless()
        NSAnimationContext.runAnimationGroup { $0.duration = 0.2; panel.animator().alphaValue = 1 }
        (NSSound(named: "Glass") ?? NSSound(named: "Ping"))?.play()
        timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
            guard let s = self else { return }
            if s.hover { return }
            s.left -= 0.1
            s.bar.frame.size.width = max(0, (s.panel.frame.width - 24) * CGFloat(s.left / 20))
            if s.left <= 0 { s.close() }
        }
    }

    static func layout() {
        guard let sc = NSScreen.main?.visibleFrame else { return }
        var y = sc.maxY - 12
        for p in open {
            y -= p.panel.frame.height
            p.panel.setFrameOrigin(NSPoint(x: sc.maxX - p.panel.frame.width - 12, y: y))
            y -= 10
        }
    }

    @objc func close() {
        timer?.invalidate(); timer = nil
        panel.orderOut(nil)
        Pop.open.removeAll { $0 === self }
        Pop.layout()
    }
    @objc func openIt() {
        let m = NSMenuItem(); m.representedObject = target
        ears?.openDesk(m); close()
    }
    @objc func laterIt() {
        if let id = idea { ears?.post("/ideas/\(id)/later") }
        close()
    }
    @objc func skipIt() {
        if let id = idea { ears?.post("/ideas/\(id)/skip") }
        close()
    }
    @objc func buildIt() {
        let m = NSMenuItem(); m.representedObject = idea
        ears?.build(m); close()
    }
}

let app = NSApplication.shared
let delegate = Ears()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
