import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { FULL_BRANDS, attentionChecks, harnessChoices, modelRows, modelSummary, powerChoices, powerLabel, resourceValues, steeringGroups, stepValue, updateState, vehicleRows } from "../src/features/management/console_model.js";
import { CONSOLE_TEXT, consoleText } from "../src/features/management/console_text.js";

const models = [{ id: "a", name: "Alpha", size: "small", source: "sunnypilot" }, { id: "b", name: "Beta", size: "small", source: "carrot-wip" },
  { id: "lat2v", name: "lat2v", size: "large", source: "carrot-wip" }];
const choice = { small: "a", large: "lat2v", primary: "internal" };

test("the home page names the same fully supported brands as the device", () => {
  const profile = readFileSync(new URL("../../../../common/vehicle_profile.py", import.meta.url), "utf8");
  assert.deepEqual(FULL_BRANDS, [...profile.match(/FULL_BRANDS = \(([^)]+)\)/)[1].matchAll(/"(\w+)"/g)].map(match => match[1]));
});

test("legacy cruise sync stays visible only where it is already used", () => {
  assert.deepEqual(harnessChoices(0), [0, 1, 3]);
  assert.deepEqual(harnessChoices(2), [0, 1, 2, 3]);
});

test("only the steering settings of this car are listed", () => {
  assert.deepEqual(steeringGroups(null), []);
  assert.deepEqual(steeringGroups({ choices: { KiaTurnInAssist: [0, 1] }, ranges: { SteerActuatorDelay: [0, 300] } }),
    [["assist", ["KiaTurnInAssist"]], ["fine", ["SteerActuatorDelay"]]]);
  assert.deepEqual([stepValue(300, 1, [0, 300]), stepValue(1, -1, [1, 30]), stepValue(5, 1, [0, 300]), stepValue(undefined, 1, [1, 30])], [300, 1, 6, 2]);
  for (const key of ["servo", "torque", "assist", "fine"]) assert.ok(CONSOLE_TEXT["steer_" + key] && CONSOLE_TEXT["steerHelp_" + key], key);
  for (const key of ["Ev6AngleServo", "Ev6ServoLearning", "SteerSpeedBands", "band_maximum", "band_up", "band_down", "KiaTaco2Torque", "CustomSteerMax", "LowSpeedSteerReserve", "HkgPhase1Assist", "KiaTurnInAssist",
    "SteerActuatorDelay", "LatSmoothSec", "CustomSR", "CustomSteerDeltaUp", "CustomSteerDeltaDown", "Ev6AngleServo_1", "Ev6AngleServo_2",
    "Ev6ServoLearning_1", "Ev6ServoLearning_2", "servoBlocked_demand", "servoBlocked_custom"]) assert.ok(CONSOLE_TEXT[key], key);
});

test("the power-off time matches the menu on the device and keeps another saved value", () => {
  const menu = readFileSync(new URL("../../../ui/widgets/auto_power_off.py", import.meta.url), "utf8");
  assert.deepEqual(powerChoices(60), /PRESETS = \(([\d, ]+)\)/.exec(menu)[1].split(",").map(Number));
  assert.deepEqual(powerChoices(90).slice(4, 6), [60, 90]);
  assert.deepEqual(powerChoices(null).length, 8);
  assert.equal(powerLabel(0)[0], "powerNow");
  assert.deepEqual([powerLabel(90), powerLabel(180)], [["minutes", { count: 90 }], ["hours", { count: 3 }]]);
  for (const minutes of powerChoices(90)) assert.ok(powerLabel(minutes)[0] in CONSOLE_TEXT);
});

test("model status separates this boot, the next boot and preparation", () => {
  const same = modelSummary({ boot: choice, next: choice }, models);
  assert.equal(same.current, "Alpha");
  assert.equal(same.pending, false);
  const next = modelSummary({ boot: choice, next: { ...choice, small: "b", primary: "auto" }, job: { state: "preparing", model: "b", progress: { phase: "downloading", received: 1, total: 4 } } }, models);
  assert.equal(next.next, "lat2v / Beta");
  assert.deepEqual([next.pending, next.preparing, next.percent, next.job], [true, true, 25, "Beta"]);
  assert.equal(modelSummary({ boot: choice, next: choice, job: { state: "failed", model: "b", detail: "disk" } }, models).detail, "disk");
});

test("model search keeps the selection first and blocks an unsupported large model", () => {
  const selector = { next: { ...choice, small: "b" }, lat2v_supported: false };
  assert.deepEqual(modelRows(models, selector, "small").map(row => [row.id, row.selected]), [["b", true], ["a", false]]);
  assert.deepEqual(modelRows(models, selector, "small", " ALP ").map(row => row.id), ["a"]);
  assert.equal(modelRows(models, selector, "large")[0].disabled, true);
  assert.equal(modelRows(models, { ...selector, lat2v_supported: true }, "large")[0].disabled, false);
});

