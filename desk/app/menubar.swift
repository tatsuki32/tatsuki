// Menu Bar Next — the next event and the next task in the Mac's menu bar, with the minutes left.
// Reads GET http://127.0.0.1:4747/api/menubar once a minute (desk/menubar.py) and nothing else; sends nothing anywhere.
// The line switches between the next event and the next task every 10 seconds. Clicking opens today's list;
// a row opens that screen in Tatsuki's Desk. Built and started at login by desk/menubar-setup.sh.
import Cocoa

let port = ProcessInfo.processInfo.environment["DESK_PORT"] ?? "4747"
let apiURL = URL(string: "http://127.0.0.1:\(port)/api/menubar")!
// characters of a title in the menu bar, longest first. When the line does not fit beside the front app's menus,
// macOS hides it, so it steps down to a shorter form (0 = only the time) and tries a longer one again later.
let titleSteps = [20, 12, 6, 0]
let menuTitleMax = 48      // characters of a title in the list
let flipSeconds = 10.0
let fetchSeconds = 60.0

// no proxy: while websites are blocked the system proxy points at FocusBlock itself
let session: URLSession = {
    let c = URLSessionConfiguration.ephemeral
    c.connectionProxyDictionary = [:]
    c.timeoutIntervalForRequest = 5
    return URLSession(configuration: c)
}()

struct Event { let id: String; let title: String; let start: Double; let end: Double; let allDay: Bool }
struct Task { let id: String; let title: String; let due: Double?; let doing: Bool }

func cut(_ s: String, _ n: Int) -> String {
    let t = s.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "\n", with: " ")
    return t.count > n ? String(t.prefix(n)) + "…" : t
}

/// 45m, 4h 0m — whole minutes, rounded up so "in 1m" shows until it starts
func span(_ ms: Double) -> String {
    let m = Int((max(0, ms) / 60000).rounded(.up))
    return m < 60 ? "\(m)m" : "\(m / 60)h \(m % 60)m"
}

let hcmc = TimeZone(secondsFromGMT: 7 * 3600)!
func hcmcDay(_ ms: Double) -> String {
    let f = DateFormatter(); f.timeZone = hcmc; f.dateFormat = "yyyy-MM-dd"
    return f.string(from: Date(timeIntervalSince1970: ms / 1000))
}
/// a date-only due is kept at noon Ho Chi Minh time; that one has no clock time to count to
func hasClockTime(_ ms: Double) -> Bool {
    var c = Calendar(identifier: .gregorian); c.timeZone = hcmc
    let d = c.dateComponents([.hour, .minute], from: Date(timeIntervalSince1970: ms / 1000))
    return !(d.hour == 12 && d.minute == 0)
}
func clock(_ ms: Double) -> String {
    let f = DateFormatter(); f.locale = Locale(identifier: "en_US_POSIX"); f.dateFormat = "HH:mm"
    return f.string(from: Date(timeIntervalSince1970: ms / 1000))
}
func isToday(_ ms: Double) -> Bool { Calendar.current.isDateInToday(Date(timeIntervalSince1970: ms / 1000)) }

final class MenuBar: NSObject, NSApplicationDelegate, NSMenuDelegate {
    var item: NSStatusItem!
    var events: [Event] = []
    var due: [Task] = []
    var plan: [Task] = []
    var loaded = false
    var deskOff = false
    var showTask = false
    var step = 0               // index into titleSteps
    var lastGrow = Date()

