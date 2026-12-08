// ==UserScript==
// @name         Tatsuki Focus
// @description  iPhone Safari: no video, no shopping. Night = Wikipedia only. SNS and adult sites blocked. News only in chosen genres.
// @version      1.3.0
// @match        *://*/*
// @run-at       document-start
// @noframes
// ==/UserScript==

/*
  iPhone の Safari 用（Userscripts アプリ、無料）。入れ方と鍵のかけ方は README.md。
  - 夜（NIGHT_FROM〜NIGHT_TO、iPhone の時計＝いる場所の時刻）は Wikipedia 以外を開くと Wikipedia へ戻す
  - SNS とアダルトのサイトは一日中ブロック
  - 動画は全部のサイトで消す（画像は残す）。Google の検索は動画・ショート・ショッピング・広告を消す
  - いいね・シェア・ランキング・おすすめの欄を消す
  - ニュースのサイトの記事は ALLOW_GENRES の言葉がある記事だけ通す
  - 右下の ✂ で、押した所をその場で消す（サイトごとに覚える）
  - 右下の ✎ で、決めた文を入力欄に入れる
*/

const CONFIG = {
  NIGHT_FROM: 20, // 20:00 から
  NIGHT_TO: 5,    // 翌 5:00 まで
  NIGHT_HOME: "https://ja.wikipedia.org/wiki/Portal:%E6%AD%B4%E5%8F%B2", // 夜に戻す先（歴史のポータル）
  HIDE_MEDIA: true,
  HIDE_COUNTS: true,
  NEWS_FILTER: true,
  ERASER: true,
  SNIPPETS: [
    "ありがとうございます。確認して、あとでお返事します。",
    "Thank you! I'll check and get back to you soon.",
    "今は手が離せないので、明日の朝に返します。",
  ],

  // 一日中ブロック（サブドメインも含む）
  SNS: [
    "youtube.com", "youtu.be", "youtube-nocookie.com",
    "x.com", "twitter.com", "instagram.com", "facebook.com", "fb.com",
    "threads.net", "threads.com", "tiktok.com", "reddit.com", "pinterest.com",
    "snapchat.com", "twitch.tv", "bilibili.com", "nicovideo.jp", "linkedin.com",
    "tumblr.com", "vk.com", "weibo.com", "douyin.com", "kick.com", "9gag.com",
  ],
  ADULT_WORDS: [
    "porn", "xvideos", "xnxx", "xhamster", "redtube", "youporn", "hentai",
    "onlyfans", "fanza", "dmm.co.jp", "javhub", "jav", "xxx", "erog", "nsfw", "chaturbate", "stripchat",
  ],

  // ここは画像も動画も消さない（使えなくなるので）
  KEEP_MEDIA: [
    "google.com", "google.co.jp", "googleusercontent.com", "gstatic.com",
    "apple.com", "icloud.com", "wise.com", "grab.com", "translate.google.com",
    "localhost", "tany.im",
  ],

  // ニュースとして絞るサイト
  NEWS: [
    "news.yahoo.co.jp", "nhk.or.jp", "asahi.com", "mainichi.jp", "yomiuri.co.jp",
    "nikkei.com", "sankei.com", "tokyo-np.co.jp", "jiji.com", "kyodonews.jp", "47news.jp",
    "bbc.com", "bbc.co.uk", "reuters.com", "apnews.com", "cnn.com", "nytimes.com",
    "theguardian.com", "aljazeera.com", "washingtonpost.com", "ft.com", "bloomberg.com",
    "economist.com", "dw.com", "france24.com", "news.google.com", "huffpost.com",
    "vnexpress.net", "tuoitre.vn", "japantimes.co.jp", "nippon.com",
  ],
  // この言葉が題・URL・記事の分類にあれば通す（戦争・政治・災害・文化・研究・哲学・言語学と語学）
  ALLOW_GENRES: {
    war: ["戦争", "紛争", "軍事", "侵攻", "停戦", "空爆", "ミサイル", "ウクライナ", "ガザ", "war", "conflict", "military", "ceasefire", "invasion", "airstrike", "missile"],
    politics: ["政治", "選挙", "国会", "政府", "首相", "大統領", "外交", "議会", "政党", "politic", "election", "government", "parliament", "president", "diplomac", "congress", "minister"],
    disaster: ["災害", "地震", "津波", "台風", "豪雨", "洪水", "噴火", "火災", "被災", "避難", "disaster", "earthquake", "tsunami", "typhoon", "hurricane", "flood", "eruption", "wildfire", "evacuat"],
    culture: ["文化", "芸術", "歴史", "宗教", "文学", "伝統", "世界遺産", "博物館", "culture", "arts", "history", "religion", "literature", "heritage", "museum"],
    research: ["研究", "科学", "学術", "論文", "大学", "発見", "research", "science", "study", "scientist", "university", "discover"],
    philosophy: ["哲学", "思想", "倫理", "philosoph", "ethic"],
    language: ["言語", "言葉", "語学", "言語学", "方言", "翻訳", "外国語", "linguist", "language", "dialect", "translation"],
  },
};

