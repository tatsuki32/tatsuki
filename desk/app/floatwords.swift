// Tatsuki's Desk — TatsukiWords: Floating words over every app and the desktop (desk/floatcards.py decides the words).
//
// One see-through window covers the screen the pointer is on, above every app and full-screen space. It shows the
// Desk's page /floatwords-overlay.html (desk/floatcards.js draws the popups: 6 popups of 3 words, recall first).
// The window lets every click through, except where a popup is: the page reports the popups' places ("fw" message)
// and the app turns mouse events on only while the pointer is over one. It never becomes the key window, so typing
// in the app in front is never interrupted.
//
// It stays quiet (window.__fwAllowed = false) while the app in front draws the words itself or must not be covered:
// a browser (Chrome and the Site Timer extension, Safari, Brave, Arc, Edge, Firefox), the Desk window, tafer, the AI
// mini window, a call app (Zoom, FaceTime, Teams, Webex, Discord, Slack, Skype), the lock screen, or a pause from the
// menu. Night and Transcribe recordings are kept quiet by the server.
//
// Nothing is stored here and nothing is sent anywhere but the Desk on this Mac (127.0.0.1:4747).
//
// Usage: TatsukiWords [--url http://127.0.0.1:4747]
import Cocoa
import WebKit

let VERSION = 2
var base = "http://127.0.0.1:4747"
var argv = CommandLine.arguments.dropFirst().makeIterator()
while let a = argv.next() { if a == "--url", let u = argv.next() { base = u } }

let QUIET_APPS: Set<String> = [
    "com.google.Chrome", "com.google.Chrome.beta", "com.google.Chrome.canary", "com.apple.Safari",
    "com.brave.Browser", "company.thebrowser.Browser", "com.microsoft.edgemac", "org.mozilla.firefox",
    "com.tatsuki.desk.app", "com.tatsuki.desk.tafer", "com.tatsuki.desk.aiwindow",
    "us.zoom.xos", "com.apple.FaceTime", "com.microsoft.teams", "com.microsoft.teams2", "com.cisco.webexmeetingsapp",
    "Cisco-Systems.Spark", "com.hnc.Discord", "com.tinyspeck.slackmacgap", "com.skype.skype", "com.apple.loginwindow",
    "com.apple.ScreenSaver.Engine",
]

final class ClickWeb: WKWebView {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }  // a click on a popup works at once
}

final class Panel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

final class App: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    var panel: Panel!
    var web: ClickWeb!
    var rects: [NSRect] = []  // popups, in the page's coordinates (top-left origin)
    var allowed = false
    var pausedUntil = Date.distantPast
    var item: NSStatusItem!
    var pauseItem: NSMenuItem!

    func applicationDidFinishLaunching(_ n: Notification) {
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "fw")
        panel = Panel(contentRect: screenNow().visibleFrame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.level = .statusBar
        panel.ignoresMouseEvents = true
        panel.acceptsMouseMovedEvents = true
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        web = ClickWeb(frame: NSRect(origin: .zero, size: panel.frame.size), configuration: cfg)
        web.setValue(false, forKey: "drawsBackground")
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        panel.contentView = web
        load()
        panel.orderFrontRegardless()

        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "Aa"
        item.button?.toolTip = "Floating words"
        let menu = NSMenu()
        menu.addItem(withTitle: "Show words now", action: #selector(showNow), keyEquivalent: "")
        pauseItem = menu.addItem(withTitle: "Pause for 1 hour", action: #selector(togglePause), keyEquivalent: "")
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Floating words", action: #selector(quit), keyEquivalent: "")
        menu.items.forEach { $0.target = self }
        item.menu = menu

        // the pointer: let clicks through unless it is over a popup
        Timer.scheduledTimer(withTimeInterval: 0.03, repeats: true) { [weak self] _ in self?.hitTest() }
        // what is in front: may the words show now?
        Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { [weak self] _ in self?.check() }
        // the page again if the Desk restarted
        Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.ping() }
    }

    func load() {
        if let u = URL(string: base + "/floatwords-overlay.html") { web.load(URLRequest(url: u, cachePolicy: .reloadIgnoringLocalCacheData)) }
    }

    func ping() {
        web.evaluateJavaScript("typeof window.FW") { [weak self] r, _ in
            if (r as? String) != "object" { self?.load() }
        }
    }

    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { retry() }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { retry() }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { retry() }
    func retry() { DispatchQueue.main.asyncAfter(deadline: .now() + 30) { [weak self] in self?.load() } }

    func screenNow() -> NSScreen {
        let p = NSEvent.mouseLocation
        return NSScreen.screens.first { NSMouseInRect(p, $0.frame, false) } ?? NSScreen.main ?? NSScreen.screens[0]
    }

    func locked() -> Bool {
        guard let d = CGSessionCopyCurrentDictionary() as? [String: Any] else { return false }
        return (d["CGSSessionScreenIsLocked"] as? Bool) ?? false
    }

    func check() {
        let front = NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? ""
        let ok = !QUIET_APPS.contains(front) && !locked() && Date() >= pausedUntil
        if ok != allowed {
            allowed = ok
            web.evaluateJavaScript("window.__fwAllowed = \(ok)", completionHandler: nil)
        }
        // follow the pointer to another screen, but only while no popup is up
        if rects.isEmpty {
            let f = screenNow().visibleFrame  // without the menu bar and the Dock, so no popup hides under them
            if f != panel.frame { panel.setFrame(f, display: true) }
        }
        pauseItem.title = Date() < pausedUntil ? "Resume" : "Pause for 1 hour"
    }

    func hitTest() {
        guard !rects.isEmpty else {
            if !panel.ignoresMouseEvents { panel.ignoresMouseEvents = true }
            return
        }
        let p = NSEvent.mouseLocation, f = panel.frame
        let pt = NSPoint(x: p.x - f.minX, y: f.maxY - p.y)  // to the page's top-left coordinates
        let over = rects.contains { $0.insetBy(dx: -2, dy: -2).contains(pt) }
        if panel.ignoresMouseEvents == over { panel.ignoresMouseEvents = !over }
    }

    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) {
        guard let list = m.body as? [[String: Any]] else { return }
        rects = list.compactMap { d in
            guard let x = (d["x"] as? NSNumber)?.doubleValue, let y = (d["y"] as? NSNumber)?.doubleValue,
                  let w = (d["w"] as? NSNumber)?.doubleValue, let h = (d["h"] as? NSNumber)?.doubleValue else { return nil }
            return NSRect(x: x, y: y, width: w, height: h)
        }
    }

    @objc func showNow() {
        pausedUntil = .distantPast
        check()
        web.evaluateJavaScript("window.FW && FW.showNow()", completionHandler: nil)
    }

    @objc func togglePause() {
        pausedUntil = Date() < pausedUntil ? .distantPast : Date().addingTimeInterval(3600)
        check()
        if Date() < pausedUntil { web.evaluateJavaScript("window.FW && FW.close()", completionHandler: nil) }
    }

    @objc func quit() { NSApp.terminate(nil) }
}

if CommandLine.arguments.contains("--version") { print(VERSION); exit(0) }
let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
