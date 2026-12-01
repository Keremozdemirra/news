/* BoardRead's ad slots (growth.adsense). Loaded only on a page that has one: asks Google's tag, loaded beside it, to fill each
   <ins class="adsbygoogle"> once. The queue works before the tag arrives. No inline code, because the page's CSP allows none. */
(function () {
  "use strict";
  var q = (window.adsbygoogle = window.adsbygoogle || []);
  document.querySelectorAll("ins.adsbygoogle:not([data-adsbygoogle-status])").forEach(function () {
    try { q.push({}); } catch (e) { /* a slot Google will not fill stays an empty reserved box */ }
  });
})();
