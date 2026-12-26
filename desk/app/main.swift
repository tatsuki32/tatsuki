// Tatsuki's Desk — the Mac app. A window around http://localhost:4747 and nothing else:
// it starts the server when needed, and everything that is not the Desk opens in the default browser or Finder.
import Cocoa
import WebKit

let deskPort = ProcessInfo.processInfo.environment["DESK_PORT"] ?? "4747"
#if SECAPP
// Secretary.app (desk/secretary-app-setup.sh): the Secretary app's five tabs, reading this Desk directly
let deskURL = URL(string: "http://localhost:\(deskPort)/app/#today")!
let appTitle = "Secretary"
let frameName = "SecretaryMain"
#elseif TAFER
// tafer.app (desk/tafer-setup.sh): the same window around the Desk, opened on the post queue only
let deskURL = URL(string: "http://localhost:\(deskPort)/?app=tafer#queue")!
let appTitle = "tafer"
let frameName = "TaferMain"
#else
let deskURL = URL(string: "http://localhost:\(deskPort)/")!
let appTitle = "Tatsuki's Desk"
let frameName = "TatsukiDeskMain"
#endif
let healthURL = URL(string: "http://127.0.0.1:\(deskPort)/health")!
let retryURL = URL(string: "desk-retry://again")!

// no proxy: while websites are blocked the system proxy points at FocusBlock itself
let noProxy: URLSession = {
    let c = URLSessionConfiguration.ephemeral
    c.connectionProxyDictionary = [:]
    c.timeoutIntervalForRequest = 1
    return URLSession(configuration: c)
}()

func isDesk(_ url: URL?) -> Bool {
    guard let u = url, u.scheme == "http" || u.scheme == "about" else { return false }
    if u.scheme == "about" { return true }
    if u.path.hasPrefix("/api/wise/export") || u.path.hasPrefix("/api/utilities/file/") { return false } // a file to save: the default browser downloads it
    if u.path.hasPrefix("/routine") { return false } // the Routine app runs in the default browser; inside this window it froze (2026-11-29)
    return (u.host == "localhost" || u.host == "127.0.0.1") && String(u.port ?? 80) == deskPort
}

func failurePage(_ reason: String) -> String {
    return """
    <!doctype html><html lang="en"><meta charset="utf-8"><title>Tatsuki's Desk</title>
    <style>
      body{margin:0;min-height:100vh;display:flex;align-items:center;padding:40px;box-sizing:border-box;
           background:#0d0d0d;color:#ece8df;font:14px/1.6 -apple-system,"Hiragino Sans",sans-serif}
      h1{margin:0 0 8px;font-size:20px;font-weight:700}
      p{margin:0 0 24px;color:#9a958a;max-width:40em}
      a{display:inline-block;padding:8px 16px;border-radius:8px;background:#d4af37;color:#111;text-decoration:none;font-weight:700}
    </style>
    <div><h1>Desk could not start</h1><p>\(reason)</p><a href="\(retryURL.absoluteString)">Try again</a></div></html>
    """
}

