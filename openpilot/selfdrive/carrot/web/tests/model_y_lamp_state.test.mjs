import test from "node:test";
import assert from "node:assert/strict";
import {observeLampSupport, readLampState} from "../previews/model-y/vehicle/lamp-state.js";

const unknown = {left:null, right:null, brake:null, lowBeam:null, highBeam:null};
const sample = {canValid:true, canTimeout:false, turnLampPhaseValid:true, brakeLampState:"on", lightingStateValid:true, lowBeamOn:true, highBeamOn:false};
const read = (overrides, age = 0) => readLampState({...sample, ...overrides}, 1000, 1000 + age);

test("five reported phases retain their identity on both numeric and named recordings", () => {
  const phases = [["unknown", null, null], ["dark", false, false], ["left", true, false], ["right", false, true], ["both", true, true]];
  for (const [code, [name, left, right]] of phases.entries()) {
    for (const turnLampState of [code, name]) {
      assert.deepEqual(read({turnLampState}), {left, right, brake:true, lowBeam:true, highBeam:false});
    }
  }
  for (const turnLampState of [false, 5, "4", undefined]) assert.equal(read({turnLampState}).left, null);
  for (const turnLampPhaseValid of [undefined, false, 1]) assert.equal(read({turnLampPhaseValid, turnLampState:"both"}).left, null);
});

test("a blinker's requested side and browser clock never manufacture an illuminated phase", () => {
  for (const age of [0, 32, 250, 499.9]) {
    assert.equal(read({leftBlinker:true, rightBlinker:true}, age).left, null);
    assert.equal(read({turnLampState:"dark", rightBlinker:true}, age).right, false);
    assert.equal(read({turnLampState:"left"}, age).left, true);
  }
});

test("both lamp clocks and CAN health must be current", () => {
  for (const now of [-1, 500, Infinity, NaN]) assert.deepEqual(readLampState(sample, 0, now), unknown);
  assert.deepEqual(readLampState(sample, NaN, 0), unknown);
  for (const flags of [{canValid:false}, {canValid:undefined}, {canTimeout:true}, {canTimeout:undefined}]) {
    assert.deepEqual(read(flags), unknown);
  }
});

test("retain actual off, unsupported lighting, incomplete values and independent brake status", () => {
  assert.deepEqual(read({lightingStateValid:false, turnLampState:"right", brakeLampState:"off"}), {
    left:false, right:true, brake:false, lowBeam:null, highBeam:null,
  });
  assert.deepEqual(read({lowBeamOn:undefined, highBeamOn:true, brakeLampState:undefined, brakeLights:true, brakePressed:true, aEgo:-4}), {
    left:null, right:null, brake:null, lowBeam:null, highBeam:true,
  });
});

test("only the reported brake lamp establishes support including an initial observed off", () => {
  const seen = new Set();
  for (const brakeLampState of [undefined, "unknown", 0, 3, true, "1"]) {
    const lamps = read({brakeLampState, brakeLights:true, brakePressed:true, lightingStateValid:false});
    assert.equal(lamps.brake,null);
    observeLampSupport(seen,lamps);
    assert.equal(seen.size,0);
  }
  for (const [brakeLampState, expected] of [["off",false], [1,false], ["on",true], [2,true]]) {
    const lamps = read({brakeLampState, brakeLights:!expected, lightingStateValid:false});
    assert.equal(lamps.brake,expected);
    observeLampSupport(seen,lamps);
    assert.deepEqual([...seen],["brake"]);
  }
});
