// What brings a player back, on every end screen: the day's streak across the three games, the last seven days, what
// to play next, and the article that leads the site today. Everything here is read from this device; nothing is sent anywhere.
const iso = (d) => d.toISOString().slice(0, 10);

// ---- the day across the three games, in one key the Play page and the front page read too (assets-site/play.js):
// br:play = { v: 1, days: { "2026-11-30": ["topfloor", "tickerflip"] } }, the last 60 days played.
const PLAY = "br:play";
export const GAMES = [["topfloor", "Topfloor"], ["tickerflip", "Tickerflip"], ["face-the-figure", "Face the Figure"]];
function readPlay() {
  try { const p = JSON.parse(localStorage.getItem(PLAY)); if (p && typeof p.days === "object" && p.days) return p; } catch { /* private mode, or not ours */ }
  return { v: 1, days: {} };
}
// slug is done on each of dates; returns the whole record
function mark(slug, dates) {
  const p = readPlay();
  for (const d of dates) { const row = Array.isArray(p.days[d]) ? p.days[d] : (p.days[d] = []); if (!row.includes(slug)) row.push(slug); }
  for (const d of Object.keys(p.days).sort().slice(0, -60)) delete p.days[d];
  try { localStorage.setItem(PLAY, JSON.stringify(p)); } catch { /* private mode: the streak lasts for this page */ }
  return p;
}
// days in a row, up to and including today, on which any game was finished
export function dayStreak(days, today) {
  let n = 0;
  for (let t = Date.parse(today + "T12:00:00Z"); days[iso(new Date(t))]?.length; t -= 864e5) n++;
  return n;
}

// slug: this game; own: { label, n }, the game's own streak, shown as a stat beside the day's; played: a Set of ISO dates
// this game was finished on before the shared key existed (they are carried over once); today: the puzzle's ISO date
export function comeBack({ slug, own, played, today }) {
  const days = mark(slug, [...played, today]).days;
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
  const nx = document.getElementById("e-next"), todo = GAMES.find(([s]) => !days[today].includes(s));
  if (nx) {
    nx.textContent = "";
    if (todo) { const a = document.createElement("a"); a.href = `/play/${todo[0]}/`; a.textContent = todo[1]; nx.append("Next: ", a); }
    else nx.textContent = "All three done today.";
  }
  document.getElementById("again").hidden = false;
}
export async function topArticle() {
  const p = document.getElementById("e-top");
  try {
    const a = await (await fetch("/play/top.json", { cache: "no-cache" })).json();
    if (!a.h || !a.url) return;
    const link = document.createElement("a"); link.href = a.url; link.textContent = a.h;
    p.textContent = "Today on Boardread: "; p.appendChild(link); p.hidden = false;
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
