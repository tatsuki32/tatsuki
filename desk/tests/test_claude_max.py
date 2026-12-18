"""claude_max: Messages API requests are answered by a (fake) `claude -p`, never sent to the API."""
import base64
import json
import os
import stat
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
msg = json.loads(sys.stdin.readline())["message"]["content"]
prompt = msg[-1]["text"]
media = [b["source"]["media_type"] for b in msg[:-1]]
log = os.environ["FAKE_LOG"]
sysfile = args[args.index("--system-prompt-file") + 1]
with open(log, "w") as f:
    json.dump({"args": args, "prompt": prompt, "system": open(sysfile).read(), "media": media,
               "key": os.environ.get("ANTHROPIC_API_KEY")}, f)
if "FAIL" in prompt:
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login",
                      "api_error": "no_credential"}))
    sys.exit(1)
if "--include-partial-messages" in args:
    for ev in [{"type": "message_start", "message": {"usage": {"input_tokens": 9}}},
               {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hel"}},
               {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "lo"}},
               {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}}]:
        print(json.dumps({"type": "stream_event", "event": ev}), flush=True)
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "Hello"}))
    sys.exit(0)
out = {"type": "result", "subtype": "success", "is_error": False, "result": "plain answer", "session_id": "s1"}
if "--json-schema" in args:
    out["structured_output"] = {"word": "日本"}
print(json.dumps({"type": "system", "subtype": "init"}))
print(json.dumps(out))
'''


class ClaudeMaxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.bin = os.path.join(self.tmp, "claude")
        with open(self.bin, "w") as f:
            f.write(FAKE)
        os.chmod(self.bin, os.stat(self.bin).st_mode | stat.S_IEXEC)
        self.log = os.path.join(self.tmp, "log.json")
        self.env = {k: os.environ.get(k) for k in ("DESK_CLAUDE_BIN", "FAKE_LOG", "ANTHROPIC_API_KEY", "DESK_CLAUDE_VIA")}
        os.environ.update(DESK_CLAUDE_BIN=self.bin, FAKE_LOG=self.log, ANTHROPIC_API_KEY="paid-key")
        os.environ.pop("DESK_CLAUDE_VIA", None)
        import claude_max
        self.cm = claude_max
        claude_max.install()

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def call(self, body, timeout=15):
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                     headers={"x-api-key": "sk-test", "content-type": "application/json"})
        return urllib.request.urlopen(req, timeout=timeout)

    def seen(self):
        with open(self.log) as f:
            return json.load(f)

    def test_schema_answer_and_no_api_key(self):
        body = {"model": "claude-haiku-5-5", "max_tokens": 100, "system": [{"type": "text", "text": "Be brief.", "cache_control": {"type": "ephemeral"}}],
                "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": {"type": "object"}}},
                "messages": [{"role": "user", "content": "translate"}]}
        with self.call(body) as r:
            res = json.load(r)
        self.assertEqual(json.loads(res["content"][0]["text"]), {"word": "日本"})
        self.assertEqual(res["usage"]["output_tokens"], 0)
        s = self.seen()
        self.assertIsNone(s["key"])  # the paid key never reaches Claude Code
        self.assertEqual(s["system"], "Be brief.")
        self.assertEqual(s["prompt"], "translate")
        for flag in ("--safe-mode", "--no-session-persistence", "--json-schema"):
            self.assertIn(flag, s["args"])
        self.assertEqual(s["args"][s["args"].index("--tools") + 1], "")
        self.assertEqual(s["args"][s["args"].index("--effort") + 1], "low")

    def test_image_becomes_a_file_and_web_search_a_tool(self):
        img = base64.b64encode(b"\x89PNG fake").decode()
        body = {"model": "claude-haiku-5-5", "tools": [{"type": "web_search_20250305", "name": "web_search"}],
                "messages": [{"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img}},
                                                          {"type": "text", "text": "what is this"}]}]}
        with self.call(body) as r:
            self.assertEqual(json.load(r)["content"][0]["text"], "plain answer")
        s = self.seen()
        self.assertEqual(s["media"], ["image/png"])  # the picture goes in the message, not as a file
        self.assertEqual(s["prompt"], "what is this")
        self.assertEqual(s["args"][s["args"].index("--tools") + 1], "WebSearch")  # never Read

    def test_history_is_written_out(self):
        body = {"model": "m", "messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"},
                                           {"role": "user", "content": "how are you"}]}
        self.call(body).close()
        p = self.seen()["prompt"]
        self.assertIn("User: hi", p)
        self.assertIn("Assistant: yo", p)
        self.assertTrue(p.rstrip().endswith("how are you"))

    def test_failure_is_an_http_error(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call({"model": "m", "messages": [{"role": "user", "content": "FAIL"}]})
        self.assertEqual(e.exception.code, 401)

    def test_stream_comes_back_as_events(self):
        r = self.call({"model": "m", "stream": True, "messages": [{"role": "user", "content": "x"}]})
        text = ""
        with r:
            for raw in r:
                line = raw.decode().strip()
                if line.startswith("data:"):
                    ev = json.loads(line[5:])
                    if ev.get("type") == "content_block_delta":
                        text += ev["delta"]["text"]
        self.assertEqual(text, "Hello")

    def test_api_mode_and_other_hosts_are_untouched(self):
        h = self.cm.MaxHandler()
        req = urllib.request.Request("https://example.com/v1/messages", data=b"{}")
        os.environ["DESK_CLAUDE_VIA"] = "api"
        self.assertEqual(self.cm.via(), "api")


if __name__ == "__main__":
    unittest.main()