test("a failed check is never presented as up to date", () => {
  assert.equal(updateState(null).key, "updateUnknown");
  assert.equal(updateState({ state: "error", behind: 0 }).key, "updateUnknown");
  assert.deepEqual(updateState({ state: "ok", behind: 3 }), { key: "updateReady", count: 3 });
  assert.equal(updateState({ state: "ok", behind: 0 }).key, "upToDate");
});

test("missing measurements are not shown as zero", () => {
  assert.deepEqual(resourceValues(null), { cpu: "—", gpu: "—", memory: "—", temperature: "—" });
  assert.deepEqual(resourceValues({ cores: [10, 30], gpu: 5, memory: { total: 4, free: 1 }, temps: [["a", 40], ["b", 61.4]] }),
    { cpu: "20%", gpu: "5%", memory: "75%", temperature: "61 °C" });
  assert.deepEqual(attentionChecks([{ level: "info" }, { level: "warn" }, { level: "error" }, { level: "unknown" }]).length, 2);
});

test("the vehicle card fits the car and never guesses a level", () => {
  const distance = { driving: false, last: { driven: 12.34, assisted: 10 }, total: { assisted: 60, both: 40, longitudinal: 5, lateral: 15 } };
  const info = extra => vehicleRows({ powertrain: "electric", voltage: 12.4, level: null, metric: true, distance, ...extra });
  assert.deepEqual(info().vehicle, [["lowVoltage", "12.4 V", null], ["highVoltage", null, null]]);
  assert.deepEqual(info({ level: 60, level_at_start: true }).vehicle[1], ["highVoltage", "60%", null, "levelAtStart"]);
  assert.deepEqual(info({ level_at_start: true }).vehicle[1], ["highVoltage", null, null, "levelNoAnswer"]);
  assert.deepEqual(info({ powertrain: "fuel", level: 55, voltage: 11.5 }).vehicle, [["lowVoltage", "11.5 V", "bad"], ["fuelLevel", "55%", null]]);
  assert.deepEqual(info({ powertrain: "unknown", voltage: null }).vehicle, [["lowVoltage", "—", null]]);
  assert.deepEqual(info().last, { name: "lastTrip", value: "12.3 km", assisted: "10.0 km" });
  assert.deepEqual(info().total.map(row => row[1]), ["60.0 km", "40.0 km", "5.0 km", "15.0 km"]);
  assert.equal(info({ metric: false }).total[0][1], "37.3 mi");
  for (const [name] of [...info().vehicle, ...info({ powertrain: "hybrid" }).vehicle, ...info().total]) assert.ok(CONSOLE_TEXT[name], name);
  for (const name of ["lastTrip", "thisTrip"]) assert.ok(CONSOLE_TEXT[name], name);
});

test("the offline maps page switches both curve assists and reads them back", () => {
  const source = readFileSync(new URL("../src/features/management/console.js", import.meta.url), "utf8");
  const page = source.slice(source.indexOf("    maps() {"), source.indexOf("navigationData(megabytes),"));
  assert.match(page, /\["SunnyVisionCurve", "SunnyMapCurve"\]\.map\(curveCard\)/);
  assert.match(source, /params_bulk\?names=[^"]*SunnyVisionCurve,SunnyMapCurve/);
  assert.match(source, /curveCard = name =>[\s\S]{0,400}saveAssist\(name, value\)/);
  for (const key of ["curvesHelp", "SunnyVisionCurve", "help_SunnyVisionCurve", "SunnyMapCurve", "help_SunnyMapCurve"]) assert.equal(CONSOLE_TEXT[key].length, 4, key);
});

test("every label exists in the four languages and is used with its values", () => {
  for (const [key, row] of Object.entries(CONSOLE_TEXT)) {
    assert.equal(row.length, 4, key);
    const names = text => [...text.matchAll(/\{(\w+)\}/g)].map(match => match[1]).sort().join();
    for (const text of row) assert.ok(text && names(text) === names(row[0]), key);
  }
  const target = web_language => ({ CarrotWebSettingsState: { web_language } });
  assert.equal(consoleText("updateReady", { count: 2 }, target("zh-tw")), "有 2 個更新可安裝");
  assert.equal(consoleText("car", {}, target("zh")), "车辆与线束");
  assert.equal(consoleText("car", {}, target("ko")), "차량 및 배선");
  assert.equal(consoleText("car", {}, target("fr")), "Vehicle & harness");
  const source = readFileSync(new URL("../src/features/management/console.js", import.meta.url), "utf8");
  for (const [, key] of source.matchAll(/\bt\("(\w+)"[),]/g)) assert.ok(key in CONSOLE_TEXT, key);
});
