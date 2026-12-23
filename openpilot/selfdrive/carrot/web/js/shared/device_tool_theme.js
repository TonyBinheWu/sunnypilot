"use strict";
try {
  document.documentElement.dataset.managerTheme = localStorage.getItem("carrot_manager_theme") ||
    (window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark");
} catch {}
