const EN = {
  title: "Downloaded models", empty: "No model downloads on this device.",
  remove: "Delete download", protected: "Reserved · deletion locked", busy: "Reading downloads…",
  confirm: "Remove these model files from this device?", error: "Could not read model downloads.",
};
const t = key => typeof getUIText === "function" ? getUIText("model_downloads_" + key, EN[key]) : EN[key];
const drawers = new WeakMap();

export function appendDownloads(root, canRemove) {
  let drawer = drawers.get(root);
  if (!drawer) {
    drawer = {box: document.createElement("details"), label: document.createElement("summary"),
      list: document.createElement("div"), rows: [], pending: false, canRemove: false, revision: 0};
    drawers.set(root, drawer);
    drawer.box.append(drawer.label, drawer.list);
    drawer.box.addEventListener("toggle", () => drawer.box.open && refresh(drawer));
  }
  drawer.label.textContent = t("title");
  if (drawer.canRemove !== canRemove && drawer.rows.length) {
    drawer.canRemove = canRemove;
    showRows(drawer);
  }
  drawer.canRemove = canRemove;
  root.append(drawer.box);
}

async function refresh(drawer) {
  const revision = ++drawer.revision;
  drawer.list.textContent = t("busy");
  try {
    const {models} = await getJson("/api/driving-models/downloads");
    if (revision !== drawer.revision) return;
    drawer.rows = models;
    showRows(drawer);
  } catch {
    if (revision === drawer.revision) {
      drawer.rows = [];
      drawer.list.textContent = t("error");
    }
  }
}

function showRows(drawer) {
  drawer.list.replaceChildren();
  if (!drawer.rows.length) drawer.list.textContent = t("empty");
  for (const model of drawer.rows) {
    const row = document.createElement("p"), info = document.createElement("span");
    const names = model.names.join(" / ");
    info.textContent = names + " · " + (model.bytes / 1048576).toLocaleString(undefined, {maximumFractionDigits: 1}) + " MiB ";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-secondary";
    button.textContent = t(model.protected ? "protected" : "remove");
    button.disabled = !drawer.canRemove || model.protected || drawer.pending;
    button.addEventListener("click", async () => {
      if (button.disabled || drawer.pending || !drawer.canRemove) return;
      drawer.pending = true;
      showRows(drawer);
      try {
        if (await appConfirm(t("confirm") + "\n" + names, {title: t("remove")}) && drawer.canRemove)
          await postJson("/api/driving-models/downloads/remove", {model: model.id});
      } catch (error) {
        if (typeof showAppToast === "function") showAppToast(error.message || String(error), {tone: "error"});
      } finally {
        drawer.pending = false;
        await refresh(drawer);
      }
    });
    row.append(info, button);
    drawer.list.append(row);
  }
}