// ---------- 判定（ここは画面に触らないので試験できる） ----------

function hostIs(host, list) {
  host = host.toLowerCase();
  return list.some((d) => host === d || host.endsWith("." + d));
}

function isNight(date, from = CONFIG.NIGHT_FROM, to = CONFIG.NIGHT_TO) {
  const h = date.getHours();
  return from > to ? h >= from || h < to : h >= from && h < to;
}

function isWikipedia(host) {
  return hostIs(host, ["wikipedia.org", "wikimedia.org", "wiktionary.org"]);
}

function isAdult(url) {
  const s = url.toLowerCase();
  return CONFIG.ADULT_WORDS.some((w) => {
    if (w.length <= 3) return new RegExp("(^|[^a-z])" + w + "([^a-z]|$)").test(s);
    return s.includes(w);
  });
}

function nightTarget(url) {
  // 夜に検索しようとした言葉があれば、それを Wikipedia で探す
  try {
    const u = new URL(url);
    const q = u.searchParams.get("q") || u.searchParams.get("p") || u.searchParams.get("query");
    if (q) return "https://ja.wikipedia.org/w/index.php?search=" + encodeURIComponent(q);
  } catch (e) {}
  return CONFIG.NIGHT_HOME;
}

function genreOf(text) {
  const s = text.toLowerCase();
  for (const [g, words] of Object.entries(CONFIG.ALLOW_GENRES)) {
    if (words.some((w) => s.includes(w.toLowerCase()))) return g;
  }
  return null;
}

// どうするかを1つ返す：{ act: "ok" | "night" | "block", why, to }
function decide(url, date) {
  let u;
  try { u = new URL(url); } catch (e) { return { act: "ok" }; }
  if (!/^https?:$/.test(u.protocol)) return { act: "ok" };
  const host = u.hostname;
  if (isAdult(host + u.pathname)) return { act: "block", why: "adult" };
  if (isNight(date) && !isWikipedia(host)) return { act: "night", to: nightTarget(url) };
  if (hostIs(host, CONFIG.SNS)) return { act: "block", why: "sns" };
  return { act: "ok" };
}

