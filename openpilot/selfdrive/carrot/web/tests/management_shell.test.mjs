import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { CONSOLE_TEXT, consoleText } from "../src/features/management/console_text.js";
import { DOCK, dockPage, homeSection } from "../src/features/management/shell.js";

test("every page belongs to one bar entry and returns to a home section", () => {
  const targets = new Set(DOCK.map(([, , target]) => target));
  for (const page of ["overview", "setting", "tools", "terminal", "car", "branch", "logs", "deviceVision", "carrot"]) assert.ok(targets.has(dockPage(page)), page);
  assert.equal(homeSection("setting"), "advanced");
  assert.equal(homeSection("car"), "car");
});

test("map messages exist in all four languages for every server state", () => {
  for (const stage of ["failed", "unavailable", "space", "badfile", "invalid"]) assert.equal(CONSOLE_TEXT["map_" + stage]?.length, 4, stage);
  for (const [key] of DOCK) assert.equal(CONSOLE_TEXT[key].length, 4);
  assert.match(consoleText("confirmMap", { name: "台灣" }, { LANG: "zh-TW" }), /台灣/);
});

test("separate documents load the shared look and bar", () => {
  for (const name of ["navigation.html", "task-manager.html", "remote-screen.html"]) {
    const html = readFileSync(new URL("../" + name, import.meta.url), "utf8");
    for (const asset of ["/css/console.css", "/css/documents.css", "/js/shared/manager_dock.js"]) assert.ok(html.includes(asset), name + asset);
  }
});

test("the tool directory finds the map under its common names", () => {
  const source = readFileSync(new URL("../src/features/management/tools.js", import.meta.url), "utf8");
  assert.match(source, /"offlineMaps", "maps"[^\n]*title = "OSM[^"]*離線地圖/);
});
