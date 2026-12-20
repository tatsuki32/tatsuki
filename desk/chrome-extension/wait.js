// Wait screen. The countdown only runs while this tab is in front.
const raw = location.hash.slice(1);
let url = raw;
try { if (!/^https?:/.test(raw)) url = decodeURIComponent(raw); } catch {}
let left = 0, timer = null;
const $ = (id) => document.getElementById(id);
chrome.runtime.sendMessage({type: "pause-info", url}, (r) => {
  if (!r) return;
  left = r.wait;
  $("site").textContent = r.key;
  $("why").textContent = `You have opened it ${r.opens} times today. Do you still want it?`
    + (r.quits ? ` You closed it ${r.quits} times today.` : "");
  draw();
  timer = setInterval(() => {
    if (document.hidden || left <= 0) return;
    left -= 1; draw();
  }, 1000);
});
function draw() {
  $("n").textContent = left > 0 ? left : "";
  $("open").disabled = left > 0;
  $("open").textContent = left > 0 ? `Open anyway (${left} s)` : "Open anyway";
}
$("quit").onclick = () => chrome.runtime.sendMessage({type: "pause-quit", url});
$("desk").onclick = () => { chrome.runtime.sendMessage({type: "pause-quit", url}); location.href = "http://localhost:4747/"; };
$("open").onclick = () => {
  if (left > 0) return;
  chrome.runtime.sendMessage({type: "pause-open", url}, () => { location.replace(url); });
};