// 検索欄の近道：「t en ここ」「m serendipity」「w 明治維新」「s ADHD focus」「pdf 〜」
const LANGS = { ja: "日本語", en: "English", ru: "Русский", es: "Español", eo: "Esperanto", vi: "Tiếng Việt", zh: "中文", ko: "한국어", fr: "Français", ar: "العربية" };
const isJa = (t) => /[\u3040-\u30ff\u4e00-\u9fff]/.test(t);
function translateUrl(text, to) {
  to = to || (isJa(text) ? "en" : "ja");
  return "https://translate.google.com/?sl=auto&tl=" + to + "&text=" + encodeURIComponent(text) + "&op=translate";
}
function meaningUrl(word) {
  return "https://" + (isJa(word) ? "ja" : "en") + ".wiktionary.org/w/index.php?search=" + encodeURIComponent(word);
}
const HELP = [
  ["t ここ", "Translate (JA→EN, others→JA)"],
  ["t ru 本", "Translate into: ja en ru es eo vi zh ko fr ar"],
  ["m word", "Meaning & origin (Wiktionary)"],
  ["w 明治維新", "Wikipedia"],
  ["s topic", "Papers (Google Scholar)"],
  ["pdf topic", "PDFs only"],
  ["?", "Show this list"],
];
function helpHtml() {
  return '<div style="font:14px/1.6 -apple-system,sans-serif;color:#f2f2f4;background:#26282d;border:1px solid #444;border-radius:12px;padding:12px 16px;margin:8px 12px">' +
    '<div style="font-weight:700;margin-bottom:4px">Search shortcuts</div>' +
    HELP.map(([k, v]) => '<div style="display:flex;gap:12px"><code style="flex:none;width:88px;color:#d9b45a">' + k + '</code><span style="color:#a0a1aa">' + v + "</span></div>").join("") +
    "</div>";
}

function searchShortcut(q) {
  q = (q || "").trim().replace(/\u3000/g, " ");
  let m;
  if ((m = q.match(/^(?:t|訳)\s+([a-z]{2})\s+(.+)$/i)) && LANGS[m[1].toLowerCase()]) return translateUrl(m[2], m[1].toLowerCase());
  if ((m = q.match(/^(?:t|訳)\s+(.+)$/i))) return translateUrl(m[1]);
  if ((m = q.match(/^(?:m|意味|語源)\s+(.+)$/i))) return meaningUrl(m[1]);
  if ((m = q.match(/^(?:w|wiki)\s+(.+)$/i))) return "https://" + (isJa(m[1]) ? "ja" : "en") + ".wikipedia.org/w/index.php?search=" + encodeURIComponent(m[1]);
  if ((m = q.match(/^(?:s|論文)\s+(.+)$/i))) return "https://scholar.google.com/scholar?q=" + encodeURIComponent(m[1]);
  if ((m = q.match(/^pdf\s+(.+)$/i))) return "https://www.google.com/search?q=" + encodeURIComponent(m[1] + " filetype:pdf");
  return null;
}

if (typeof module !== "undefined") {
  module.exports = { CONFIG, hostIs, isNight, isWikipedia, isAdult, nightTarget, genreOf, decide, searchShortcut };
}

// ---------- ここから画面 ----------

