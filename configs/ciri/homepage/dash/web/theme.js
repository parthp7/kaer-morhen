// Runs in <head> before first paint so the page never flashes the wrong theme.
// A separate file, not inline: the CSP allows scripts from 'self' only.
// Choice per browser in localStorage; first visit follows the OS, else Graphite.
(function () {
  var t = null;
  try { t = localStorage.getItem("dash-theme"); } catch (e) { /* private mode */ }
  if (t !== "dark" && t !== "light") {
    t = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  document.documentElement.setAttribute("data-theme", t);
})();
