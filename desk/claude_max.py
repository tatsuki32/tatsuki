#!/usr/bin/env python3
"""Tatsuki's Desk — the Desk's Claude calls go through Claude Code (the person's Max plan), not the paid API.

2026-12-18, the person's wish: "the API is charged per call and is expensive; use Max instead". Every Desk module
that talks to Claude builds a Messages API request to api.anthropic.com/v1/messages with urllib. `install()` puts a
handler in urllib's global opener: such a request never leaves the Mac as an API call. It is turned into one
`claude -p` run (Claude Code in print mode, signed in with the Max plan) and the answer comes back in the shape of a
Messages API response, so the callers do not change. Other addresses go out as before.

  - signed in with a long-lived token from `claude setup-token`, kept in the keychain (service tatsuki-desk-claude,
    account oauth) and given to the run as CLAUDE_CODE_OAUTH_TOKEN. ANTHROPIC_API_KEY is taken out of the run's
    environment, so Claude Code can never fall back to the paid key.
  - the run has no CLAUDE.md, hooks, plugins or MCP (--safe-mode), no saved session (--no-session-persistence:
    the AI notebook and the mind notes read ~/.claude/projects and must not see these runs), its own system prompt,
    and no tool but WebSearch (only when the request asks for web_search). Images and PDFs go into the run's own
    message as base64 blocks (--input-format stream-json), so no file tool is ever needed: text written inside a
    picture cannot make the run read other files on this Mac. Structured output uses --json-schema.
  - stream: true is answered as Server-Sent Events from `--output-format stream-json --include-partial-messages`.
  - usage is reported as 0 tokens: nothing is charged, so the Desk's monthly dollar caps do not stop anything.
  - the cloud parts (Workers on Cloudflare, Apps Script) cannot run Claude Code and still use their own keys.

  DESK_CLAUDE_VIA=api   sends requests to the API as before (for a test, or if Max is not wanted)

  python3 desk/claude_max.py status   is the token there, is the claude command there
  python3 desk/claude_max.py test     one short call through Max
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from email.message import Message

KEYCHAIN = ("tatsuki-desk-claude", "oauth")
HOST = "api.anthropic.com"
SLOTS = threading.BoundedSemaphore(int(os.environ.get("DESK_CLAUDE_SLOTS") or 2))  # each run is a Node process
DEFAULT_SYSTEM = "You are a helpful assistant. Answer the request directly."
EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp", "application/pdf": ".pdf"}
_tok_cache = {"v": None, "at": 0}


def via():
    return (os.environ.get("DESK_CLAUDE_VIA") or "max").strip().lower()


def cli():
    """The claude command. launchd's PATH often lacks ~/.local/bin."""
    env = os.environ.get("DESK_CLAUDE_BIN")
    if env:
        return env
    found = shutil.which("claude")
    if found:
        return found
    for p in ("~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"):
        p = os.path.expanduser(p)
        if os.path.exists(p):
            return p
    return None


def oauth_token():
    """The long-lived Max token, read from the keychain at most every 5 minutes. Never written to a file or a log."""
    v = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    if v:
        return v
    if os.environ.get("DESK_CLAUDE_BIN"):
        return None  # tests use a fake command and never touch the keychain
    if time.time() - _tok_cache["at"] < 300:
        return _tok_cache["v"]
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN[0], "-a", KEYCHAIN[1], "-w"],
                             capture_output=True, text=True, timeout=30)
        _tok_cache["v"] = out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, subprocess.SubprocessError):
        _tok_cache["v"] = None
    _tok_cache["at"] = time.time()
    return _tok_cache["v"]


# ---- the request: Messages API body -> one prompt, files and flags

def _blocks(content):
    """(text, media blocks) of a message. Images and PDFs stay base64 blocks and go into the run's own message:
    the run never gets a file tool, so text written inside a picture cannot make it read other files."""
    if isinstance(content, str):
        return content, []
    parts, media = [], []
    for b in content or []:
        t = b.get("type")
        if t == "text":
            parts.append(b.get("text") or "")
        elif t in ("image", "document"):
            src = b.get("source") or {}
            if src.get("type") == "base64":
                media.append({"type": t, "source": {"type": "base64", "media_type": src.get("media_type"),
                                                     "data": src.get("data") or ""}})
            elif src.get("type") == "text":
                parts.append(src.get("data") or "")
            elif src.get("type") == "url":
                parts.append(f"[{t} at {src.get('url')}]")
        elif t == "tool_result":
            c = b.get("content")
            parts.append(c if isinstance(c, str) else _blocks(c)[0])
    return "\n".join(p for p in parts if p), media


