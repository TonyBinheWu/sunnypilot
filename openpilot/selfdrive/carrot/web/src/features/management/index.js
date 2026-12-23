import { arrangeTools } from "./tools.js";
import { installOverview } from "./overview.js";
import { installConsole } from "./console.js";
import { installShell } from "./shell.js";

function install(embedded) {
  const doc = document;
  const root = doc.documentElement;
  const route = window.CarrotManagementRoute;
  const translate = key => window.getUIText("manager_" + key, key);
  const byId = id => doc.getElementById(id);
  const directory = arrangeTools(doc, translate);
  const overview = byId("btnOverview");
  const themeButtons = [];
  let home = null, shell = null;
  function toggleTheme() {
    root.dataset.managerTheme = root.dataset.managerTheme === "dark" ? "light" : "dark";
    try { localStorage.setItem("carrot_manager_theme", root.dataset.managerTheme); } catch {}
    updateText();
  }

  // The cockpit keeps its own overview. Browsers get the simplified home instead.
  for (const page of embedded ? [byId("pageOverview"), byId("pageTools")] : [byId("pageTools")]) {
    const header = doc.createElement("header");
    header.className = "manager-heading";
    const heading = page === byId("pageOverview") ? byId("overviewTitle") : doc.createElement("h1");
    if (!heading.id) heading.dataset.managerText = "toolTitle";
    const toggle = doc.createElement("button");
    toggle.type = "button";
    themeButtons.push(toggle);
    header.append(heading, toggle);
    page.prepend(header);
    toggle.addEventListener("click", toggleTheme);
  }

  function updateText() {
    for (const el of doc.querySelectorAll("[data-manager-text]")) el.textContent = translate(el.dataset.managerText);
    for (const b of themeButtons) {
      b.className = "manager-theme manager-icon manager-icon-" + (root.dataset.managerTheme === "dark" ? "sun" : "moon");
      b.setAttribute("aria-label", translate("theme"));
      b.title = translate("theme");
    }
    directory.refresh();
    home?.refresh();
    shell?.refresh();
  }
  function remember(page) {
    overview.classList.toggle("active", page === "overview");
    if (page === "overview") overview.setAttribute("aria-current", "page");
    else overview.removeAttribute("aria-current");
    if (route.pageUrl(page)) {
      try { localStorage.setItem("carrot_manager_last_overview", String(page === "overview")); } catch {}
    }
  }
  function navigate(page) {
    if (embedded) {
      window.dispatchEvent(new CustomEvent("carrot:managementnavigate", {detail:page}));
      return;
    }
    if (page === "maps") {
      window.showPage("overview", true);
      home?.open("maps");
      return;
    }
    const models = page === "models";
    if (models) page = "tools";
    if (!route.pageUrl(page)) return;
    window.showPage(page, true);
    if (models) directory.select("models");
  }

  root.classList.add("carrot-manager");
  const preferred = !embedded && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  try { root.dataset.managerTheme = localStorage.getItem("carrot_manager_theme") || preferred; }
  catch { root.dataset.managerTheme = preferred; }
  overview.hidden = false;
  doc.querySelector(".manager-brand").hidden = false;
  overview.addEventListener("click", () => navigate("overview"));
  doc.addEventListener("click", event => {
    const target = event.target.closest("[data-manager-page]");
    if (target) navigate(target.dataset.managerPage);
  });
  window.addEventListener("carrot:languagechange", updateText);
  window.addEventListener("load", updateText, {once: true});
  if (!embedded) window.addEventListener("carrot:pagechange", event => remember(event.detail.page));
  if (embedded) installOverview(doc, translate);
  else {
    const page = byId("pageOverview"), original = [...page.childNodes];
    try { home = installConsole(page, {navigate, toggleTheme}); }
    catch (error) {
      // Keep every page reachable even when the simplified home cannot start.
      console.error("[management] simplified home failed", error);
      page.replaceChildren(...original);
      installOverview(doc, translate);
    }
  }
  if (embedded) window.CarrotCockpitModels = () => directory.select("models");
  else {
    window.CarrotManagement = route;
    if (home) shell = installShell({navigate, toggleTheme, openHome: section => { window.showPage("overview", true); home.open(section); }});
  }
  updateText();
}

// Embedded cockpit panels, the native companion and special-purpose links own their navigation and viewport.
const cockpitFrame = window.parent !== window && location.search === "?cockpit_embed=1";
if ((window.CarrotManagementRoute || cockpitFrame) && document.getElementById("pageOverview") && document.getElementById("pageTools")) install(cockpitFrame);
