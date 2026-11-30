/* Number provenance: a traced figure opens the sentence it came from. The note list at the end of the article is the data and the no-script
   view; this file only reads it. Vanilla, no network, no inline code (the page's CSP allows scripts from this site only). */
(function () {
  "use strict";
  var d = document, notes = d.getElementById("pv-notes");
  if (!notes || !d.querySelectorAll) return;
  d.documentElement.classList.add("pv-js");
  var pop = d.createElement("span"), body = d.createElement("span"), x = d.createElement("button"), cur = null;
  pop.id = "pv-pop"; pop.className = "pv-pop"; pop.hidden = true; pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", "Where this figure comes from");
  x.type = "button"; x.className = "pv-x"; x.setAttribute("aria-label", "Close"); x.textContent = "×";
  pop.appendChild(body); pop.appendChild(x);
  function close(back) {
    if (!cur) return;
    var b = cur; cur = null; pop.hidden = true; b.setAttribute("aria-expanded", "false");
    if (back) b.focus();
  }
  function place() {
    if (getComputedStyle(pop).position === "fixed") { pop.style.left = ""; return; }
    pop.style.left = "0px";
    var r = pop.getBoundingClientRect(), over = r.right - (d.documentElement.clientWidth - 12);
    if (over > 0) pop.style.left = -Math.min(over, r.left - 12) + "px";
  }
  function open(b) {
    var li = d.getElementById("pvn-" + b.getAttribute("data-n"));
    if (!li) return;
    close();
    body.textContent = "";
    for (var i = 0; i < li.childNodes.length; i++) body.appendChild(li.childNodes[i].cloneNode(true));
    b.parentNode.appendChild(pop);
    pop.hidden = false; cur = b; b.setAttribute("aria-expanded", "true");
    place();
  }
  d.addEventListener("click", function (e) {
    var t = e.target, b = t.closest ? t.closest(".pv") : null;
    if (b) { if (b === cur) close(); else open(b); return; }
    if (cur && !pop.contains(t)) close();
  });
  x.addEventListener("click", function () { close(true); });
  d.addEventListener("keydown", function (e) { if (e.key === "Escape" && cur) close(true); });
  d.addEventListener("focusin", function (e) { if (cur && e.target !== cur && !pop.contains(e.target)) close(); });
})();
