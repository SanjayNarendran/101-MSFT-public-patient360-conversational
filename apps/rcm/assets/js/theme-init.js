/* Set light/dark theme before first paint so the page never flashes. */
(function () {
  var saved = null;
  try { saved = localStorage.getItem("rcm-theme"); } catch (e) {}
  var theme = (saved === "dark" || saved === "light")
    ? saved
    : (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.documentElement.setAttribute("data-theme", theme);
})();
