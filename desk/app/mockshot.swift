// Turns one local HTML file into a PNG of a fixed size with the Mac's own WebKit (Idea Ears' mock screens).
// Nothing leaves this Mac: the page may load only files next to it, and the network is not used.
// Usage: mockshot input.html output.png width height
import Cocoa
import WebKit

final class Shot: NSObject, WKNavigationDelegate {
    let web: WKWebView
    let window: NSWindow
    let output: URL
    let size: NSSize

    init(input: URL, output: URL, size: NSSize) {
        self.output = output
        self.size = size
        let conf = WKWebViewConfiguration()
        conf.websiteDataStore = .nonPersistent()
        conf.defaultWebpagePreferences.allowsContentJavaScript = false   // a mock is a picture: no script runs
        web = WKWebView(frame: NSRect(origin: .zero, size: size), configuration: conf)
        window = NSWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless], backing: .buffered, defer: false)
        super.init()
        window.contentView = web
        web.navigationDelegate = self
        // no web loads at all (images, fonts, styles included), not only page navigations
        let rules = "[" + ["^https?:", "^wss?:", "^ftp:"].map { #"{"trigger":{"url-filter":"\#($0)"},"action":{"type":"block"}}"# }.joined(separator: ",") + "]"
        WKContentRuleListStore.default().compileContentRuleList(forIdentifier: "mockshot-offline", encodedContentRuleList: rules) { list, _ in
            guard let list = list else { exit(4) }
            self.web.configuration.userContentController.add(list)
            self.web.loadFileURL(input, allowingReadAccessTo: input.deletingLastPathComponent())
        }
    }

    // only the page itself and data: URIs; any web address is refused
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let s = action.request.url?.scheme ?? ""
        decisionHandler(s == "file" || s == "data" || s == "about" ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) {  // fonts and layout settle
            let conf = WKSnapshotConfiguration()
            conf.rect = NSRect(origin: .zero, size: self.size)
            conf.snapshotWidth = NSNumber(value: Double(self.size.width))
            webView.takeSnapshot(with: conf) { image, _ in
                guard let image = image, let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
                      let png = rep.representation(using: .png, properties: [:]) else { exit(1) }
                do { try png.write(to: self.output); exit(0) } catch { exit(1) }
            }
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { exit(2) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { exit(2) }
}

let a = CommandLine.arguments
guard a.count == 5, let w = Double(a[3]), let h = Double(a[4]), w >= 100, h >= 100, w <= 3000, h <= 3000 else { exit(64) }
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let shot = Shot(input: URL(fileURLWithPath: a[1]), output: URL(fileURLWithPath: a[2]), size: NSSize(width: w, height: h))
DispatchQueue.main.asyncAfter(deadline: .now() + 60) { exit(3) }
app.run()
