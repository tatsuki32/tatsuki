"""Desk performance log (desk-lighten, 2026-12-25).

`python3 desk/perf.py run` copies the Desk's main data files to a throwaway folder, starts a second Desk server on it
(port 4754, so the real Desk on 4747 and its data are never touched), drives the page in headless Chrome
(desk/perf_probe.mjs) and adds one run to desk/data/perf/log.json: the date, each operation's name and its ms.
`python3 desk/perf.py status` prints the last run. Settings -> Performance shows it (GET /api/perf).
Nothing leaves the Mac.
"""
import glob
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA_DIR") or os.path.join(HERE, "data")
LOG = os.path.join(os.environ.get("PERF_DIR") or os.path.join(DATA, "perf"), "log.json")
KEEP = 200  # runs kept in the log
PORT = 4754


def read():
    try:
        with open(LOG, encoding="utf-8") as f:
            runs = json.load(f)
        return runs if isinstance(runs, list) else []
    except (OSError, ValueError):
        return []


def summarize(probe, at=None):
    """One log entry from the probe's JSON: every operation with its ms, and four headline numbers."""
    ops = []
    if probe.get("quietAt") is not None:
        ops.append({"op": "ready", "ms": probe["quietAt"]})
    sw = [s for s in probe.get("switches") or [] if isinstance(s.get("ms"), (int, float))]
    for s in sw:
        # the time to the next paint plus the longest stall that followed: what a person feels
        stall = max([x[1] for x in s.get("longTasks") or []] or [0])
        ops.append({"op": "switch " + str(s.get("view")), "ms": s["ms"], "stall": stall})
    keys = [k for k in probe.get("search") or [] if isinstance(k, (int, float))]
    for i, k in enumerate(keys):
        ops.append({"op": "search key %d" % (i + 1), "ms": k})
    if probe.get("idleBusyMsPer10s") is not None:
        ops.append({"op": "idle cpu per 10s", "ms": probe["idleBusyMsPer10s"]})
    feel = [max(o["ms"], o.get("stall", 0)) for o in ops if o["op"].startswith("switch ")]
    return {
        "at": at or time.strftime("%Y-%m-%dT%H:%M:%S"),
        "readyMs": probe.get("quietAt"),
        "switchMs": max(feel) if feel else None,
        "keyMs": statistics.median(keys) if keys else None,
        "idleMs": probe.get("idleBusyMsPer10s"),
        "nodes": probe.get("nodes"),
        "ops": ops,
        "hot": [h for h in (probe.get("hotSwitch") or []) if not str(h[0]).startswith(("(idle)", "(program)"))][:10],
        "errors": (probe.get("errors") or [])[:5],
    }


def add(entry):
    runs = (read() + [entry])[-KEEP:]
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    tmp = LOG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(runs, f, ensure_ascii=False, indent=1)
    os.replace(tmp, LOG)
    return entry


def public():
    runs = read()
    last = runs[-1] if runs else None
    return {"last": {k: last.get(k) for k in ("at", "readyMs", "switchMs", "keyMs", "idleMs", "nodes")} if last else None,
            "runs": len(runs)}


def _copy_data(dst):
    """The files the page reads at start: top-level JSON and JS, and docs/. Big folders (recordings, photos) stay behind."""
    for p in glob.glob(os.path.join(DATA, "*.json")) + glob.glob(os.path.join(DATA, "*.js")):
        shutil.copy2(p, dst)
    if os.path.isdir(os.path.join(DATA, "docs")):
        shutil.copytree(os.path.join(DATA, "docs"), os.path.join(dst, "docs"))


def _wait_port(port, secs=20):
    end = time.time() + secs
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), 0.5).close()
            return True
        except OSError:
            time.sleep(0.3)
    return False


def run():
    tmp = tempfile.mkdtemp(prefix="desk-perf-")
    data = os.path.join(tmp, "data")
    os.makedirs(data)
    _copy_data(data)
    env = dict(os.environ, DESK_DATA_DIR=data, DESK_PORT=str(PORT), PERF_TMP=tmp, LIFEOS_DATA=os.path.join(tmp, "lifeos"))  # Life OS writes stay in the copy too
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "server.py")], cwd=HERE, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not _wait_port(PORT):
            raise SystemExit("The test server did not start on %d." % PORT)
        out = os.path.join(tmp, "probe.json")
        r = subprocess.run(["node", os.path.join(HERE, "perf_probe.mjs"), "http://127.0.0.1:%d/" % PORT, out],
                           env=env, capture_output=True, text=True, timeout=240)
        if r.returncode or not os.path.exists(out):
            raise SystemExit("The probe failed: " + (r.stderr or r.stdout)[-400:])
        with open(out, encoding="utf-8") as f:
            return add(summarize(json.load(f)))
    finally:
        srv.terminate()
        try:
            srv.wait(5)
        except subprocess.TimeoutExpired:
            srv.kill()
        shutil.rmtree(tmp, ignore_errors=True)


def _show(e):
    if not e:
        print("Not measured yet. Run: python3 desk/perf.py run")
        return
    print("%s  ready %s ms · slowest switch %s ms · search key %s ms · idle %s ms/10s · %s elements"
          % (e.get("at"), e.get("readyMs"), e.get("switchMs"), e.get("keyMs"), e.get("idleMs"), e.get("nodes")))
    for o in e.get("ops", []):
        print("  %-22s %5s ms%s" % (o["op"], o["ms"], "  (stall %s)" % o["stall"] if o.get("stall") else ""))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "run":
        _show(run())
    elif cmd == "status":
        runs = read()
        _show(runs[-1] if runs else None)
    else:
        raise SystemExit("Usage: python3 desk/perf.py run|status")
