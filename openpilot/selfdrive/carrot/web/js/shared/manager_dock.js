"use strict";
/* The common bottom bar on pages that are separate documents. */
(() => {
  if (window.parent !== window || document.querySelector(".tc-dock")) return;
  const root = document.documentElement;
  let theme = null;
  try { theme = localStorage.getItem("carrot_manager_theme"); } catch {}
  root.classList.add("carrot-manager", "mg-document");
  root.dataset.managerTheme = theme || (window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark");
  const lang = (navigator.language || root.lang || "zh-tw").toLowerCase();
  const column = lang.startsWith("ko") ? 3 : /^zh-(tw|hk|hant)/.test(lang) ? 0 : lang.startsWith("zh") ? 1 : 2;
  const items = [["/#home", "sliders", ["控制", "控制", "Controls", "제어"]], ["/#vision", "display", ["駕駛視覺", "驾驶视觉", "Driving view", "주행 화면"]],
    ["/navigation", "map", ["導航", "导航", "Navigate", "내비게이션"]], ["/#logs", "clock-history", ["行程紀錄", "行程记录", "Trips", "주행 기록"]]];
  const dock = document.createElement("nav");
  dock.className = "tc-dock mg-dock";
  const here = location.pathname.startsWith("/navigation") ? 2 : 0;
  items.forEach(([href, icon, names], index) => {
    const link = document.createElement("a"), glyph = document.createElement("i"), label = document.createElement("span");
    link.className = "tc-dock__item";
    link.href = href;
    glyph.className = "manager-icon manager-icon-" + icon;
    glyph.setAttribute("aria-hidden", "true");
    label.textContent = names[column];
    if (index === here) link.setAttribute("aria-current", "page");
    link.append(glyph, label);
    dock.append(link);
  });
  document.body.append(dock);
})();