def build(body, tmp=None):
    """(the run's one user message as stream-json, system, flags)."""
    msgs = body.get("messages") or []
    lines, media = [], []
    for m in msgs:
        text, mb = _blocks(m.get("content"))
        media += mb
        lines.append((m.get("role") or "user", text))
    if len(lines) == 1 and lines[0][0] == "user":
        prompt = lines[0][1]
    else:
        prefill = lines.pop()[1] if lines and lines[-1][0] == "assistant" else None
        last = lines.pop()[1] if lines and lines[-1][0] == "user" else ""
        earlier = "\n\n".join(f"{'User' if r == 'user' else 'Assistant'}: {t}" for r, t in lines)
        prompt = (f"The conversation so far:\n\n{earlier}\n\n---\nReply as the assistant to the user's last message:\n\n{last}"
                  if earlier else last)
        if prefill:
            prompt += f"\n\n(Begin your reply with exactly: {prefill})"
    system = body.get("system")
    if isinstance(system, list):
        system = "\n\n".join(b.get("text") or "" for b in system if b.get("type") == "text")
    tools = []
    if any((t.get("type") or "").startswith("web_search") or t.get("name") == "web_search" for t in body.get("tools") or []):
        tools.append("WebSearch")
    oc = body.get("output_config") or {}
    fmt = oc.get("format") or body.get("output_format") or {}
    user = {"type": "user", "message": {"role": "user", "content": media + [{"type": "text", "text": prompt or "."}]}}
    return json.dumps(user, ensure_ascii=False) + "\n", (system or DEFAULT_SYSTEM), {
        "model": body.get("model"), "tools": tools, "media": bool(media),
        "schema": fmt.get("schema") if fmt.get("type") == "json_schema" else None,
        "effort": oc.get("effort"), "stream": bool(body.get("stream"))}


def command(sysfile, tmp, opts):
    # only WebSearch is ever turned on; no file, shell or fetch tool, whatever the request holds
    cmd = [cli(), "-p", "--safe-mode", "--no-session-persistence", "--system-prompt-file", sysfile,
           "--tools", ",".join(opts["tools"]), "--permission-prompts", "none", "--input-format", "stream-json"]
    if opts["tools"]:
        cmd += ["--allowedTools", ",".join(opts["tools"])]
    if opts["model"]:
        cmd += ["--model", opts["model"]]
    if opts["effort"] in ("low", "medium", "high", "xhigh", "max"):
        cmd += ["--effort", opts["effort"]]
    if opts["schema"]:
        cmd += ["--json-schema", json.dumps(opts["schema"], ensure_ascii=False)]
    cmd += ["--output-format", "stream-json", "--verbose"] + (["--include-partial-messages"] if opts["stream"] else [])
    return cmd


def environment():
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    tok = oauth_token()
    if tok:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = tok
    env.setdefault("HOME", os.path.expanduser("~"))
    env["PATH"] = env.get("PATH", "/usr/bin:/bin") + ":" + os.path.expanduser("~/.local/bin") + ":/opt/homebrew/bin"
    return env


# ---- the answer: claude's JSON -> a Messages API response

def _error(url, result):
    """An HTTPError like the API's, so the callers' handling (retry later, stop) stays right."""
    text = str(result.get("result") or result.get("api_error") or "Claude Code failed")
    low = text.lower()
    if "log" in low and ("in" in low or "auth" in low) or "authenticat" in low or result.get("api_error") == "no_credential":
        code, kind = 401, "authentication_error"
    elif "limit" in low or "rate" in low or "usage" in low:
        code, kind = 429, "rate_limit_error"
    else:
        code, kind = 529, "overloaded_error"
    body = json.dumps({"type": "error", "error": {"type": kind, "message": text[:300]}}).encode()
    hdrs = Message()
    hdrs["content-type"] = "application/json"
    return urllib.error.HTTPError(url, code, kind, hdrs, io.BytesIO(body))


