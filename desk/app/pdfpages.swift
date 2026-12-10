// The Reader's "Pages" view of a PDF: each page as a picture, where its words sit, and a copy with the notes written in.
// Built once by desk/reader_pages.py:
//   swiftc -O -framework Cocoa -framework PDFKit pdfpages.swift -o pdfpages
//
//   pdfpages info <pdf>                         → {"pages":[[w,h],…]} in points, as the page is seen (rotation applied)
//   pdfpages render <pdf> <page> <scale> <png>  → the page (0-based) at <scale> pixels per point, on white
//   pdfpages words <pdf> <page>                 → {"words":[{"t":"word","r":[x,y,w,h],"l":line}]}, x y w h from 0 to 1,
//                                                  measured from the top left of the page as it is seen
//   pdfpages ocr <pdf> <page> <langs>           → the same {"words":…} for a scan, read by Vision on this Mac
//                                                  (<langs> like "ja-JP,en-US"; nothing leaves the Mac)
//   pdfpages ocrbox <pdf> <page> <x,y,w,h> <langs> → {"lines":[{"t":"line","r":[x,y,w,h]}]} for one area of the page
//                                                  (x y w h from 0 to 1, top left), drawn sharp and read by Vision
//   pdfpages export <pdf> <marks.json> <out>    → a copy with the marks as PDF annotations (the original is not touched)
// Exit 2: the PDF is locked with a password. Exit 1: it cannot be opened or written. Only <png> and <out> are written.
import Cocoa
import PDFKit
import Vision

let args = CommandLine.arguments
func fail(_ code: Int32) -> Never { exit(code) }
guard args.count >= 3, let doc = PDFDocument(url: URL(fileURLWithPath: args[2])) else { fail(1) }
if doc.isLocked { fail(2) }

func out(_ obj: Any) {
    if let d = try? JSONSerialization.data(withJSONObject: obj) { FileHandle.standardOutput.write(d) }
}

/// The page as it is seen: its crop box, turned by its rotation.
struct View {
    let box: CGRect, rot: Int
    init(_ page: PDFPage) { box = page.bounds(for: .cropBox); rot = ((page.rotation % 360) + 360) % 360 }
    var size: CGSize { rot == 90 || rot == 270 ? CGSize(width: box.height, height: box.width) : box.size }
    /// a point in PDF page space → (0…1, 0…1) from the top left of what is seen
    func norm(_ p: CGPoint) -> CGPoint {
        let x = (p.x - box.minX) / box.width, y = (p.y - box.minY) / box.height  // 0…1 from the bottom left, unrotated
        switch rot {
        case 90: return CGPoint(x: y, y: x)
        case 180: return CGPoint(x: 1 - x, y: y)
        case 270: return CGPoint(x: 1 - y, y: 1 - x)
        default: return CGPoint(x: x, y: 1 - y)
        }
    }
    /// the other way round
    func page(_ n: CGPoint) -> CGPoint {
        var x: CGFloat, y: CGFloat
        switch rot {
        case 90: x = n.y; y = n.x
        case 180: x = 1 - n.x; y = n.y
        case 270: x = 1 - n.y; y = 1 - n.x
        default: x = n.x; y = 1 - n.y
        }
        return CGPoint(x: box.minX + x * box.width, y: box.minY + y * box.height)
    }
    func normRect(_ r: CGRect) -> CGRect {
        let a = norm(CGPoint(x: r.minX, y: r.minY)), b = norm(CGPoint(x: r.maxX, y: r.maxY))
        return CGRect(x: min(a.x, b.x), y: min(a.y, b.y), width: abs(a.x - b.x), height: abs(a.y - b.y))
    }
    func pageRect(_ n: CGRect) -> CGRect {
        let a = page(CGPoint(x: n.minX, y: n.minY)), b = page(CGPoint(x: n.maxX, y: n.maxY))
        return CGRect(x: min(a.x, b.x), y: min(a.y, b.y), width: abs(a.x - b.x), height: abs(a.y - b.y))
    }
}

func r4(_ v: CGFloat) -> Double { (Double(v) * 10000).rounded() / 10000 }

