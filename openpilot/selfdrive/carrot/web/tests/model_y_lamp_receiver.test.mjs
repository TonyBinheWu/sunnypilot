import test from "node:test";
import assert from "node:assert/strict";
import {inflateSync} from "node:zlib";
import {createLampReceiver} from "../previews/model-y/vehicle/lamp-receiver.js";

// Synthetic Event.new_message().init("carState") serialized by pycapnp
// 2.2.4 against this checkout's log.capnp and car.capnp, then zlib-compressed.
const bytes = {
  left:"eNpjYGBg0GGAACYGRoZLTNM8QWxRBgSQZuBFcFgYGQY72AD0CSHARGc3AQBFQgLZ",
  right:"eNpjYGBg0GGAACYGRoZLTNM8QWxRBgSQZuCFswVYGBkGO7jAwExQDb19AQBrZAMJ",
  both:"eNpjYGBg0GGAACYGRoZLTNM8QWxRBgSQZuAFkhMcQGwBFiaGwQ4+MLAQVENvXwAAgksD/A==",
  dark:"eNpjYGBg0GGAACYGRoZLTNM8QWxRBgSQZuBFcFgYGQY7mMBA2I309gUAMcACtw==",
  unknown:"eNpjYGBg0GGAACYGRoZLTNM8QWxRBgSQZuBFcFgYGUYB6QAA3W8CJQ==",
  invalid:"eNpjYGBg0GGAACYGRoZLTNM8QWxRIBsGpBl44WwBFoT4YAUfGFgIqmGis5sAgDQDLA==",
  "unverified-left":"eNpjYGBg0GGAACYGRoZLTNM8QWxRBgSQZuBFcFgYGQY7MAD6hBBgorObAPszAlk=",
  "legacy-left":"eNpjYGBg0GaAACYGRoZLTNM8QWxRBgSQYuCFswVYGBkGOzAA+mSwAAD4AwJl",
};
function frame(phase, sourceMs) {
  const payload = Uint8Array.from(inflateSync(Buffer.from(bytes[phase], "base64"))).buffer;
  new DataView(payload).setBigUint64(16, BigInt(sourceMs)*1000000n, true);
  return payload;
}
test("real Cap'n Proto captures retain left, right, both, dark, gear, validity and independent beams", () => {
  for (const [name, brake, low, high] of [
    ["left","on",true,false],["right","off",false,true],["both","on",true,true],["dark","off",false,false],["unknown","unknown",false,false],
  ]) {
    const {valid, service, decoded, logMonoTime} = globalThis.CarrotRawCapnp.decodeCarLampEvent(frame(name,5000));
    assert.equal(service,"carState");
    assert.equal(logMonoTime,5000000000);
    assert.equal(valid,true);
    assert.equal(decoded.brakeLampState,brake);
    assert.equal(decoded.brakeLights,undefined);
    assert.equal(decoded.lowBeamOn,low);
    assert.equal(decoded.highBeamOn,high);
    assert.equal(decoded.turnLampState,name);
    assert.equal(decoded.turnLampPhaseValid,name !== "unknown");
    assert.equal(decoded.lightingStateValid,name !== "unknown");
    assert.equal(decoded.gearShifter,name === "both" ? "drive" : "park");
    assert.equal(decoded.vEgo,name === "both" ? 4.5 : 0);
  }
  assert.equal(globalThis.CarrotRawCapnp.decodeCarLampEvent(frame("invalid",5000)).valid,false);
  const truncated = new Uint8Array(frame("both",5000));
  assert.equal(globalThis.CarrotRawCapnp.decodeCarLampEvent(truncated.subarray(0,55)),null);
  // An older struct has a shorter inline data section. The first pointer
  // words are nonzero and must never be interpreted as light status.
  const old = frame("legacy-left",5000);
  assert.equal(globalThis.CarrotRawCapnp.decodeCarLampEvent(old).decoded.brakeLampState,null);
  assert.equal(globalThis.CarrotRawCapnp.decodeCarLampEvent(old).decoded.turnLampPhaseValid,null);
  assert.equal(globalThis.CarrotRawCapnp.decodeCarLampEvent(old).decoded.turnLampState,"left");
  const unverified = globalThis.CarrotRawCapnp.decodeCarLampEvent(frame("unverified-left",5000));
  assert.equal(unverified.decoded.turnLampState,"left");
  assert.equal(unverified.decoded.turnLampPhaseValid,false);
  new DataView(old).setUint16(36,18,true);
  const ev = globalThis.CarrotRawCapnp.decodeCarLampEvent(old);
  assert.equal(ev.decoded.turnLampState,null);
  assert.equal(ev.decoded.lightingStateValid,null);
  new DataView(old).setUint16(24,22,true); // a carControl event
  assert.equal(globalThis.CarrotRawCapnp.decodeCarLampEvent(old),null);
});
test("receiver has no send path, ignores duplicate timestamps, expires lagged input, and clears on disconnect", t => {
  let local = 0;
  t.mock.method(performance, "now", () => local);
  t.mock.timers.enable({apis:["setTimeout"]});
  const sockets = [];
  const original = globalThis.WebSocket;
  globalThis.WebSocket = class {
    constructor(url){ this.url = url; sockets.push(this); }
    close(){ this.closed = true; }
    emit(data){ this.onmessage({data}); }
  };
  t.after(() => { globalThis.WebSocket = original; });
  const statuses = [], samples = [];
  const cb = {onSample:(data,at) => samples.push([data,at]), onStatus:s => statuses.push(s)};
  assert.throws(() => createLampReceiver("wss://example.invalid/ws/other",cb));
  assert.equal(sockets.length,0);
  const receiver = createLampReceiver("ws://127.0.0.1:7000/ws/raw/carState",cb);
  const [ws] = sockets;
  const hello = JSON.stringify({type:"hello",service:"carState",protocolVersion:1,mode:"raw-capnp-relay",wireFormat:"cereal-event-capnp"});
  ws.emit(hello);
  ws.emit(frame("dark",4000));
  local=50; ws.emit(frame("left",4050));
  assert.equal(samples.at(-1)[0].turnLampState,"left");
  local=80; ws.emit(frame("right",4050));
  assert.equal(samples.length,1);
  local=100; ws.emit(frame("invalid",4100));
  assert.equal(samples.at(-1)[0],null);
  local=800; ws.emit(frame("right",4180));
  assert.equal(statuses.at(-1),"stale");
  local=820; ws.emit(frame("right",4820));
  assert.equal(samples.at(-1)[0].turnLampState,"right");
  assert.equal(samples.at(-1)[1],820);
  local=1320; t.mock.timers.tick(500);
  assert.equal(statuses.at(-1),"stale");
  assert.equal(samples.at(-1)[0],null);
  local=1350;ws.emit(frame("both",5350)); ws.onclose();
  assert.equal(statuses.at(-1),"disconnected"); assert.equal(samples.at(-1)[0],null);
  t.mock.timers.tick(1100);
  assert.equal(sockets.length,2);
  receiver.close(); t.mock.timers.tick(20000);
  assert.equal(sockets.length,2);assert.ok(sockets[1].closed);
});
