import test from "node:test";
import assert from "node:assert/strict";
import {setImmediate as nextTurn} from "node:timers/promises";
import {createLampPreview} from "../previews/model-y/vehicle/lamp-preview.js";

test("a hidden or dismissed lamp page releases its receiver and resumes one fresh connection", async t => {
  const sockets = [];
  const env = {
    document: {hidden:true, querySelector:() => null},
    location: {host:"127.0.0.1:7000", protocol:"http:"},
    WebSocket: class {
      constructor() { sockets.push(this); }
      close() { this.closed = true; }
    },
  };
  for (const [name,value] of Object.entries(env)) {
    const previous = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, {configurable:true, value});
    t.after(() => {
      if (previous) Object.defineProperty(globalThis, name, previous);
      else delete globalThis[name];
    });
  }
  let mode = null;
  const ui = createLampPreview({setMode:value => { mode=value; }, setLamps() {}}, () => {});
  t.after(() => ui.suspend());
  ui.readCurrentDevice();
  assert.equal(sockets.length, 0);

  document.hidden=false;
  ui.resume();
  ui.suspend(); // Leaving before the dynamic import resolves must cancel the opening.
  await import("../previews/model-y/vehicle/lamp-receiver.js");
  await nextTurn();
  assert.equal(sockets.length, 0);

  ui.resume();
  ui.resume(); // pageshow and visibilitychange may both arrive.
  await nextTurn();
  assert.equal(sockets.length, 1);
  assert.equal(mode, "unknown");
  ui.suspend();
  assert.equal(sockets[0].closed, true);
  ui.resume();
  await nextTurn();
  assert.equal(sockets.length, 2);
  assert.equal(mode, "unknown");
  ui.suspend();
  assert.equal(sockets[1].closed, true);
});
