#!/usr/bin/env python3
"""Tatsuki's Desk — Glance (video): turns one 5-minute camera session into numbers, and keeps the gaze model.

The capture app (desk/app/glance.swift, `track`) hands over numbers only: for each camera frame the face's box, its
turn (yaw, pitch, roll), where each pupil sits inside its eye, how open the eyes and the mouth are; the pointer, the
clicks, key and scroll counts, the app in front, and which ninth of the screen changed. No video is ever written.

Where the eyes look on the screen comes from a small linear model (ridge regression) from the eye and head numbers to
a point on the built-in display. It learns from moments when the place looked at is known:
- the 9-point calibration (each dot is clicked while looked at), weight 3;
- every click in a session: people look at what they click, weight 1.
Every 4th click of a session is kept out of the learning and used to measure how far off the model is (cm and degrees).
Nothing here knows "normal" values: the numbers are compared with this person's own earlier ones only.
"""
import json
import math
import os
import statistics
import tempfile
import threading

# cam row: [t, faces, cx, cy, w, h, yaw, pitch, roll, lpx, lpy, rpx, rpy, leftOpen, rightOpen, mouth]
T, N, CX, CY, W, H, YAW, PITCH, ROLL, LPX, LPY, RPX, RPY, LEO, REO, MO = range(16)
LOOK_BEFORE, LOOK_AFTER = 0.3, 0.05  # the eyes are on the target a moment before the click
MAX_SAMPLES, MAX_CALIB = 600, 90
RIDGE = 0.5
MIN_FIT = 6  # samples before the model is used at all
OFF_TURN = 0.45  # radians (~26°): the head turned this far is looking away from the screen
OFF_EDGE = 0.1  # a predicted point this far past the screen's edge (as a share of its size) is off the screen
VIEW_CM = 50.0  # a usual distance from a laptop screen, to turn centimetres into degrees
LOCK = threading.Lock()


def feat(r):
    """The numbers the model reads for one frame, or None when the frame has not one clear face with both pupils."""
    if not isinstance(r, list) or len(r) < 16 or r[N] != 1:
        return None
    if min(r[LPX], r[LPY], r[RPX], r[RPY]) < 0 or r[W] <= 0:
        return None
    return [r[LPX], r[LPY], r[RPX], r[RPY], r[YAW], r[PITCH], r[CX], r[CY], r[W]]


def mean_vec(vs):
    return [sum(v[i] for v in vs) / len(vs) for i in range(len(vs[0]))]


def solve(a, b):
    """Gaussian elimination with partial pivoting. a: n×n, b: n. Returns x or None."""
    n = len(a)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                k = m[r][c] / m[c][c]
                for j in range(c, n + 1):
                    m[r][j] -= k * m[c][j]
    return [m[i][n] / m[i][i] for i in range(n)]


def fit(samples):
    """{"mu","sd","bx","by"} from [{"f","x","y","w"}], or None with too few."""
    samples = [s for s in samples if isinstance(s.get("f"), list) and len(s["f"]) == 9]
    if len(samples) < MIN_FIT:
        return None
    k = 9
    mu = [sum(s["f"][i] for s in samples) / len(samples) for i in range(k)]
    sd = [max(1e-4, math.sqrt(sum((s["f"][i] - mu[i]) ** 2 for s in samples) / len(samples))) for i in range(k)]
    rows = [([1.0] + [(s["f"][i] - mu[i]) / sd[i] for i in range(k)], s["x"], s["y"], s.get("w", 1)) for s in samples]
    n = k + 1
    a = [[0.0] * n for _ in range(n)]
    bx, by = [0.0] * n, [0.0] * n
    for z, x, y, w in rows:
        for i in range(n):
            bx[i] += w * z[i] * x
            by[i] += w * z[i] * y
            for j in range(n):
                a[i][j] += w * z[i] * z[j]
    for i in range(1, n):
        a[i][i] += RIDGE
    cx, cy = solve(a, bx), solve(a, by)
    if cx is None or cy is None:
        return None
    return {"mu": mu, "sd": sd, "bx": cx, "by": cy, "n": len(samples)}


def predict(m, f):
    z = [1.0] + [(f[i] - m["mu"][i]) / m["sd"][i] for i in range(9)]
    return sum(a * b for a, b in zip(z, m["bx"])), sum(a * b for a, b in zip(z, m["by"]))


def click_samples(res, weight=1):
    """One sample per click on the built-in display: the mean face numbers just before it, and where it was (0..1)."""
    d = res.get("display") or {}
    dx, dy, dw, dh = d.get("x", 0), d.get("y", 0), d.get("w") or 0, d.get("h") or 0
    if dw <= 0 or dh <= 0:
        return []
    frames = [(r[T], feat(r)) for r in res.get("cam") or [] if isinstance(r, list) and r]
    out = []
    for c in res.get("clicks") or []:
        if not isinstance(c, list) or len(c) < 3:
            continue
        t, x, y = c[0], c[1], c[2]
        if not (dx <= x <= dx + dw and dy <= y <= dy + dh):
            continue  # on another display
        fs = [f for ft, f in frames if f and t - LOOK_BEFORE <= ft <= t + LOOK_AFTER]
        if fs:
            out.append({"f": [round(v, 4) for v in mean_vec(fs)], "x": round((x - dx) / dw, 4), "y": round((y - dy) / dh, 4), "w": weight, "at": int(t)})
    return out