def message(result, opts):
    if opts["schema"] and result.get("structured_output") is not None:
        text = json.dumps(result["structured_output"], ensure_ascii=False)
    else:
        text = result.get("result") or ""
    return {"id": "msg_max_" + str(result.get("session_id") or int(time.time())), "type": "message", "role": "assistant",
            "model": opts["model"], "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn", "stop_sequence": None, "via": "claude-max",
            "usage": {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}


def _response(fp, url):
    hdrs = Message()
    hdrs["content-type"] = "text/event-stream" if not isinstance(fp, io.BytesIO) else "application/json"
    r = urllib.response.addinfourl(fp, hdrs, url, 200)
    r.msg = "OK"
    return r


class _Events:
    """A file-like stream of SSE lines read from a running `claude -p --output-format stream-json`."""

    def __init__(self, proc, tmp, opts, url):
        self.proc, self.tmp, self.opts, self.url = proc, tmp, opts, url
        self.it = self._lines()
        self.buf = b""
        self.closed = False

    def _sse(self, ev):
        return f"event: {ev.get('type')}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()

    def _lines(self):
        sent = False
        try:
            for raw in self.proc.stdout:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                if d.get("type") == "stream_event":
                    ev = d.get("event") or {}
                    if ev.get("type") == "message_start":
                        ev = {**ev, "message": {**(ev.get("message") or {}), "usage": {"input_tokens": 0, "output_tokens": 0}}}
                    elif ev.get("type") == "message_delta":
                        ev = {**ev, "usage": {"output_tokens": 0}}
                    sent = True
                    for line in self._sse(ev).splitlines(keepends=True):
                        yield line
                elif d.get("type") == "result" and d.get("is_error"):
                    for line in self._sse({"type": "error", "error": {"type": "overloaded_error",
                                                                       "message": str(d.get("result"))[:300]}}).splitlines(keepends=True):
                        yield line
            if not sent:
                for line in self._sse({"type": "error", "error": {"type": "overloaded_error",
                                                                   "message": "Claude Code gave no answer"}}).splitlines(keepends=True):
                    yield line
        finally:
            self.close()

    def __iter__(self):
        for line in self.it:
            yield line

    def readline(self, *a):
        return next(self.it, b"")

    def read(self, n=-1):
        if n is None or n < 0:
            return self.buf + b"".join(self.it)
        while len(self.buf) < n:
            line = next(self.it, None)
            if line is None:
                break
            self.buf += line
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def close(self):
        self.closed = True
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        if self.proc:
            try:
                self.proc.wait(timeout=5)
            except subprocess.SubprocessError:
                pass
            self.proc.stdout.close()
            self.proc = None
            SLOTS.release()
        shutil.rmtree(self.tmp, ignore_errors=True)


def run(body, url="https://api.anthropic.com/v1/messages", timeout=None):
    """One Messages API request answered by Claude Code. Returns a urllib response; raises HTTPError or URLError."""
    if not cli():
        raise urllib.error.URLError("The claude command is not on this Mac (Claude Code)")
    tmp = tempfile.mkdtemp(prefix="desk-claude-")
    try:
        prompt, system, opts = build(body, tmp)
        sysfile = os.path.join(tmp, "system.txt")
        with open(sysfile, "w", encoding="utf-8") as f:
            f.write(system)
        cmd = command(sysfile, tmp, opts)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    # Claude Code starts in a few seconds; a caller's short timeout (made for the API) would cut it off
    limit = max(float(timeout or 0) * 2, 90.0)
    SLOTS.acquire()
    if opts["stream"]:
        try:
            proc = subprocess.Popen(cmd, cwd=tmp, env=environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL)
            proc.stdin.write(prompt.encode("utf-8"))
            proc.stdin.close()
        except OSError as e:
            SLOTS.release()
            shutil.rmtree(tmp, ignore_errors=True)
            raise urllib.error.URLError(f"Claude Code did not start: {e}") from None
        return _response(_Events(proc, tmp, opts, url), url)
    try:
        out = subprocess.run(cmd, cwd=tmp, env=environment(), input=prompt, capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        raise urllib.error.URLError("timed out waiting for Claude Code") from None
    except OSError as e:
        raise urllib.error.URLError(f"Claude Code did not start: {e}") from None
    finally:
        SLOTS.release()
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        result = [d for d in map(_json_line, out.stdout.splitlines()) if d.get("type") == "result"][-1]
    except IndexError:
        raise _error(url, {"result": "Claude Code gave no answer"}) from None
    if result.get("is_error") or result.get("subtype") not in (None, "success"):
        raise _error(url, result)
    return _response(io.BytesIO(json.dumps(message(result, opts), ensure_ascii=False).encode("utf-8")), url)


def _json_line(line):
    try:
        d = json.loads(line)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


class MaxHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        # full_url, not host: a proxy (ProxyHandler) rewrites req.host to the proxy's address
        u = urllib.parse.urlsplit(req.full_url)
        if via() != "api" and u.hostname == HOST and u.path.rstrip("/") == "/v1/messages" and req.data:
            try:
                body = json.loads(req.data)
            except ValueError:
                body = None
            if isinstance(body, dict):
                return run(body, req.full_url, getattr(req, "timeout", None))
        return super().https_open(req)


def install():
    """Once per process: urllib.request.urlopen (and every opener built from it) answers the Messages API with Max."""
    cur = getattr(urllib.request, "_opener", None)
    if cur is not None and any(isinstance(h, MaxHandler) for h in cur.handlers):
        return
    urllib.request.install_opener(urllib.request.build_opener(MaxHandler))


def status():
    return {"via": via(), "claude": bool(cli()), "token": bool(oauth_token())}


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "status":
        print(json.dumps(status()))
        return 0
    if cmd == "test":
        install()
        body = {"model": "claude-haiku-5-5", "max_tokens": 50, "messages": [{"role": "user", "content": "Say OK in one word."}]}
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json"})
        t = time.time()
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                res = json.load(r)
        except urllib.error.HTTPError as e:
            print(f"failed ({e.code}): {e.read().decode('utf-8', 'replace')[:300]}")
            return 1
        print(f"{res['content'][0]['text']!r} via {res.get('via')} in {time.time() - t:.1f}s")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
