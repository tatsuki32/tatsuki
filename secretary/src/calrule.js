/* Repeating events, worked out in the event's own time zone (so 9:00 stays 9:00 when summer time begins).
   A "local" number here is the wall clock written as if it were UTC. Covers what Google writes: DAILY, WEEKLY with BYDAY, MONTHLY
   (by date, BYMONTHDAY, or the nth weekday), YEARLY, with INTERVAL, COUNT, UNTIL. Anything stranger shows only its first time. */
export const DAY = 86400000;
const WD = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];
const fmts = new Map(), offs = new Map();

export function zoneOk(tz) { try { new Intl.DateTimeFormat("en-US", { timeZone: tz }); return true; } catch (e) { return false; } }
function offAt(tz, t) {  // ms east of UTC at the moment t
  let f = fmts.get(tz);
  if (!f) fmts.set(tz, f = new Intl.DateTimeFormat("en-US", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" }));
  const p = {};
  for (const x of f.formatToParts(t)) p[x.type] = +x.value;
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) - Math.floor(t / 1000) * 1000;
}
function dayOff(tz, d) {  // the same, remembered for each UTC midnight: a year of a daily event asks Intl once a day, not once an event
  const k = tz + d;
  let v = offs.get(k);
  if (v === undefined) { if (offs.size > 20000) offs.clear(); offs.set(k, v = offAt(tz, d * DAY)); }
  return v;
}
export function offset(tz, t) {
  const d = Math.floor(t / DAY), a = dayOff(tz, d), b = dayOff(tz, d + 1);
  return a === b ? a : offAt(tz, t);
}
export const toLocal = (t, tz) => t + offset(tz, t);
export function toUtc(l, tz) {
  const a = l - offset(tz, l), b = l - offset(tz, a);
  return b;
}
export const dateOf = l => new Date(l).toISOString().slice(0, 10);
export const dateMs = s => Date.parse(s + "T00:00:00Z");

export function parseRule(s) {
  const r = {};
  for (const p of String(s || "").replace(/^RRULE:/i, "").split(";")) { const i = p.indexOf("="); if (i > 0) r[p.slice(0, i).toUpperCase()] = p.slice(i + 1).toUpperCase(); }
  return r.FREQ ? r : null;
}
function until(v, tz, ad) {  // a local number: the last moment that still counts
  const m = /^(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)(Z)?)?$/.exec(v || "");
  if (!m) return Infinity;
  const d = Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
  if (!m[4]) return d + DAY - 1;
  return m[7] && !ad ? toLocal(d, tz) : d;
}
const tod = l => ((l % DAY) + DAY) % DAY;
function inMonth(y, m, r, start) {
  const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate(), at = d => Date.UTC(y, m, d) + tod(start), out = [];
  if (r.BYDAY) {
    for (const b of r.BYDAY.split(",")) {
      const x = /^([+-]?\d+)?(SU|MO|TU|WE|TH|FR|SA)$/.exec(b);
      if (!x) continue;
      const all = [];
      for (let d = 1; d <= last; d++) if (new Date(Date.UTC(y, m, d)).getUTCDay() === WD.indexOf(x[2])) all.push(d);
      const n = +(x[1] || r.BYSETPOS || 0);
      for (const d of n ? [n > 0 ? all[n - 1] : all[all.length + n]] : all) if (d) out.push(at(d));
    }
  } else for (const v of r.BYMONTHDAY ? r.BYMONTHDAY.split(",") : [new Date(start).getUTCDate()]) {
    const d = +v < 0 ? last + 1 + +v : +v;
    if (d >= 1 && d <= last) out.push(at(d));
  }
  return [...new Set(out)].sort((a, b) => a - b);
}

/* the local start times in [lo, hi) of a series that begins at the local time `start` */
export function times(start, rule, tz, lo, hi, ad = false) {
  const r = parseRule(rule), one = start >= lo && start < hi ? [start] : [];
  if (!r || !["DAILY", "WEEKLY", "MONTHLY", "YEARLY"].includes(r.FREQ)) return one;
  const step = Math.max(1, +r.INTERVAL || 1), count = +r.COUNT || Infinity, end = Math.min(hi, until(r.UNTIL, tz, ad) + 1), out = [];
  const s0 = new Date(start), y0 = s0.getUTCFullYear(), m0 = s0.getUTCMonth(), day0 = start - tod(start), wk = r.WKST === "SU" ? 0 : 1;
  const week0 = day0 - ((s0.getUTCDay() - wk + 7) % 7) * DAY, by = (r.BYDAY || "").split(",").map(d => WD.indexOf(d.slice(-2))).filter(d => d >= 0);
  const months = (r.BYMONTH || "").split(",").map(Number).filter(Boolean);
  const unit = { DAILY: DAY, WEEKLY: 7 * DAY, MONTHLY: 31 * DAY, YEARLY: 366 * DAY }[r.FREQ] * step;
  let n = 0, i = count === Infinity ? Math.max(0, Math.floor((lo - start) / unit) - 1) : 0;  // no COUNT: begin near lo
  for (let guard = 0; guard < 20000; guard++, i++) {
    let c = [], at;
    if (r.FREQ === "DAILY") { at = start + i * step * DAY; c = !by.length || by.includes(new Date(at).getUTCDay()) ? [at] : []; }
    else if (r.FREQ === "WEEKLY") {
      at = week0 + i * step * 7 * DAY;
      c = (by.length ? by : [s0.getUTCDay()]).map(d => at + ((d - wk + 7) % 7) * DAY + tod(start)).sort((a, b) => a - b);
    } else if (r.FREQ === "MONTHLY") { at = Date.UTC(y0, m0 + i * step, 1); const d = new Date(at); c = inMonth(d.getUTCFullYear(), d.getUTCMonth(), r, start); }
    else { at = Date.UTC(y0 + i * step, 0, 1); for (const m of months.length ? months : [m0 + 1]) c.push(...inMonth(y0 + i * step, m - 1, r, start)); }
    if (at >= end && at > start) break;
    for (const x of c) {
      if (x < start) continue;
      if (x >= end || ++n > count) return out;
      if (x >= lo) out.push(x);
    }
  }
  return out;
}