final class DeskController: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    var window: NSWindow!
    var web: WKWebView!
    var pendingHash = ""  // a screen asked for (tatsukidesk://go/<hash>) before the Desk page was loaded

    func applicationDidFinishLaunching(_ notification: Notification) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        // Study Focus asks for the whole screen while a session runs: {fullscreen: true|false}
        config.userContentController.add(self, name: "deskWindow")
        if #available(macOS 12.3, *) { config.preferences.isElementFullscreenEnabled = true }
        config.mediaTypesRequiringUserActionForPlayback = []
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1200, height: 800),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        window.title = appTitle
        window.backgroundColor = NSColor(red: 0.05, green: 0.05, blue: 0.05, alpha: 1)
        window.minSize = NSSize(width: 375, height: 500)
        window.contentView = web
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName(frameName)
        window.makeKeyAndOrderFront(nil)

        buildMenu()
        NSApp.activate(ignoringOtherApps: true)
        openDesk()
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "deskWindow", let body = message.body as? [String: Any],
              let want = body["fullscreen"] as? Bool, let w = window else { return }
        if w.styleMask.contains(.fullScreen) != want { w.toggleFullScreen(nil) }
    }

    // tatsukidesk://go/<hash>: the menu bar app (menubar.swift) opens one screen, e.g. task/<id> or calendar
    func application(_ application: NSApplication, open urls: [URL]) {
        guard let u = urls.first, u.scheme == "tatsukidesk", u.host == "go" else { return }
        let hash = String(u.path.drop(while: { $0 == "/" }))
        guard hash.range(of: "^[A-Za-z0-9/_.:=&?-]*$", options: .regularExpression) != nil else { return }
        showWindow()
        if web != nil, isDesk(web.url), !web.isLoading, web.url?.scheme == "http" {
            let js = "location.hash=" + (String(data: try! JSONSerialization.data(withJSONObject: [hash]), encoding: .utf8)!.dropFirst().dropLast())
            web.evaluateJavaScript(js, completionHandler: nil)
        } else {
            pendingHash = hash
        }
    }

    /// the Desk's address, with the screen the menu bar asked for (once)
    func startURL() -> URL {
        defer { pendingHash = "" }
        return pendingHash.isEmpty ? deskURL : URL(string: deskURL.absoluteString.components(separatedBy: "#")[0] + "#" + pendingHash) ?? deskURL
    }

    /// clicking the app (Dock, Desktop alias, Finder) always brings the window back, also when it was
    /// minimized to the Dock: makeKeyAndOrderFront alone leaves a minimized window where it is (2026-12-19)
    func showWindow() {
        guard let w = window else { return }
        if w.isMiniaturized { w.deminiaturize(nil) }
        w.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow()
        return true
    }

    // MARK: server

    func checkServer(_ done: @escaping (Bool) -> Void) {
        noProxy.dataTask(with: healthURL) { _, response, _ in
            let ok = (response as? HTTPURLResponse)?.statusCode == 200
            DispatchQueue.main.async { done(ok) }
        }.resume()
    }

    func startServer() {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        p.arguments = ["kickstart", "gui/\(getuid())/com.tatsuki.desk.server"]
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        try? p.run()
    }

    func openDesk() {
        checkServer { ok in
            if ok {
                self.web.load(URLRequest(url: self.startURL()))
            } else {
                self.startServer()
                self.waitForServer(tries: 12)
            }
        }
    }

    func waitForServer(tries: Int) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            self.checkServer { ok in
                if ok {
                    self.web.load(URLRequest(url: self.startURL()))
                } else if tries > 1 {
                    self.waitForServer(tries: tries - 1)
                } else {
                    self.web.loadHTMLString(
                        failurePage("The server is not responding. Running <code>bash ~/TatsukiDesk/desk/setup-mac.sh</code> in Terminal may fix it."),
                        baseURL: nil)
                }
            }
        }
    }

    // MARK: links

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if url == retryURL {
            openDesk()
            return decisionHandler(.cancel)
        }
        if isDesk(url) { return decisionHandler(.allow) }
        // a frame inside the page (a Google Doc preview, a video) loads in place. Sending it to the browser made the
        // frame try again, and the browser opened page after page (2026-11-21)
        if let frame = action.targetFrame, !frame.isMainFrame { return decisionHandler(.allow) }
        NSWorkspace.shared.open(url)
        decisionHandler(.cancel)
    }

    // <input type="file">: a WKWebView shows no chooser unless it is asked to
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { answer in
            completionHandler(answer == .OK ? panel.urls : nil)
        }
    }

    // target="_blank" and window.open
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            if isDesk(url) { webView.load(action.request) } else { NSWorkspace.shared.open(url) }
        }
        return nil
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return }
        waitForServer(tries: 12)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        openDesk()
    }

    // MARK: menu (without an Edit menu, copy and paste do not work in the page)

    func buildMenu() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        let app = NSMenu()
        app.addItem(withTitle: "Hide " + appTitle, action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(.separator())
        app.addItem(withTitle: "Quit " + appTitle, action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = app
        main.addItem(appItem)

        let editItem = NSMenuItem()
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = edit.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit
        main.addItem(editItem)

        let viewItem = NSMenuItem()
        let view = NSMenu(title: "View")
        let reload = view.addItem(withTitle: "Reload", action: #selector(reloadDesk), keyEquivalent: "r")
        reload.target = self
        viewItem.submenu = view
        main.addItem(viewItem)

        let windowItem = NSMenuItem()
        let win = NSMenu(title: "Window")
        win.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        win.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowItem.submenu = win
        main.addItem(windowItem)
        NSApp.windowsMenu = win

        NSApp.mainMenu = main
    }

    @objc func reloadDesk() { openDesk() }
}

let application = NSApplication.shared
let controller = DeskController()
application.delegate = controller
application.setActivationPolicy(.regular)
application.run()