(function main() {
  if (typeof window === "undefined" || typeof document === "undefined") return;
  const KEY = "tatsukiFocus:";

  function blockPage(title, body) {
    window.stop();
    const html =
      '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">' +
      "<title>" + title + "</title>" +
      '<body style="margin:0;font:17px/1.7 -apple-system,sans-serif;background:#1c1d21;color:#f2f2f4;display:flex;min-height:100vh;align-items:center;justify-content:center">' +
      '<div style="max-width:340px;padding:24px">' +
      '<div style="font-size:28px;font-weight:700;margin-bottom:8px">' + title + "</div>" +
      '<div style="color:#a0a1aa;margin-bottom:24px">' + body + "</div>" +
      '<a href="' + CONFIG.NIGHT_HOME + '" style="color:#d9b45a">Read history on Wikipedia →</a>' +
      "</div></body>";
    document.open();
    document.write(html);
    document.close();
  }

  // 1. 夜・SNS・アダルト（読み込みの最初に）
  function gate() {
    const d = decide(location.href, new Date());
    if (d.act === "night") { location.replace(d.to); return true; }
    if (d.act === "block") {
      blockPage(d.why === "adult" ? "Blocked" : "Not here",
        d.why === "adult" ? "This site is blocked all day." : "Social media is off on this iPhone.");
      return true;
    }
    return false;
  }
  if (gate()) return;
  // ページの中だけで URL が変わるサイトにも（1分ごと＋戻る・進む）
  window.addEventListener("popstate", gate);
  setInterval(gate, 60 * 1000);

  const host = location.hostname;
  const keepMedia = hostIs(host, CONFIG.KEEP_MEDIA) || isWikipedia(host);

  // 2. 画像と動画を隠す
  function addCss(css) {
    const st = document.createElement("style");
    st.textContent = css;
    (document.head || document.documentElement).appendChild(st);
  }
  // 画像は残す。動画と音は全部のサイトで消す。埋め込み（iframe）は崩れるサイト以外で消す
  if (CONFIG.HIDE_MEDIA) {
    addCss("video,audio{display:none!important}" + (keepMedia ? "" : "iframe,embed,object{display:none!important}"));
  }

  // Google の検索：動画・ショート・ショッピングのタブと結果を消す
  const isGoogleSearch = /(^|\.)google\.[a-z.]+$/.test(host) && location.pathname === "/search";
  if (isGoogleSearch) {
    const p = new URLSearchParams(location.search);
    const jump = searchShortcut(p.get("q"));
    if (jump) { location.replace(jump); return; }
    if (["vid", "shop"].includes(p.get("tbm")) || ["7", "28", "39"].includes(p.get("udm"))) {
      p.delete("tbm"); p.delete("udm");
      location.replace("/search?" + p.toString());
      return;
    }
  }

  function onReady(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn);
    else fn();
  }

  onReady(() => {
    if (isGoogleSearch) {
      const main = document.querySelector("#rso, #search, #center_col");
      const hide = (el) => { if (!el || el === document.body || (main && el.contains(main))) return; el.style.setProperty("display", "none", "important"); };
      const BAD_TAB = /^(videos?|short videos|shorts|shopping|products|動画|ショート動画|ショート|ショッピング|商品)$/i;
      const BAD_HEAD = /^(videos?|short videos|shorts|shopping|products|popular products|sponsored|ads?|people also (search for|ask)|related searches|things to know|you might also like|動画|ショート動画|ショッピング|商品|人気の商品|スポンサー|広告|他の人はこちらも|関連する検索|関連キーワード|こちらもおすすめ)/i;
      const VIDEO_LINK = /youtube\.com\/(watch|shorts)|youtu\.be\/|tiktok\.com|instagram\.com\/(reel|p)\/|facebook\.com\/(watch|reel)|\/shopping|tbm=(vid|shop)|udm=(7|28|39)|googleadservices|\/aclk\?/i;
      const block = (el) => el.closest("[data-hveid]") || el.closest("[data-ved]") || el.parentElement;
      const cleanGoogle = () => {
        // タブ
        document.querySelectorAll("a, [role=listitem], [role=tab]").forEach((el) => {
          const t = (el.innerText || "").trim();
          if (BAD_TAB.test(t)) hide(el.closest("[role=listitem]") || el);
        });
        // 動画・ショッピングの箱（見出しで見つける）
        document.querySelectorAll("h2,h3,[role=heading],span[role=heading]").forEach((h) => {
          if (BAD_HEAD.test((h.innerText || "").trim())) hide(h.closest("[data-hveid]") || h.closest("div[jscontroller]") || h.parentElement);
        });
        // 動画・ショッピング・広告への結果
        document.querySelectorAll("a[href]").forEach((a) => {
          if (VIDEO_LINK.test(a.href)) hide(block(a));
        });
        document.querySelectorAll("#tads,#tadsb,#bottomads,[data-text-ad],.commercial-unit-desktop-top,.cu-container,[aria-label='Ads'],[aria-label='広告']").forEach(hide);
      };
      cleanGoogle();

      // 道具の帯：訳す（言語を選ぶ）・意味と語源・Wikipedia・論文・PDF・1年以内・そのまま一致
      const q = new URLSearchParams(location.search).get("q") || "";
      const chip = (label, href) => '<a href="' + href + '" style="flex:none;padding:6px 12px;border-radius:16px;border:1px solid #555;color:#f2f2f4;text-decoration:none;font:14px -apple-system,sans-serif">' + label + "</a>";
      const g = (extra) => "/search?" + new URLSearchParams(Object.assign({ q }, extra)).toString();
      const strip = document.createElement("div");
      strip.style.cssText = "display:flex;gap:8px;overflow-x:auto;padding:8px 12px;background:#1c1d21;-webkit-overflow-scrolling:touch";
      strip.innerHTML =
        Object.keys(LANGS).slice(0, 6).map((l) => chip("→ " + LANGS[l], translateUrl(q, l))).join("") +
        chip("Meaning", meaningUrl(q)) +
        chip("Wikipedia", "https://" + (isJa(q) ? "ja" : "en") + ".wikipedia.org/w/index.php?search=" + encodeURIComponent(q)) +
        chip("Papers", "https://scholar.google.com/scholar?q=" + encodeURIComponent(q)) +
        chip("PDF", g({ q: q + " filetype:pdf" })) +
        chip("Past year", g({ tbs: "qdr:y" })) +
        chip("Exact", g({ q: '"' + q.replace(/"/g, "") + '"' })) +
        chip("English only", g({ lr: "lang_en" }));
      const anchor = document.querySelector("#rso, #search, #center_col, #main");
      // 先頭に「?」の丸。押すと早見表が開く。「?」だけで検索しても開く
      const help = document.createElement("div");
      help.innerHTML = helpHtml();
      help.style.display = /^\s*(\?|？|help|ヘルプ)\s*$/i.test(q) ? "block" : "none";
      const qBtn = document.createElement("a");
      qBtn.textContent = "?";
      qBtn.style.cssText = "flex:none;width:32px;text-align:center;padding:6px 0;border-radius:16px;background:#d9b45a;color:#1c1d21;font:700 14px -apple-system,sans-serif";
      qBtn.onclick = () => { help.style.display = help.style.display === "none" ? "block" : "none"; };
      strip.prepend(qBtn);
      if (anchor && q) { anchor.parentElement.insertBefore(strip, anchor); anchor.parentElement.insertBefore(help, anchor); }

      new MutationObserver(() => { clearTimeout(cleanGoogle.t); cleanGoogle.t = setTimeout(cleanGoogle, 200); })
        .observe(document.body, { childList: true, subtree: true });
    }

    // Google のトップ（検索する前）に早見表をいつも出す
    if (/(^|\.)google\.[a-z.]+$/.test(host) && /^\/(webhp)?$/.test(location.pathname)) {
      const box = document.createElement("div");
      box.innerHTML = helpHtml();
      const form = document.querySelector("form[role=search], form[action='/search'], form");
      if (form) form.after(box); else document.body.prepend(box);
    }

    // 3. いいね・シェア・ランキング・おすすめを消す
    if (CONFIG.HIDE_COUNTS && !keepMedia) {
      const RE = /(^|[-_ ])(share|sharing|social|sns|like-?count|likes|ranking|popular|trending|recommend|related|reaction)([-_ ]|$)/i;
      const sweep = () => {
        document.querySelectorAll("[class],[id]").forEach((el) => {
          const name = (el.className && typeof el.className === "string" ? el.className : "") + " " + el.id;
          if (RE.test(name) && (el.innerText || "").length < 600 && el.tagName !== "BODY" && el.tagName !== "MAIN" && el.tagName !== "ARTICLE") {
            el.style.setProperty("display", "none", "important");
          }
        });
      };
      sweep();
      setTimeout(sweep, 1500);
      setTimeout(sweep, 5000);
    }

    // 4. ニュースはジャンルで絞る
    if (CONFIG.NEWS_FILTER && hostIs(host, CONFIG.NEWS)) {
      const meta = (sel) => (document.querySelector(sel) || {}).content || "";
      const isArticle = meta('meta[property="og:type"]') === "article" || /\/(articles?|story|news|pickup)\//.test(location.pathname) || location.pathname.split("/").filter(Boolean).length >= 3;
      if (isArticle) {
        const text = [document.title, location.pathname, meta('meta[property="article:section"]'), meta('meta[name="keywords"]'), meta('meta[property="article:tag"]'), meta('meta[name="description"]')].join(" ");
        if (!genreOf(text)) {
          blockPage("Skipped", "This article isn't war, politics, disaster, culture, research, philosophy or language.<br><br><span style=\"font-size:14px\">" + document.title.replace(/</g, "&lt;") + "</span>");
          return;
        }
      }
    }

    // 5. 押した所を消す（✂）と、決めた文（✎）
    const saved = JSON.parse(localStorage.getItem(KEY + "erased") || "[]");
    saved.forEach((sel) => { try { document.querySelectorAll(sel).forEach((el) => el.style.setProperty("display", "none", "important")); } catch (e) {} });

    function pathOf(el) {
      const parts = [];
      while (el && el.nodeType === 1 && el !== document.body && parts.length < 6) {
        let p = el.tagName.toLowerCase();
        if (el.id) { parts.unshift(p + "#" + CSS.escape(el.id)); break; }
        const cls = [...el.classList].slice(0, 2).map((c) => "." + CSS.escape(c)).join("");
        parts.unshift(p + cls);
        el = el.parentElement;
      }
      return parts.join(" > ");
    }

    const bar = document.createElement("div");
    bar.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:2147483647;display:flex;gap:8px;font:16px -apple-system,sans-serif";
    const btn = (label) => {
      const b = document.createElement("button");
      b.textContent = label;
      b.style.cssText = "width:40px;height:40px;border-radius:20px;border:1px solid #555;background:#26282d;color:#f2f2f4;opacity:.75";
      bar.appendChild(b);
      return b;
    };

    if (CONFIG.ERASER) {
      let on = false;
      const eraseBtn = btn("✂");
      const onTap = (e) => {
        if (bar.contains(e.target)) return;
        e.preventDefault();
        e.stopPropagation();
        const sel = pathOf(e.target);
        e.target.style.setProperty("display", "none", "important");
        if (sel && !saved.includes(sel)) { saved.push(sel); localStorage.setItem(KEY + "erased", JSON.stringify(saved)); }
      };
      eraseBtn.onclick = () => {
        on = !on;
        eraseBtn.style.background = on ? "#d9b45a" : "#26282d";
        eraseBtn.style.color = on ? "#1c1d21" : "#f2f2f4";
        document[on ? "addEventListener" : "removeEventListener"]("click", onTap, true);
      };
      // 長押しで、このサイトで消したものを全部戻す
      let t;
      eraseBtn.addEventListener("touchstart", () => { t = setTimeout(() => { localStorage.removeItem(KEY + "erased"); location.reload(); }, 1200); });
      eraseBtn.addEventListener("touchend", () => clearTimeout(t));
    }

    if (CONFIG.SNIPPETS.length) {
      let last = null;
      document.addEventListener("focusin", (e) => {
        const el = e.target;
        if (el.matches && el.matches("input[type=text],input:not([type]),textarea,[contenteditable=true],[contenteditable='']")) last = el;
      });
      const snipBtn = btn("✎");
      snipBtn.addEventListener("mousedown", (e) => e.preventDefault()); // 入力欄から離れないように
      snipBtn.onclick = () => {
        if (!last) { alert("Tap a text box first."); return; }
        const list = CONFIG.SNIPPETS.map((s, i) => i + 1 + ". " + s).join("\n");
        const n = parseInt(prompt("Which one?\n" + list, "1"), 10);
        const text = CONFIG.SNIPPETS[n - 1];
        if (!text) return;
        last.focus();
        if (last.isContentEditable) document.execCommand("insertText", false, text);
        else {
          const s = last.selectionStart ?? last.value.length, e2 = last.selectionEnd ?? s;
          last.value = last.value.slice(0, s) + text + last.value.slice(e2);
          last.dispatchEvent(new Event("input", { bubbles: true }));
        }
      };
    }

    document.body.appendChild(bar);
  });
})();
