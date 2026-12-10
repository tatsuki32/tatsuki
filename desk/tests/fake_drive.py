"""A fake Google Drive for the Reader's Drive picker (python3 desk/tests/fake_drive.py 8788).
Only what reader_drive.py asks: files.list with a small q, files.get (fields / alt=media) and files.export. No real data."""
import json
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TEXT = ("Chapter 1\n\nSaluton! Mi estas japano. Mi lernas Esperanton kaj legas multe.\n\n"
        "Kie estas la stacidomo? La stacidomo estas tie, apud la parko.\n")
FILES = {
    "fold1": {"name": "Esperanto", "mimeType": "application/vnd.google-apps.folder", "parents": ["root"], "modifiedTime": "2026-11-20T10:00:00Z"},
    "pdf1": {"name": "Lesson book.pdf", "mimeType": "application/pdf", "parents": ["fold1"], "modifiedTime": "2026-11-28T10:00:00Z"},
    "txt1": {"name": "Reading.txt", "mimeType": "text/plain", "parents": ["fold1"], "modifiedTime": "2026-11-27T10:00:00Z", "body": TEXT.encode()},
    "doc1": {"name": "Notes on grammar", "mimeType": "application/vnd.google-apps.document", "parents": ["root"], "modifiedTime": "2026-11-29T10:00:00Z"},
    "img1": {"name": "photo.jpg", "mimeType": "image/jpeg", "parents": ["root"], "modifiedTime": "2026-11-26T10:00:00Z", "body": b"\xff\xd8"},
    "shr1": {"name": "Shared story.txt", "mimeType": "text/plain", "parents": ["zzz"], "shared": True, "modifiedTime": "2026-11-25T10:00:00Z", "body": TEXT.encode()},
    "aud0": {"name": "Esperanto_NewExpress_Audio", "mimeType": "application/vnd.google-apps.folder", "parents": ["media"], "modifiedTime": "2026-10-28T10:00:00Z"},
    "aud2": {"name": "02 Pronunciation 1.mp3", "mimeType": "audio/mpeg", "parents": ["aud0"], "size": "6", "modifiedTime": "2026-10-28T10:00:00Z", "body": b"ID3two"},
    "aud1": {"name": "01 Title.mp3", "mimeType": "audio/mpeg", "parents": ["aud0"], "size": "6", "modifiedTime": "2026-10-28T10:00:00Z", "body": b"ID3one"},
    "aud10": {"name": "10 Lesson 1.mp3", "mimeType": "audio/mpeg", "parents": ["aud0"], "size": "6", "modifiedTime": "2026-10-28T10:00:00Z", "body": b"ID3ten"},
    "song0": {"name": "Music", "mimeType": "application/vnd.google-apps.folder", "parents": ["media"], "modifiedTime": "2026-10-28T10:00:00Z"},
    "song1": {"name": "Song.mp3", "mimeType": "audio/mpeg", "parents": ["song0"], "size": "6", "modifiedTime": "2026-10-28T10:00:00Z", "body": b"ID3sng"},
    "big1": {"name": "Huge.pdf", "mimeType": "application/pdf", "parents": ["root"], "size": str(60 * 1024 * 1024), "modifiedTime": "2026-11-24T10:00:00Z"},
}


def pdf_bytes():
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 595] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"]
    t = "BT /F1 18 Tf 40 520 Td (Leciono unu: Saluton, mi estas japano.) Tj ET"
    objs += [f"<< /Length {len(t)} >>\nstream\n{t}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs):
        offs.append(len(out))
        out += f"{i + 1} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{f:010d} 00000 n \n".encode() for f in offs)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()


FILES["pdf1"]["body"] = pdf_bytes()


def matches(fid, f, q):
    if "mimeType contains 'audio/'" in q and not f["mimeType"].startswith("audio/"):
        return False
    if q.startswith("trashed = false and mimeType = 'application/vnd.google-apps.folder'") and not f["mimeType"].endswith("folder"):
        return False
    if "sharedWithMe = true" in q and not f.get("shared"):
        return False
    m = re.search(r"'([^']*)' in parents", q)
    if m and m.group(1) not in f.get("parents", []):
        return False
    m = re.search(r"name contains '((?:[^'\\]|\\.)*)' and|name contains '((?:[^'\\]|\\.)*)'$", q)
    if m:
        word = (m.group(1) or m.group(2) or "").replace("\\'", "'")
        if word.lower() not in f["name"].lower():
            return False
    return True


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        parts = u.path.split("/")[4:]  # /drive/v3/files/<id>[/export]
        if not parts or parts == [""]:
            hide = ("body", "shared") if "parents" in q.get("fields", "") else ("body", "parents", "shared")
            rows = [{"id": k, **{x: y for x, y in f.items() if x not in hide}}
                    for k, f in FILES.items() if matches(k, f, q.get("q", ""))]
            return self.send(200, {"files": rows})
        f = FILES.get(parts[0])
        if not f:
            return self.send(404, {"error": {"code": 404}})
        if len(parts) == 2 and parts[1] == "export":
            return self.send(200, ("Notes on grammar\n\n" + TEXT).encode(), "text/plain")
        if q.get("alt") == "media":
            return self.send(200, f.get("body", b""), f["mimeType"])
        return self.send(200, {"id": parts[0], **{x: y for x, y in f.items() if x not in ("body", "shared")}})


def serve(port):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    return srv


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8788).serve_forever()
