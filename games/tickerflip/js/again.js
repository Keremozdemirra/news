// What brings a player back, on every end screen: the day's streak across the three games, the last seven days, what
// to play next, and the article that leads the site today. Everything here is read from this device; nothing is sent anywhere.
const iso = (d) => d.toISOString().slice(0, 10);

// ---- the day across the three games, in one key the Play page and the front page read too (assets-site/play.js):
// br:play = { v: 1, days: { "2026-11-30": ["topfloor", "tickerflip"] }, scores: { "2026-11-30": { tickerflip: "3/6" } } },
// the last 60 days played.
const PLAY = "br:play";
export const GAMES = [["topfloor", "Topfloor"], ["tickerflip", "Tickerflip"], ["face-the-figure", "Face the Figure"]];
function readPlay() {
  try { const p = JSON.parse(localStorage.getItem(PLAY)); if (p && typeof p.days === "object" && p.days) return p; } catch { /* private mode, or not ours */ }
  return { v: 1, days: {} };
}
// slug is done on each of dates, with today's score when there is one; returns the whole record
function mark(slug, dates, today, score) {
  const p = readPlay();
  for (const d of dates) { const row = Array.isArray(p.days[d]) ? p.days[d] : (p.days[d] = []); if (!row.includes(slug)) row.push(slug); }
  if (!p.scores || typeof p.scores !== "object") p.scores = {};
  if (score) (p.scores[today] || (p.scores[today] = {}))[slug] = String(score);
  for (const d of Object.keys(p.days).sort().slice(0, -60)) delete p.days[d];
  for (const d of Object.keys(p.scores)) if (!p.days[d]) delete p.scores[d];
  try { localStorage.setItem(PLAY, JSON.stringify(p)); } catch { /* private mode: the streak lasts for this page */ }
  return p;
}
// days in a row, up to and including today, on which any game was finished
export function dayStreak(days, today) {
  let n = 0;
  for (let t = Date.parse(today + "T12:00:00Z"); days[iso(new Date(t))]?.length; t -= 864e5) n++;
  return n;
}

