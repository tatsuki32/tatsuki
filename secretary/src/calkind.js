/* What an event looks like in the Calendar: the same rules as desk/secretary.py (cal_kind, cal_icon, cal_role, cal_check).
   test/cal.test.mjs runs both on the same titles, so they cannot drift apart. */
const FIX = /booked|reservation|flight|appointment|interview|exam|deadline|予約|面接|試験|締め?切/i;
const CARE = /walk|\brun\b|stretch|yoga|gym|workout|sleep|wind[- ]down|worry|\bbreak\b|\brest\b|lunch|breakfast|dinner|\bmeal|shower|bath|meditat|journal|money|散歩|休憩|寝る|ご飯|昼食|夕食|朝食|風呂|瞑想/i;
const ICONS = [["moon", /sleep|wind[- ]down|bedtime|寝る/i], ["cloud", /worry|心配/i], ["sun", /walk|\brun\b|morning|sunrise|outside|散歩/i],
  ["meal", /dinner|lunch|breakfast|\bmeal|\beat\b|cafe|restaurant|ご飯|昼食|夕食|朝食/i],
  ["coin", /money|spend|budget|invoice|\btax|\bpay\b|\bbank|お金|支払/i], ["chat", /repl|message|\bmail|inbox|\bchat|\bdm\b|返信|連絡/i],
  ["phone", /\bcall\b|phone|contact|電話/i], ["camera", /photo|camera|shoot|\bfilm|\breel|写真|撮影/i],
  ["book", /\bread|study|learn|lesson|esperanto|english|anki|cards|勉強|読む/i],
  ["laptop", /write|\bcode|build|draft|\bplan|review|blog|proposal|report|slides|書く/i], ["cup", /\btea\b|coffee|\bbreak\b|\brest\b|休憩/i]];
const OFF = /\bplay day\b|\bday off\b|\brest day\b|休みの日|オフの日/i;
const TODO = /^(replies|reply|messages?|evening contact|contact|e-?mail|inbox|pick|plan|decide|check)\b|replies \+ messages|返信|連絡/i;
const SLEEP = /\bsleep|\bzzz\b|\bbed\b|bedtime|wind[- ]down|寝る|睡眠/i;
export const SKIP = /^10 min get ready$/i;

export const kindOf = (t, meet, place, mine) => meet || place || mine === false || FIX.test(t) ? "fix" : CARE.test(t) ? "care" : "flex";
export function iconOf(t, k, meet, place) {
  if (meet) return "video";
  const hit = ICONS.find(x => x[1].test(t));
  return hit ? hit[0] : k === "fix" ? (place ? "pin" : "people") : k === "care" ? "spark" : "check";
}
export function roleOf(t, meet, place) {
  if (meet || place) return "";
  const s = String(t || "").trim().replace(/^[^\p{L}\p{N}_]+/u, "");
  return TODO.test(s) ? "todo" : OFF.test(s) ? "off" : "";
}
export const checkOf = (t, k, meet, place, mine) => k !== "fix" && !meet && !place && mine !== false && !SLEEP.test(t);