# ---------- the model's file ----------

def model_path(folder):
    return os.path.join(folder, "gaze-model.json")


def load_model(folder):
    try:
        with open(model_path(folder), encoding="utf-8") as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def save_model(folder, m):
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(m, f)
    os.replace(tmp, model_path(folder))


def remember(m, new, calib=False):
    """Adds samples, keeping the newest (calibration ones apart, so many clicks do not push them out)."""
    old = m.get("samples") or []
    cal = [s for s in old if s.get("w", 1) > 1] + [s for s in new if s.get("w", 1) > 1]
    rest = [s for s in old if s.get("w", 1) <= 1] + [s for s in new if s.get("w", 1) <= 1]
    m["samples"] = cal[-MAX_CALIB:] + rest[-MAX_SAMPLES:]
    if calib:
        m["calibAt"] = max([s["at"] for s in new] or [0])
    return m


# ---------- one session ----------

def runs(flags, ts, min_len=0.0):
    """Episodes of True in a time series: [(start, end)], each at least min_len seconds."""
    out, start = [], None
    for f, t in zip(flags, ts):
        if f and start is None:
            start = t
        if not f and start is not None:
            if t - start >= min_len:
                out.append((start, t))
            start = None
    if start is not None and ts and ts[-1] - start >= min_len:
        out.append((start, ts[-1]))
    return out


def std2(points):
    if len(points) < 2:
        return None
    mx, my = sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)
    return math.sqrt(sum((p[0] - mx) ** 2 + (p[1] - my) ** 2 for p in points) / len(points))


