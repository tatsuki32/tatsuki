/* The Tasks tab (public/index.html). The Mac sends the open tasks of the Desk (desk/secretary_tasks.py) only when they
   change; the phone's changes wait here (kv "taskacts", 2 days) and in the outbox until the Mac applies them once.
   Only the fields below go in or out; titles and notes are text, never markup. */
const S = (v, n) => String(v ?? "").replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, "").slice(0, n);
const DAY = /^\d{4}-\d{2}-\d{2}$/;
export const STATUSES = ["notyet", "doing", "paused", "done", "dropped", "archived"];
export const TASK_ID = /^[\w.-]{1,80}$/;
export const KINDS = ["people", "fixed", "habit", "task"];

function cleanTask(t) {
  if (!t || typeof t !== "object" || !TASK_ID.test(String(t.id || ""))) return null;
  return {
    id: String(t.id), title: S(t.title, 200), status: STATUSES.includes(t.status) ? t.status : "notyet", note: S(t.note, 2000),
    due: DAY.test(t.due) ? t.due : "", plan: DAY.test(t.plan) ? t.plan : "", project: S(t.project, 60), genre: S(t.genre, 60),
    cat: S(t.cat, 60), est: Math.max(0, Math.min(1440, Math.round(+t.est || 0))), first: S(t.first, 200), urgent: !!t.urgent,
    kind: KINDS.includes(t.kind) ? t.kind : "task", kindBy: t.kindBy === "me" ? "me" : "", at: Math.max(0, +t.at || 0),
  };
}

export function cleanTasks(d) {
  d = d && typeof d === "object" ? d : {};
  const name = x => x && typeof x === "object" ? { id: S(x.id, 60), name: S(x.name, 80), emoji: S(x.emoji, 8) } : null;
  return {
    tasks: (Array.isArray(d.tasks) ? d.tasks : []).slice(0, 400).map(cleanTask).filter(Boolean),
    projects: (Array.isArray(d.projects) ? d.projects : []).slice(0, 40).map(name).filter(Boolean),
    genres: (Array.isArray(d.genres) ? d.genres : []).slice(0, 100).map(name).filter(Boolean),
    types: (Array.isArray(d.types) ? d.types : []).slice(0, 80).map(x => S(x, 60)).filter(Boolean),
  };
}

/* {op: "add"|"edit", id, aid, fields} from the phone. aid is the phone's id for this change (sent twice = once). */
export function cleanTaskAct(b, t) {
  if (!b || typeof b !== "object" || !["add", "edit"].includes(b.op) || !TASK_ID.test(String(b.id || ""))) return null;
  if (!/^[a-z0-9]{6,24}$/.test(String(b.aid || ""))) return null;
  const f = b.fields && typeof b.fields === "object" ? b.fields : {}, o = {};
  if ("title" in f && S(f.title, 200).trim()) o.title = S(f.title, 200).trim();
  if ("note" in f) o.note = S(f.note, 4000);
  if ("status" in f && STATUSES.includes(f.status)) o.status = f.status;
  for (const k of ["due", "plan"]) if (k in f) o[k] = DAY.test(f[k]) ? f[k] : "";
  for (const k of ["project", "genre", "cat"]) if (k in f) o[k] = S(f[k], 60);
  if ("est" in f) o.est = Math.max(0, Math.min(1440, Math.round(+f.est || 0)));
  if ("urgent" in f) o.urgent = !!f.urgent;
  if ("kind" in f) o.kind = KINDS.includes(f.kind) ? f.kind : "";
  if (b.op === "add" && !o.title) return null;
  if (b.op === "edit" && !Object.keys(o).length) return null;
  return { op: b.op, id: String(b.id), aid: String(b.aid), fields: o, at: t };
}