// The day in one line, once two games are done: "BoardRead 30 Nov: Tickerflip 3/6, Face the Figure 7/10, day streak 4".
// Built on the device from br:play; "" while fewer than two of today's games have a score.
export function dayLine(p, today) {
  const got = GAMES.filter(([s]) => p.days[today]?.includes(s) && p.scores?.[today]?.[s]);
  if (got.length < 2) return "";
  const when = new Date(today + "T12:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
  return `BoardRead ${when}: ${got.map(([s, name]) => `${name} ${p.scores[today][s]}`).join(", ")}, day streak ${dayStreak(p.days, today)}`;
}

// Catch-up: ?day=YYYY-MM-DD plays a finished day of the last week from assets/data/days/<day>.json. Returns the puzzle
// and late, the day's date when it is a catch-up play ("" for today's). A late play counts for the game's own
// statistics and never for a streak. A day that is not on file (older than a week, or never dealt) falls back to today's
// puzzle and comes back as gone, so the page can say so.
// A puzzle older than the UTC day, when today's was asked for: the day's first build has not gone up yet, or it could
// not make one. The page says whose day it is showing; "" for today's puzzle and for a catch-up play.
export function behind(date, late) {
  if (late || !(date < iso(new Date()))) return "";
  return `Today's puzzle is not out yet. This is the one from ${new Date(date + "T12:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" })}.`;
}
export async function puzzleOfDay() {
  const want = new URLSearchParams(location.search).get("day");
  if (want && /^\d{4}-\d\d-\d\d$/.test(want) && want < new Date().toISOString().slice(0, 10)) {
    try { const r = await fetch(`assets/data/days/${want}.json`, { cache: "no-cache" }); if (r.ok) return { res: r, late: want, gone: "" }; } catch { /* today's instead */ }
    return { res: await fetch("assets/data/today.json", { cache: "no-cache" }), late: "", gone: want };
  }
  return { res: await fetch("assets/data/today.json", { cache: "no-cache" }), late: "", gone: "" };
}

// slug: this game; own: { label, n }, the game's own streak, shown as a stat beside the day's; played: a Set of ISO dates
// this game was finished on before the shared key existed (they are carried over once); today: the puzzle's ISO date
// score: this game's result today as the day's line says it ("3/6", "7/10", "floor 62"); left out, an earlier one stays
// late: the date of a catch-up play; nothing is marked then and the streak shown is the one the reader already has
export function comeBack({ slug, own, played, today, score, late }) {
  const now = iso(new Date()), old = behind(today, late);
  const rec = late ? readPlay() : mark(slug, [...played, today], today, score), days = rec.days;
  if (late) today = days[now]?.length ? now : iso(new Date(Date.parse(now + "T12:00:00Z") - 864e5));
  document.getElementById("e-streak-l").textContent = "Day streak";
  document.getElementById("e-streak").textContent = dayStreak(days, today);
  const ol = document.getElementById("e-week"); ol.textContent = "";
  const t = Date.parse(today + "T12:00:00Z");
  for (let k = 6; k >= 0; k--) {
    const d = new Date(t - k * 864e5), li = document.createElement("li"), on = !!days[iso(d)]?.length;
    li.textContent = d.toLocaleDateString("en-GB", { weekday: "narrow", timeZone: "UTC" });
    li.className = (on ? "on" : "") + (k === 0 ? " today" : "");
    li.setAttribute("aria-label", `${d.toLocaleDateString("en-GB", { weekday: "long", timeZone: "UTC" })}: ${on ? "played" : "not played"}`);
    ol.appendChild(li);
  }
  const mine = document.getElementById("e-own");
  if (mine && own) mine.textContent = `${own.label} ${own.n}`;
  const nx = document.getElementById("e-next"), todo = GAMES.find(([s]) => !days[today]?.includes(s));
  if (nx) {
    nx.textContent = "";
    if (late) nx.textContent = "A catch-up play: it is not counted in the streak.";
    else if (todo) { const a = document.createElement("a"); a.href = `/play/${todo[0]}/`; a.textContent = todo[1]; nx.append("Next: ", a); }
    else nx.textContent = "All three done today.";
    if (old) nx.prepend(old + " ");
  }
  const all = document.getElementById("e-all"), line = late ? "" : dayLine(rec, today);
  if (all) {
    all.hidden = !line;
    document.getElementById("e-all-text").textContent = line;
    document.getElementById("e-all-copy").onclick = async () => {
      const text = `${line}\nhttps://boardread.news/play/?utm_source=share`;
      try {
        if (navigator.share && matchMedia("(pointer: coarse)").matches) { await navigator.share({ text }); return; }
        await navigator.clipboard.writeText(text); said("e-all-label", "Copied");
      } catch { said("e-all-label", "Select the line to copy it"); }
    };
  }
  document.getElementById("again").hidden = false;
}
export async function topArticle() {
  const p = document.getElementById("e-top");
  try {
    const a = await (await fetch("/play/top.json", { cache: "no-cache" })).json();
    if (!a.h || !a.url) return;
    const link = document.createElement("a"); link.href = a.url; link.textContent = a.h;
    p.textContent = "Today on BoardRead: "; p.appendChild(link); p.hidden = false;
  } catch { /* offline or no file: the line stays out */ }
}
// the share button says what it did, in place, and goes back
export function said(labelId, text, ms = 1600) {
  const el = document.getElementById(labelId), was = el.dataset.was || el.textContent;
  el.dataset.was = was; el.textContent = text;
  clearTimeout(el._t); el._t = setTimeout(() => { el.textContent = was; }, ms);
}
// High-contrast colours (orange, blue and violet; a miss in ink), one switch for the three games, kept on this device.
export function contrast(app) {
  const btn = document.getElementById("hc"), get = () => { try { return localStorage.getItem("boardread:hc") ?? localStorage.getItem("tickerflip:hc"); } catch { return null; } };
  const set = (on, keep) => {
    app.dataset.hc = on ? "1" : "";
    if (btn) { btn.setAttribute("aria-pressed", on); btn.textContent = `High contrast colours: ${on ? "on" : "off"}`; }
    if (keep) try { localStorage.setItem("boardread:hc", on ? "1" : "0"); } catch { /* private mode */ }
  };
  const saved = get();
  set(saved === "1" || (saved === null && matchMedia("(prefers-contrast: more)").matches), false);
  btn?.addEventListener("click", () => set(app.dataset.hc !== "1", true));
}
