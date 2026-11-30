/* The day's games, wherever they are listed (the Play page, the front page): which of them this reader has finished
   today, the day streak, and the one to play next. Read from br:play, which the games' end screens write
   (games/<slug>/js/again.js); nothing is written here and nothing leaves the device. */
(function () {
  "use strict";
  if (window.__brPlay) return;
  window.__brPlay = true;
  var days = {};
  try { var p = JSON.parse(localStorage.getItem("br:play")); if (p && p.days && typeof p.days === "object") days = p.days; } catch (e) { days = {}; }
  var iso = function (d) { return d.toISOString().slice(0, 10); };
  var today = iso(new Date()), done = Array.isArray(days[today]) ? days[today] : [];
  // days in a row with a finished game; a day not played yet does not break yesterday's run
  var n = 0, t = Date.parse(today + "T12:00:00Z") - (done.length ? 0 : 864e5);
  for (; days[iso(new Date(t))] && days[iso(new Date(t))].length; t -= 864e5) n++;
  function run() {
    var next = null, seen = {};
    document.querySelectorAll("[data-game]").forEach(function (el) {
      var slug = el.getAttribute("data-game"), is = done.indexOf(slug) !== -1, st = el.querySelector("[data-state]");
      el.classList.toggle("done", is);
      if (st) st.textContent = is ? "Done" : (st.getAttribute("data-todo") || "");
      if (!is && !next && !seen[slug]) next = el;
      seen[slug] = true;
    });
    if (!n && !done.length) return;         // never played: the page stays as it was built
    document.querySelectorAll("[data-play-line]").forEach(function (line) {
      line.textContent = "Day streak " + n + (done.length ? "" : ", play today to keep it") + ". ";
      if (next) {
        var a = document.createElement("a"), name = next.querySelector("[data-name]");
        a.href = next.getAttribute("href"); a.textContent = name ? name.textContent : next.textContent;
        line.appendChild(document.createTextNode("Next: ")); line.appendChild(a);
      } else line.appendChild(document.createTextNode("All done today."));
      line.hidden = false;
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run); else run();
})();
