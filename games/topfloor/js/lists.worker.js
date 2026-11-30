// The answer lists live here, off the page's thread: fetching, parsing and indexing 30,000 names takes seconds on a
// phone and used to freeze the opening animation. The page asks by message and gets back only what it draws.
import { matcher } from "./match.js";

let sets = [];      // per prompt: { entries, find }

// One country's answers out of a list, ranked among themselves (build_data.py cut() does the same for the examples).
function cut(d, cc, rules) {
  const cuts = rules.cuts || [0.1, 0.3, 0.6, 0.85], known = rules.known || 3;
  const rows = ((d.cc || {})[cc] || []).map((i) => d.entries[i].slice());
  const n = rows.filter((r) => r[1] >= known).length || 1;
  rows.forEach((r, i) => { r[2] = r[1] >= known ? cuts.filter((c) => i / n >= c).length : 4; });
  return rows;
}

async function load(prompts, rules, base) {
  sets = await Promise.all(prompts.map(async (p) => {
    let entries = p.entries, whole = null;
    if (!entries) {
      const d = await (await fetch(new URL(p.list, base))).json();
      entries = p.cc ? cut(d, p.cc, rules) : d.entries;
      if (p.cc) whole = matcher(d.entries, p.generic || [], rules);      // to tell "not from there" from "not a name we know"
    }
    return { entries, find: matcher(entries, p.generic || [], rules), whole };
  }));
  return sets.map((s, i) => { const r = s.entries.find((x) => x[0] === prompts[i].rare?.[0]); return { n: s.entries.length, rareTier: r ? r[2] : null }; });
}

self.onmessage = async ({ data: m }) => {
  try {
    if (m.t === "load") self.postMessage({ id: m.id, info: await load(m.prompts, m.rules, m.base) });
    else if (m.t === "find") {
      const s = sets[m.i], hit = m.raw.trim() ? s.find(m.raw) : null, e = hit === null ? null : s.entries[hit];
      const away = hit === null && s.whole && m.raw.trim() && s.whole(m.raw) !== null;
      self.postMessage({ id: m.id, hit: e && { rank: hit, label: e[0], tier: e[2], extra: e[5] || "" }, away });
    }
  } catch (err) { self.postMessage({ id: m.id, error: String(err) }); }
};
