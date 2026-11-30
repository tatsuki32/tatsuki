// AI Tatsuki's small window: Option+Space shows it over any app and hides it again; Esc hides it too.
// It shows the Desk's AI Tatsuki talk panel (http://localhost:4747/?ai=1#aitatsuki) in a floating panel.
// The global key uses Carbon's RegisterEventHotKey, which needs no Accessibility permission. The microphone is not used
// here: Talk records on the Mac through the Desk server (desk/voice.py), the same way as Reflections' Speak.
// Built and installed by desk/aiwindow-setup.sh.
import Carbon
import Cocoa
import WebKit

final class Panel: NSPanel {
    override var canBecomeKey: Bool { true }
}

final class AIWindow: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate {
    var panel: Panel!
    var web: WKWebView!
    var status: NSStatusItem!
    var hotKey: EventHotKeyRef?
    let url = URL(string: "http://localhost:4747/?ai=1#aitatsuki")!

    func applicationDidFinishLaunching(_ notification: Notification) {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        config.mediaTypesRequiringUserActionForPlayback = []
        web = WKWebView(frame: .zero, configuration: config)
        web.uiDelegate = self
        web.navigationDelegate = self
        web.setValue(false, forKey: "drawsBackground")

        panel = Panel(contentRect: NSRect(x: 0, y: 0, width: 380, height: 640),
                      styleMask: [.titled, .closable, .resizable, .fullSizeContentView],
                      backing: .buffered, defer: false)
        panel.title = "AI Tatsuki"
        panel.titlebarAppearsTransparent = true
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.backgroundColor = NSColor(red: 0.11, green: 0.11, blue: 0.13, alpha: 1)
        panel.minSize = NSSize(width: 320, height: 480)
        panel.contentView = web
        panel.setFrameAutosaveName("AITatsukiPanel")
        if let screen = NSScreen.main, !UserDefaults.standard.bool(forKey: "placed") {
            let v = screen.visibleFrame
            panel.setFrameOrigin(NSPoint(x: v.maxX - 400, y: v.minY + 20))
            UserDefaults.standard.set(true, forKey: "placed")
        }
        web.load(URLRequest(url: url))

        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        status.button?.title = "🍣"
        status.button?.toolTip = "AI Tatsuki (Option+Space)"
        let menu = NSMenu()
        menu.addItem(NSMenuItem(title: "Show AI Tatsuki  ⌥Space", action: #selector(toggle), keyEquivalent: ""))
        menu.addItem(NSMenuItem(title: "Reload", action: #selector(reload), keyEquivalent: ""))
        menu.addItem(.separator())
        menu.addItem(NSMenuItem(title: "Quit", action: #selector(NSApplication.terminate(_:)), keyEquivalent: ""))
        for item in menu.items where item.action != #selector(NSApplication.terminate(_:)) { item.target = self }
        status.menu = menu

        registerHotKey()
        NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] e in
            if e.keyCode == 53 { self?.hide(); return nil }  // Esc
            return e
        }
    }

    func registerHotKey() {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let me = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, _, data in
            guard let data = data else { return noErr }
            let this = Unmanaged<AIWindow>.fromOpaque(data).takeUnretainedValue()
            DispatchQueue.main.async { this.toggle() }
            return noErr
        }, 1, &spec, me, nil)
        let id = EventHotKeyID(signature: OSType(0x41495453), id: 1)  // 'AITS'
        RegisterEventHotKey(UInt32(kVK_Space), UInt32(optionKey), id, GetApplicationEventTarget(), 0, &hotKey)
    }

    @objc func toggle() {
        if panel.isVisible && panel.isKeyWindow { hide(); return }
        NSApp.activate(ignoringOtherApps: true)
        panel.makeKeyAndOrderFront(nil)
        web.evaluateJavaScript("window.aitShown&&aitShown()", completionHandler: nil)
    }

    func hide() {
        panel.orderOut(nil)
        NSApp.hide(nil)  // the app that was in front comes back
    }

    @objc func reload() { web.load(URLRequest(url: url)) }

    // the server may not be up yet at login: try again shortly
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 5) { [weak self] in self?.reload() }
    }

    // the panel shows only the Desk (http://localhost:4747); other web links leave for the default browser, anything else is dropped
    static func isDesk(_ u: URL) -> Bool {
        return u.scheme == "http" && (u.host == "localhost" || u.host == "127.0.0.1") && u.port == 4747
    }

    static func isWeb(_ u: URL) -> Bool {
        return ["http", "https"].contains(u.scheme?.lowercased() ?? "")
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let u = action.request.url else { decisionHandler(.cancel); return }
        if AIWindow.isDesk(u) || u.scheme == "about" || u.scheme == "blob" { decisionHandler(.allow); return }
        if AIWindow.isWeb(u) && action.navigationType == .linkActivated { NSWorkspace.shared.open(u) }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let u = action.request.url, AIWindow.isWeb(u) { NSWorkspace.shared.open(u) }
        return nil
    }
}

let app = NSApplication.shared
let delegate = AIWindow()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