def analyze(res, model):
    """(summary, samples to learn from, accuracy or None). `model` is the stored model dict (samples)."""
    start, end = res.get("start") or 0, res.get("end") or 0
    calib = bool(res.get("calib"))
    cam = [r for r in res.get("cam") or [] if isinstance(r, list) and len(r) >= 2 and start <= r[T] <= end]
    samples = click_samples(res, 3 if calib else 1)
    test = [] if calib else samples[3::4]
    train = [s for i, s in enumerate(samples) if calib or i % 4 != 3]
    prior = model.get("samples") or []
    acc = None
    before = fit(prior + ([] if not test else train))
    d = res.get("display") or {}
    if before and test and d.get("mmw") and d.get("mmh"):
        cms = []
        for s in test:
            px, py = predict(before, s["f"])
            cms.append(math.hypot((px - s["x"]) * d["mmw"] / 10, (py - s["y"]) * d["mmh"] / 10))
        cm = statistics.median(cms)
        acc = {"at": int(start), "cm": round(cm, 1), "deg": round(math.degrees(math.atan(cm / VIEW_CM)), 1), "n": len(cms)}
    m = fit(prior + samples)

    ts = [r[T] for r in cam]
    present = [r[N] >= 1 for r in cam]
    others = sum(1 for r in cam if r[N] > 1)
    gaze, off = [], []
    for r in cam:
        f = feat(r)
        g = predict(m, f) if (m and f) else None
        gaze.append(g)
        turned = r[N] >= 1 and len(r) >= 16 and (abs(r[YAW]) > OFF_TURN or abs(r[PITCH]) > OFF_TURN)
        outside = g is not None and not (-OFF_EDGE <= g[0] <= 1 + OFF_EDGE and -OFF_EDGE <= g[1] <= 1 + OFF_EDGE)
        off.append(bool(r[N] >= 1 and (turned or outside)))
    away = [not p for p in present]
    off_eps = runs(off, ts, 0.5)
    away_eps = runs(away, ts, 2.0)

    on_pts = [g for g, o, p in zip(gaze, off, present) if g and p and not o]
    heat3, heat12 = [0] * 9, [0] * 96
    for gx, gy in on_pts:
        x, y = min(max(gx, 0), 0.9999), min(max(gy, 0), 0.9999)
        heat3[int(y * 3) * 3 + int(x * 3)] += 1
        heat12[int(y * 8) * 12 + int(x * 12)] += 1

    smooth = []
    for i in range(len(gaze)):
        win = [g for g in gaze[max(0, i - 1):i + 2] if g]
        smooth.append(mean_vec(win) if win else None)
    jumps = sum(1 for a, b in zip(smooth, smooth[1:]) if a and b and math.hypot(b[0] - a[0], b[1] - a[1]) > 0.2)

    eo = [(r[LEO] + r[REO]) / 2 for r in cam if len(r) >= 16 and r[N] == 1 and r[LEO] > 0 and r[REO] > 0]
    base = statistics.median(eo) if eo else 0
    closed = [len(r) >= 16 and r[N] == 1 and r[LEO] > 0 and r[REO] > 0 and (r[LEO] + r[REO]) / 2 < 0.55 * base for r in cam]
    blinks = [e for e in runs(closed, ts) if e[1] - e[0] <= 0.45]
    mo = [r[MO] for r in cam if len(r) >= 16 and r[N] == 1 and r[MO] >= 0]
    mbase = statistics.median(mo) if mo else 0
    yawn_flags = [len(r) >= 16 and r[N] == 1 and r[MO] > max(0.45, 3 * mbase) for r in cam]
    yawns = runs(yawn_flags, ts, 1.5)
    pitch = [math.degrees(r[PITCH]) for r in cam if len(r) >= 16 and r[N] == 1]
    fw = [r[W] for r in cam if len(r) >= 16 and r[N] == 1]

    # what was on the screen and done with the hands
    fronts = [f for f in res.get("front") or [] if isinstance(f, list) and len(f) >= 3]
    apps = {}
    for i, f in enumerate(fronts):
        until = fronts[i + 1][0] if i + 1 < len(fronts) else end
        key = f[1] or "(hidden)"
        apps[key] = apps.get(key, {"name": f[2], "secs": 0})
        apps[key]["secs"] += max(0, until - f[0])
    counts = [c for c in res.get("counts") or [] if isinstance(c, list) and len(c) >= 5]
    keys, clicks, scroll = (sum(c[i] for c in counts) for i in (1, 2, 3))
    idle = sum(1 for c in counts if c[4] >= 10)
    scr = [s for s in res.get("screen") or [] if isinstance(s, list) and len(s) >= 10]
    change = [round(sum(s[1 + i] for s in scr) / len(scr), 1) for i in range(9)] if scr else []

    minutes = []
    dur = max(0.0, end - start)
    for k in range(int(math.ceil(dur / 60)) or 0):
        a, b = start + 60 * k, min(end, start + 60 * (k + 1))
        idx = [i for i, t in enumerate(ts) if a <= t < b]
        span = max(1e-6, b - a)
        offs = sum(max(0, min(e, b) - max(s, a)) for s, e in off_eps)
        aways = sum(max(0, min(e, b) - max(s, a)) for s, e in away_eps)
        pts = [gaze[i] for i in idx if gaze[i] and present[i] and not off[i]]
        sp = std2(pts)
        minutes.append({"at": int(a), "offS": round(offs, 1), "offN": sum(1 for s, e in off_eps if a <= s < b), "awayS": round(aways, 1),
                        "onShare": round(max(0.0, 1 - (offs + aways) / span), 3), "blinks": sum(1 for s, e in blinks if a <= s < b),
                        "spread": round(sp, 3) if sp is not None else None,
                        "keys": int(sum(c[1] for c in counts if a <= c[0] < b)), "clicks": int(sum(c[2] for c in counts if a <= c[0] < b)),
                        "switches": sum(1 for f in fronts[1:] if a <= f[0] < b)})
    off_s = sum(e - s for s, e in off_eps)
    away_s = sum(e - s for s, e in away_eps)
    sp_all = std2(on_pts)
    summary = {
        "start": int(start), "end": int(end), "secs": round(dur), "stop": res.get("stop") or "", "calib": calib,
        "frames": len(cam), "faceShare": round(sum(present) / len(cam), 3) if cam else 0, "othersFrames": others,
        "onShare": round(max(0.0, 1 - (off_s + away_s) / dur), 3) if dur else 0,
        "offN": len(off_eps), "offS": round(off_s, 1), "awayN": len(away_eps), "awayS": round(away_s, 1),
        "per10": {"off": round(len(off_eps) * 600 / dur, 1) if dur else 0, "switches": round(max(0, len(fronts) - 1) * 600 / dur, 1) if dur else 0},
        "heat3": heat3, "heat12": heat12, "gazed": bool(m), "spread": round(sp_all, 3) if sp_all is not None else None, "jumps": jumps,
        "blinksPerMin": round(len(blinks) * 60 / dur, 1) if dur else 0, "yawns": len(yawns),
        "pitchDeg": round(statistics.mean(pitch), 1) if pitch else None, "faceW": round(statistics.median(fw), 4) if fw else None,
        "apps": sorted(({"key": k, **v, "secs": round(v["secs"])} for k, v in apps.items()), key=lambda x: -x["secs"])[:8],
        "switches": max(0, len(fronts) - 1), "keys": int(keys), "clicks": int(clicks), "scroll": int(scroll), "idleS": idle,
        "screenChange": change, "clickSamples": len(samples), "minutes": minutes, "acc": acc,
    }
    return summary, samples, acc


def learn(folder, res):
    """Analyses a session and updates the stored model. Returns the summary."""
    with LOCK:
        m = load_model(folder)
        summary, samples, acc = analyze(res, m)
        remember(m, samples, calib=summary["calib"])
        if acc:
            m["acc"] = (m.get("acc") or [])[-199:] + [acc]
        if summary["faceW"]:
            m["faceW"] = ((m.get("faceW") or []) + [summary["faceW"]])[-200:]
        save_model(folder, m)
    return summary


def status(folder):
    m = load_model(folder)
    acc = m.get("acc") or []
    return {"samples": len(m.get("samples") or []), "calibAt": m.get("calibAt") or 0, "acc": acc[-60:],
            "faceW": statistics.median(m["faceW"]) if m.get("faceW") else None}