switch args[1] {
case "info":
    var pages: [[Double]] = []
    for i in 0..<doc.pageCount {
        guard let p = doc.page(at: i) else { pages.append([612, 792]); continue }
        let s = View(p).size
        pages.append([Double(s.width), Double(s.height)])
    }
    out(["pages": pages])

case "render":
    guard args.count >= 6, let n = Int(args[3]), let scale = Double(args[4]), let page = doc.page(at: n) else { fail(1) }
    let size = View(page).size
    let w = max(1, Int((Double(size.width) * scale).rounded())), h = max(1, Int((Double(size.height) * scale).rounded()))
    guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                              space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { fail(1) }
    ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
    ctx.interpolationQuality = .high
    ctx.scaleBy(x: CGFloat(scale), y: CGFloat(scale))
    page.draw(with: .cropBox, to: ctx)  // draw() applies the rotation and the crop box itself
    guard let img = ctx.makeImage() else { fail(1) }
    let rep = NSBitmapImageRep(cgImage: img)
    guard let png = rep.representation(using: .png, properties: [:]) else { fail(1) }
    do { try png.write(to: URL(fileURLWithPath: args[5])) } catch { fail(1) }

case "words":
    guard args.count >= 4, let n = Int(args[3]), let page = doc.page(at: n) else { fail(1) }
    let v = View(page)
    let s = (page.string ?? "") as NSString
    // Some PDFs (Chrome / Skia prints) make PDFKit place every letter point-mirrored through the origin, outside the page,
    // and read the page backwards (see pdftext.swift). Their words are put back where they are drawn and read in reverse.
    var flipped = 0, inside = 0
    do {
        let mb = page.bounds(for: .mediaBox).insetBy(dx: -2, dy: -2), step = max(1, s.length / 400)
        var k = 0
        while k < s.length {
            if s.character(at: k) > 32 {
                let b = page.characterBounds(at: k)
                if b.width > 0 || b.height > 0 {
                    if mb.contains(CGPoint(x: b.midX, y: b.midY)) { inside += 1 } else if b.midX < mb.minX && b.midY < mb.minY { flipped += 1 }
                }
            }
            k += step
        }
    }
    let mirrored = flipped > inside * 2 && flipped >= 5
    // words: runs of letters between white space; in Chinese, Japanese and Korean every character is a word of its own,
    // so a drag can stop anywhere. The place of a word is PDFKit's selection of it (per-letter bounds drift after ligatures).
    func cjk(_ u: UInt32) -> Bool { (0x3040...0x30FF).contains(u) || (0x3400...0x9FFF).contains(u) || (0xAC00...0xD7AF).contains(u) || (0xF900...0xFAFF).contains(u) || (0xFF66...0xFF9F).contains(u) }
    var ranges: [NSRange] = []
    do {
        var k = 0, start = -1
        while k < s.length {
            let r = s.rangeOfComposedCharacterSequence(at: k)
            let ch = s.substring(with: r)
            let blank = ch.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            let single = ch.unicodeScalars.first.map { cjk($0.value) } ?? false
            if blank || single {
                if start >= 0 { ranges.append(NSRange(location: start, length: r.location - start)); start = -1 }
                if single { ranges.append(r) }
            } else if start < 0 { start = r.location }
            k = r.location + r.length
        }
        if start >= 0 { ranges.append(NSRange(location: start, length: s.length - start)) }
    }
    var found: [(String, CGRect)] = []
    for r in ranges {
        guard let sel = page.selection(for: r) else { continue }
        var b = sel.bounds(for: page)
        if b.isNull || b.width <= 0 || b.height <= 0 { continue }
        if mirrored && b.midX < 0 && b.midY < 0 { b = CGRect(x: -b.maxX, y: -b.maxY, width: b.width, height: b.height) }
        var t = s.substring(with: r)
        if mirrored { t = String(t.reversed()) }
        let nr = v.normRect(b)
        if nr.minX < -0.05 || nr.minY < -0.05 || nr.maxX > 1.05 || nr.maxY > 1.05 || nr.width > 1 { continue }
        found.append((t, nr))
    }
    if mirrored { found.reverse() }
    var words: [[String: Any]] = []
    var line = 0, lastMid: CGFloat? = nil, lastH: CGFloat = 0, lastX: CGFloat = 0
    for (t, r) in found {
        if let lm = lastMid, abs(r.midY - lm) > max(lastH, r.height) * 0.6 || r.minX < lastX - 0.2 { line += 1 }
        lastMid = r.midY; lastH = r.height; lastX = r.maxX
        words.append(["t": t, "r": [r4(r.minX), r4(r.minY), r4(r.width), r4(r.height)], "l": line])
    }
    out(["words": words])

case "ocr":
    // A scanned page has no text: it is drawn as seen (rotation applied) about 2400 px wide and read line by line.
    // Each line's words keep their own boxes; Chinese, Japanese and Korean characters are a word each, as in "words".
    guard args.count >= 4, let n = Int(args[3]), let page = doc.page(at: n) else { fail(1) }
    let v = View(page)
    let k = min(4, max(1, 2400 / max(1, v.size.width)))
    let img = page.thumbnail(of: CGSize(width: v.size.width * k, height: v.size.height * k), for: .cropBox)
    guard let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { fail(1) }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false  // textbooks mix languages (and Esperanto is not one Vision knows): no "fixing" of words
    if args.count >= 5 { req.recognitionLanguages = args[4].split(separator: ",").map(String.init) }
    do { try VNImageRequestHandler(cgImage: cg, options: [:]).perform([req]) } catch { fail(1) }
    func cjk(_ u: UInt32) -> Bool { (0x3040...0x30FF).contains(u) || (0x3400...0x9FFF).contains(u) || (0xAC00...0xD7AF).contains(u) || (0xF900...0xFAFF).contains(u) || (0xFF01...0xFF9F).contains(u) || (0x3000...0x303F).contains(u) }
    var words: [[String: Any]] = []
    let lines = (req.results ?? []).sorted { a, b in
        abs(a.boundingBox.midY - b.boundingBox.midY) > min(a.boundingBox.height, b.boundingBox.height) * 0.5
            ? a.boundingBox.midY > b.boundingBox.midY : a.boundingBox.minX < b.boundingBox.minX }
    for (line, obs) in lines.enumerated() {
        guard let cand = obs.topCandidates(1).first else { continue }
        let s = cand.string as NSString
        var ranges: [NSRange] = [], k2 = 0, start = -1
        while k2 < s.length {
            let r = s.rangeOfComposedCharacterSequence(at: k2)
            let ch = s.substring(with: r)
            let blank = ch.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            let single = ch.unicodeScalars.first.map { cjk($0.value) } ?? false
            if blank || single {
                if start >= 0 { ranges.append(NSRange(location: start, length: r.location - start)); start = -1 }
                if single { ranges.append(r) }
            } else if start < 0 { start = r.location }
            k2 = r.location + r.length
        }
        if start >= 0 { ranges.append(NSRange(location: start, length: s.length - start)) }
        for r in ranges {
            guard let sr = Range(r, in: cand.string), let box = try? cand.boundingBox(for: sr)?.boundingBox else { continue }
            let x = box.minX, y = 1 - box.maxY  // Vision counts from the bottom left
            if box.width <= 0 || box.height <= 0 || x < -0.02 || y < -0.02 || x + box.width > 1.02 { continue }
            words.append(["t": s.substring(with: r), "r": [r4(x), r4(y), r4(box.width), r4(box.height)], "l": line])
        }
    }
    out(["words": words, "ocr": true])

case "ocrbox":
    // The area the person boxed on the page: drawn about 2400 px wide for itself (small print gets big), read line by line.
    guard args.count >= 6, let n = Int(args[3]), let page = doc.page(at: n) else { fail(1) }
    let box = args[4].split(separator: ",").compactMap { Double($0) }
    guard box.count == 4, box[2] > 0.005, box[3] > 0.005 else { fail(1) }
    let v = View(page)
    let bw = max(1, v.size.width * CGFloat(box[2]))
    let k = min(12, max(2, 2400 / bw))
    let img = page.thumbnail(of: CGSize(width: v.size.width * k, height: v.size.height * k), for: .cropBox)
    guard let full = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { fail(1) }
    let W = CGFloat(full.width), H = CGFloat(full.height)
    let crop = CGRect(x: CGFloat(box[0]) * W, y: CGFloat(box[1]) * H, width: CGFloat(box[2]) * W, height: CGFloat(box[3]) * H).integral
        .intersection(CGRect(x: 0, y: 0, width: W, height: H))
    guard !crop.isEmpty, let cg = full.cropping(to: crop) else { fail(1) }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false
    req.recognitionLanguages = args[5].split(separator: ",").map(String.init)
    do { try VNImageRequestHandler(cgImage: cg, options: [:]).perform([req]) } catch { fail(1) }
    let obs = (req.results ?? []).sorted { a, b in
        abs(a.boundingBox.midY - b.boundingBox.midY) > min(a.boundingBox.height, b.boundingBox.height) * 0.5
            ? a.boundingBox.midY > b.boundingBox.midY : a.boundingBox.minX < b.boundingBox.minX }
    var lines: [[String: Any]] = []
    for o in obs {
        guard let c = o.topCandidates(1).first else { continue }
        let bb = o.boundingBox
        lines.append(["t": c.string, "r": [r4(bb.minX), r4(1 - bb.maxY), r4(bb.width), r4(bb.height)]])
    }
    out(["lines": lines])

case "export":
    guard args.count >= 5, let data = FileManager.default.contents(atPath: args[3]),
          let marks = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] else { fail(1) }
    // the same colors as the page (index.html --pg-* for marks, --pgi-* for text and lines)
    func ink(_ name: String?) -> NSColor {
        switch name ?? "" {
        case "green": return NSColor(red: 0.12, green: 0.49, blue: 0.23, alpha: 1)
        case "blue": return NSColor(red: 0.11, green: 0.37, blue: 0.77, alpha: 1)
        case "pink": return NSColor(red: 0.76, green: 0.09, blue: 0.36, alpha: 1)
        case "yellow": return NSColor(red: 0.54, green: 0.42, blue: 0.0, alpha: 1)
        default: return NSColor(red: 0.83, green: 0.18, blue: 0.18, alpha: 1)
        }
    }
    func color(_ name: String?, _ alpha: CGFloat = 1) -> NSColor {
        switch name ?? "" {
        case "green": return NSColor(red: 0.45, green: 0.82, blue: 0.45, alpha: alpha)
        case "blue": return NSColor(red: 0.42, green: 0.66, blue: 0.98, alpha: alpha)
        case "pink": return NSColor(red: 0.98, green: 0.52, blue: 0.70, alpha: alpha)
        case "red": return NSColor(red: 0.90, green: 0.25, blue: 0.25, alpha: alpha)
        case "black": return NSColor(red: 0.1, green: 0.1, blue: 0.12, alpha: alpha)
        default: return NSColor(red: 1.0, green: 0.85, blue: 0.25, alpha: alpha)
        }
    }
    func nums(_ a: Any?) -> [CGFloat] { ((a as? [Any]) ?? []).compactMap { ($0 as? NSNumber).map { CGFloat(truncating: $0) } } }
    var outline: [(Int, String, CGPoint)] = []
    for m in marks {
        guard let n = (m["page"] as? NSNumber)?.intValue, let page = doc.page(at: n) else { continue }
        let v = View(page), kind = m["kind"] as? String ?? "", text = m["text"] as? String ?? ""
        let col = m["color"] as? String
        switch kind {
        case "highlight", "underline", "strike":
            let rects = ((m["rects"] as? [Any]) ?? []).map(nums).filter { $0.count == 4 }
            if rects.isEmpty { continue }
            let pr = rects.map { v.pageRect(CGRect(x: $0[0], y: $0[1], width: $0[2], height: $0[3])) }
            let bounds = pr.dropFirst().reduce(pr[0]) { $0.union($1) }
            let t: PDFAnnotationSubtype = kind == "highlight" ? .highlight : kind == "underline" ? .underline : .strikeOut
            let a = PDFAnnotation(bounds: bounds, forType: t, withProperties: nil)
            var quads: [NSValue] = []
            for r in pr {  // per rect: top left, top right, bottom left, bottom right, relative to the bounds
                for p in [CGPoint(x: r.minX, y: r.maxY), CGPoint(x: r.maxX, y: r.maxY), CGPoint(x: r.minX, y: r.minY), CGPoint(x: r.maxX, y: r.minY)] {
                    quads.append(NSValue(point: NSPoint(x: p.x - bounds.minX, y: p.y - bounds.minY)))
                }
            }
            a.quadrilateralPoints = quads
            a.color = kind == "highlight" ? color(col, 0.55) : ink(col)
            if let note = m["note"] as? String, !note.isEmpty { a.contents = note }
            page.addAnnotation(a)
        case "text":
            let b = nums(m["box"]); if b.count != 4 || text.isEmpty { continue }
            let size = max(6, CGFloat((m["size"] as? NSNumber)?.doubleValue ?? 18) * v.size.width / 1000)  // the page draws it at size/1000 of the width
            let font = NSFont.boldSystemFont(ofSize: size)
            // as tall as the text needs at this width, so no line is cut off (a note pinned from a translation has no height yet)
            let width = (b[2] + 0.01) * v.size.width
            let need = (text as NSString).boundingRect(with: CGSize(width: width - 4, height: 10000), options: [.usesLineFragmentOrigin], attributes: [.font: font]).height + size * 0.6
            let r = v.pageRect(CGRect(x: b[0], y: b[1], width: b[2] + 0.01, height: max(b[3] * 1.1, need / v.size.height)))
            let a = PDFAnnotation(bounds: r, forType: .freeText, withProperties: nil)
            a.contents = text
            a.font = font
            a.fontColor = ink(col)
            a.color = NSColor(white: 1, alpha: 0.85)  // a light paper behind the words, as on the page
            let border = PDFBorder(); border.lineWidth = 0; a.border = border
            page.addAnnotation(a)
        case "sticky":
            let b = nums(m["box"]); if b.count < 2 { continue }
            let p = v.page(CGPoint(x: b[0], y: b[1]))
            let a = PDFAnnotation(bounds: CGRect(x: p.x, y: p.y - 20, width: 20, height: 20), forType: .text, withProperties: nil)
            a.contents = text
            a.color = color(col)
            a.iconType = .comment
            page.addAnnotation(a)
        case "shape":
            let f = nums(m["from"]), t = nums(m["to"]); if f.count != 2 || t.count != 2 { continue }
            let p1 = v.page(CGPoint(x: f[0], y: f[1])), p2 = v.page(CGPoint(x: t[0], y: t[1]))
            let shape = m["shape"] as? String ?? "line"
            let width = CGFloat((m["width"] as? NSNumber)?.doubleValue ?? 3) * v.size.width / 1000
            let border = PDFBorder(); border.lineWidth = max(0.5, width)
            if shape == "rect" || shape == "oval" {
                let r = CGRect(x: min(p1.x, p2.x), y: min(p1.y, p2.y), width: abs(p1.x - p2.x), height: abs(p1.y - p2.y))
                let a = PDFAnnotation(bounds: r, forType: shape == "rect" ? .square : .circle, withProperties: nil)
                a.color = ink(col); a.border = border
                page.addAnnotation(a)
            } else {
                let pad = width * 6 + 4
                let r = CGRect(x: min(p1.x, p2.x) - pad, y: min(p1.y, p2.y) - pad, width: abs(p1.x - p2.x) + pad * 2, height: abs(p1.y - p2.y) + pad * 2)
                let a = PDFAnnotation(bounds: r, forType: .line, withProperties: nil)
                a.startPoint = CGPoint(x: p1.x - r.minX, y: p1.y - r.minY)
                a.endPoint = CGPoint(x: p2.x - r.minX, y: p2.y - r.minY)
                a.startLineStyle = .none
                a.endLineStyle = shape == "arrow" ? .openArrow : .none
                a.color = ink(col); a.border = border
                page.addAnnotation(a)
            }
        case "bookmark":
            outline.append((n, text.isEmpty ? "Page \(n + 1)" : text, v.page(CGPoint(x: 0, y: 0))))
        default: continue
        }
    }
    if !outline.isEmpty {
        let root = doc.outlineRoot ?? PDFOutline()
        let folder = PDFOutline(); folder.label = "Bookmarks"
        for (i, (n, label, p)) in outline.sorted(by: { $0.0 < $1.0 }).enumerated() {
            let item = PDFOutline(); item.label = label
            if let page = doc.page(at: n) { item.destination = PDFDestination(page: page, at: p) }
            folder.insertChild(item, at: i)
        }
        root.insertChild(folder, at: root.numberOfChildren)
        doc.outlineRoot = root
    }
    if !doc.write(to: URL(fileURLWithPath: args[4])) { fail(1) }

default:
    fail(1)
}