    func applicationDidFinishLaunching(_ n: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        let menu = NSMenu(); menu.delegate = self; menu.autoenablesItems = false
        item.menu = menu
        draw()
        fetch()
        Timer.scheduledTimer(withTimeInterval: fetchSeconds, repeats: true) { _ in self.fetch() }
        Timer.scheduledTimer(withTimeInterval: flipSeconds, repeats: true) { _ in
            self.showTask.toggle()
            if self.step > 0 && Date().timeIntervalSince(self.lastGrow) > 180 { self.step = 0; self.lastGrow = Date() }
            self.draw()
        }
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didActivateApplicationNotification, object: nil, queue: .main) { _ in
            self.step = 0; self.draw()
        }
        // waking from sleep: read again at once, the old numbers are stale
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { _ in self.fetch() }
    }

    func fetch() {
        session.dataTask(with: apiURL) { data, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
            let obj = ok ? (data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) : nil
            DispatchQueue.main.async {
                if let o = obj { self.read(o); self.loaded = true; self.deskOff = false } else { self.deskOff = true }
                self.draw()
            }
        }.resume()
    }

    func read(_ o: [String: Any]) {
        func num(_ v: Any?) -> Double? { (v as? NSNumber)?.doubleValue }
        events = (o["events"] as? [[String: Any]] ?? []).compactMap { e in
            guard let s = num(e["start"]), let t = num(e["end"]) else { return nil }
            return Event(id: e["id"] as? String ?? "", title: e["title"] as? String ?? "Event", start: s, end: t, allDay: e["allDay"] as? Bool ?? false)
        }
        let task: ([String: Any]) -> Task = { t in
            Task(id: t["id"] as? String ?? "", title: t["title"] as? String ?? "", due: num(t["due"]), doing: (t["status"] as? String) == "doing")
        }
        due = (o["due"] as? [[String: Any]] ?? []).map(task)
        plan = (o["plan"] as? [[String: Any]] ?? []).map(task)
    }

    var now: Double { Date().timeIntervalSince1970 * 1000 }

    /// the event going on now, else the next one that has a time (all-day events never take the menu bar)
    func nextEvent() -> Event? {
        let n = now
        return events.filter { !$0.allDay && $0.end > n }.min { $0.start < $1.start }
    }

    func eventWhen(_ e: Event) -> String {
        let n = now
        return e.start > n ? "in " + span(e.start - n) : span(e.end - n) + " left"
    }

    func taskWhen(_ t: Task) -> String {
        guard let d = t.due else { return t.doing ? "in progress" : "today" }
        let n = now
        if !hasClockTime(d) { return d < n && hcmcDay(d) < hcmcDay(n) ? "overdue" : "today" }
        if d > n { return "due in " + span(d - n) }
        return hcmcDay(d) == hcmcDay(n) ? "was due " + span(n - d) + " ago" : "overdue"
    }

    func lineText() -> String {
        let n = titleSteps[step]
        let ev = nextEvent(), tk = due.first ?? plan.first
        if ev == nil && tk == nil { return loaded ? (n > 0 ? "Nothing next" : "–") : (deskOff ? (n > 0 ? "Desk is off" : "Off") : "…") }
        let useTask = (showTask && tk != nil) || ev == nil
        if useTask, let t = tk { return n > 0 ? cut(t.title, n) + " · " + taskWhen(t) : "Task " + taskWhen(t) }
        let e = ev!
        return n > 0 ? cut(e.title, n) + " " + eventWhen(e) : "Next " + eventWhen(e)
    }

    /// macOS hides a status item that collides with the front app's menus: shorten until it shows
    func fit() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            guard let w = self.item.button?.window else { return }
            if !w.occlusionState.contains(.visible) && self.step < titleSteps.count - 1 {
                self.step += 1; self.draw()
            }
        }
    }

    func draw() {
        guard let b = item.button else { return }
        let f = NSFont.menuBarFont(ofSize: 0)
        b.attributedTitle = NSAttributedString(string: lineText(), attributes: [.font: NSFont.monospacedDigitSystemFont(ofSize: f.pointSize, weight: .regular)])
        fit()
    }

    // MARK: the list

    func menuNeedsUpdate(_ menu: NSMenu) {
        fetch()
        menu.removeAllItems()
        if deskOff && !loaded {
            menu.addItem(withTitle: "Desk is off. Open it to start the server.", action: nil, keyEquivalent: "").isEnabled = false
        }
        let n = now
        let today = events.filter { isToday($0.start) || ($0.start < n && $0.end > n) }
        let tail = NSFont.monospacedDigitSystemFont(ofSize: NSFont.menuFont(ofSize: 0).pointSize, weight: .regular)
        func head(_ s: String) { let h = NSMenuItem(title: s, action: nil, keyEquivalent: ""); h.isEnabled = false; menu.addItem(h) }
        func row(_ text: String, _ hash: String, faded: Bool = false) {
            let it = NSMenuItem(title: text, action: #selector(openRow(_:)), keyEquivalent: "")
            it.target = self; it.representedObject = hash
            it.attributedTitle = NSAttributedString(string: text, attributes: [.font: tail, .foregroundColor: faded ? NSColor.secondaryLabelColor : NSColor.labelColor])
            menu.addItem(it)
        }
        if !today.isEmpty {
            head("Schedule")
            for e in today {
                let past = !e.allDay && e.end <= n
                let time = e.allDay ? "All day    " : clock(e.start) + "–" + clock(e.end)
                let when = e.allDay || past ? "" : "   " + eventWhen(e)
                row("  " + time + "  " + cut(e.title, menuTitleMax) + when, "calendar", faded: past)
            }
        }
        let taskRow: (Task) -> Void = { t in row("  " + cut(t.title, menuTitleMax) + "   " + self.taskWhen(t), "task/" + t.id) }
        if !due.isEmpty { if menu.numberOfItems > 0 { menu.addItem(.separator()) }; head("Due today"); due.forEach(taskRow) }
        if !plan.isEmpty { if menu.numberOfItems > 0 { menu.addItem(.separator()) }; head("Planned today"); plan.forEach(taskRow) }
        if today.isEmpty && due.isEmpty && plan.isEmpty && loaded { head("Nothing for today") }
        menu.addItem(.separator())
        let open = NSMenuItem(title: "Open Desk", action: #selector(openRow(_:)), keyEquivalent: "d")
        open.target = self; open.representedObject = ""
        menu.addItem(open)
        let quit = NSMenuItem(title: "Quit", action: #selector(quit), keyEquivalent: "q")
        quit.target = self
        menu.addItem(quit)
    }

    /// tatsukidesk://go/<hash> opens that screen in the Desk app (main.swift); an older Desk app just comes to the front
    @objc func openRow(_ sender: NSMenuItem) {
        let hash = sender.representedObject as? String ?? ""
        var c = URLComponents(); c.scheme = "tatsukidesk"; c.host = "go"; c.path = "/" + hash
        if let url = c.url, NSWorkspace.shared.urlForApplication(toOpen: url) != nil {
            NSWorkspace.shared.open(url)
        } else if let app = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.tatsuki.desk.app") {
            NSWorkspace.shared.openApplication(at: app, configuration: NSWorkspace.OpenConfiguration())
        }
    }

    @objc func quit() { NSApp.terminate(nil) }
}

let app = NSApplication.shared
let delegate = MenuBar()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
