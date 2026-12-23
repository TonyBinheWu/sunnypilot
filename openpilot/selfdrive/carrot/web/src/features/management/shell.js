// One bottom bar and one title bar for every page, matching the simplified home.
import { consoleText as t } from "./console_text.js";

export const DOCK = [["controls", "sliders", "overview"], ["view", "display", "deviceVision"], ["map", "map", "/navigation"], ["trips", "clock-history", "logs"]];
const TITLES = { setting: "allSettings", tools: "tools", terminal: "terminal", car: "vehicle", branch: "branch" };

/** The bar entry a page belongs to. */
export const dockPage = page => page === "logs" || page === "deviceVision" ? page : page === "carrot" ? "deviceVision" : "overview";
/** The home section that leads to a page. */
export const homeSection = page => page === "car" ? "car" : page === "branch" ? "software" : "advanced";

export function installShell({ navigate, toggleTheme, openHome }) {
  const doc = document, root = doc.documentElement, bar = doc.querySelector(".topbar");
  const icon = name => {
    const node = doc.createElement("i");
    node.className = "manager-icon manager-icon-" + name;
    node.setAttribute("aria-hidden", "true");
    return node;
  };
  const dock = doc.createElement("div");
  dock.className = "tc-dock mg-dock";
  const items = DOCK.map(([key, glyph, target]) => {
    const item = doc.createElement(target.startsWith("/") ? "a" : "button"), label = doc.createElement("span");
    item.className = "tc-dock__item";
    if (target.startsWith("/")) item.href = target;
    else { item.type = "button"; item.addEventListener("click", () => navigate(target)); }
    item.append(icon(glyph), label);
    dock.append(item);
    return { key, target, item, label };
  });
  bar.append(dock);

  const head = doc.createElement("header"), back = doc.createElement("button"), title = doc.createElement("h1"), theme = doc.createElement("button");
  head.className = "mg-head";
  back.type = theme.type = "button";
  back.className = "tc-back";
  theme.className = "tc-round";
  head.append(back, title, theme);
  bar.before(head);
  const page = () => root.dataset.page || "";
  back.addEventListener("click", () => {
    const items = doc.getElementById("settingScreenItems");
    // Inside a settings group the first Back returns to the list of groups.
    if (page() === "setting" && items?.offsetParent && !doc.getElementById("settingScreenGroups")?.offsetParent) history.back();
    else openHome(homeSection(page()));
  });
  theme.addEventListener("click", toggleTheme);

  function refresh() {
    const current = page(), name = TITLES[current];
    root.classList.add("mg-shell");
    root.classList.toggle("mg-titled", Boolean(name));
    head.hidden = !name;
    title.textContent = name ? t(name) : "";
    back.setAttribute("aria-label", t("back"));
    theme.setAttribute("aria-label", t("theme"));
    theme.replaceChildren(icon(root.dataset.managerTheme === "dark" ? "sun" : "moon"));
    bar.setAttribute("aria-label", t("controls"));
    for (const { key, target, item, label } of items) {
      label.textContent = t(key);
      if (target === dockPage(current)) item.setAttribute("aria-current", "page"); else item.removeAttribute("aria-current");
    }
  }
  window.addEventListener("carrot:pagechange", () => { refresh(); window.updateAppViewportMetrics?.(); });
  refresh();
  return { refresh };
}
