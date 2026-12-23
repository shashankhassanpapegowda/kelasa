(function () {
  var standalone = window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  if (standalone) document.documentElement.classList.add("kelasa-app");
  window.__kelasaSplashStart = Date.now();
  window.hideKelasaSplash = function () {
    var el = document.getElementById("kelasa-splash");
    if (!el) return;
    var wait = Math.max(0, 900 - (Date.now() - window.__kelasaSplashStart));
    setTimeout(function () {
      el.classList.add("hide");
      setTimeout(function () { el.remove(); }, 400);
    }, wait);
  };
})();
