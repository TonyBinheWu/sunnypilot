import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import test from "node:test";
import { showroomModels } from "../src/features/cockpit/showroom.js";
import { homeVehicle } from "../src/features/management/vehicle_view.js";

const ev6 = { CarName: "KIA_EV6", CarSelected3: "" };

test("the home uses the cockpit app's model for the recognized vehicle", () => {
  const skin = homeVehicle(ev6);
  assert.equal(skin.id, "ev6");
  assert.deepEqual([skin.paintId, skin.finish, skin.livery], ["white", "gloss", "none"]);
  assert.ok(Object.hasOwn(showroomModels, skin.id));
  for (const id of Object.keys(showroomModels)) assert.ok(existsSync(new URL("../assets/showroom/" + id + ".bin", import.meta.url)), id);
});

test("model, colour and trim chosen in the app are shared", () => {
  const settings = { vision_vehicle_model: "sorento", vision_vehicle_color: "blue" }, stored = { carrot_showroom_finish: "matte", carrot_showroom_livery: "rally" };
  const skin = homeVehicle(ev6, key => settings[key], key => stored[key]);
  assert.deepEqual([skin.id, skin.paintId, skin.finish, skin.livery], ["sorento", "blue", "matte", "rally"]);
  assert.equal(homeVehicle(ev6, () => "auto").id, "ev6");
});

test("an unknown vehicle is not shown as a specific model", () => {
  assert.equal(homeVehicle({}).id, "generic");
  assert.equal(homeVehicle({ CarName: "../../x" }, () => "../secret").id, "generic");
});
