import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import test from "node:test";
import { SERVICES } from "../src/features/cockpit/state.js";

const source = name => readFileSync(new URL(`../js/realtime/${name}.js`, import.meta.url), "utf8");
const section = (s, start, end) => s.slice(s.indexOf(start), s.indexOf(end, s.indexOf(start)));

test("parked viewing is not a source block; replay and hidden modes retain their own policy", () => {
  const context = vm.createContext({ isCarrotPageActive: () => true, isCarrotVisionActive: () => true,
    isCarrotRecordedReplayActive: () => false, isCarrotVisionParked: () => true, window: {} });
  vm.runInContext(section(source("app_realtime"), "function getCarrotVisionRealtimeBlockReason", "function isCarrotVisionRealtimeSourceReady"), context);
  assert.equal(vm.runInContext("getCarrotVisionRealtimeBlockReason()", context), "");
  context.isCarrotRecordedReplayActive = () => true;
  assert.equal(vm.runInContext("getCarrotVisionRealtimeBlockReason()", context), "recorded-replay");
});

test("parked source drops retained driving messages but recorded replay keeps its data", () => {
  let replay = false;
  const context = vm.createContext({ window: { CarrotDeviceRuntimeState: { isOffroad: true, isOnroad: false } },
    recordedReplayActive: () => replay, RAW_HUD_STATE: { carState: { vEgo: 20 } }, RAW_OVERLAY_STATE: {},
    RAW_STATE_UPDATED_AT: {}, RAW_STATE_RECEIVED_AT_MONOTONIC: {}, RAW_HUD_SERVICES: ["carState"],
    isOverlayStateService: () => false, setCarrotVisionState() {}, _hudMarkDirty() {}, emitCarrotRenderRequest() {} });
  vm.runInContext(section(source("vision_raw"), "const PARKED_DRIVING_SERVICES", "function applyCompactFrames"), context);
  assert.equal(vm.runInContext('applyCompactFrame("carState", {vEgo:30})', context), false);
  assert.equal(context.RAW_HUD_STATE.carState, undefined);
  replay = true;
  assert.equal(vm.runInContext('applyCompactFrame("carState", {vEgo:30})', context), true);
  assert.equal(context.RAW_HUD_STATE.carState.vEgo, 30);
  replay = false; context.window.CarrotDeviceRuntimeState.isOnroad = true;
  assert.equal(vm.runInContext('applyCompactFrame("carState", {vEgo:10})', context), true);
});

test("parked phase text follows actual stream progress instead of forcing the old parked wait", () => {
  const window = { addEventListener() {}, dispatchEvent() {} };
  const context = vm.createContext({ window, getUIText: key => key, CustomEvent: class {} });
  vm.runInContext(source("vision_state"), context);
  window.CarrotVisionSetState({ active: true, environment: { isOffroad: true, testActive: false } });
  window.CarrotVisionSetPhase(window.CarrotVisionPhase.RTC_CONNECTING);
  assert.equal(window.CarrotVisionState.statusText, "connecting");
  window.CarrotVisionSetPhase(window.CarrotVisionPhase.READY);
  assert.equal(window.CarrotVisionState.statusText, "connected");
});

test("shared cockpit packets determine tracking readiness independently of optional child streams", () => {
  const requested = new Set(), window = {CarrotCockpitSharedServices:["modelV2","livePose","liveCalibration"]};
  const context=vm.createContext({window, COMPACT_OVERLAY_READY:true, COCKPIT_SHARED_READY:false,
    isCarrotDriveDataRequested:key=>requested.has(key), RAW_TRACK_SERVICES:["liveTracks"],
    RAW_AR_SERVICES:["livePose","cameraOdometry","carrotNavi"]});
  vm.runInContext(section(source("vision_raw"), "function compactStateActive()", "function buildCompactStateUrl"),context);
  const services=()=>Array.from(vm.runInContext('compactDesiredServices()',context));
  assert.deepEqual(services(),[]);
  assert.equal(vm.runInContext('compactStateActive()',context),false);
  context.COCKPIT_SHARED_READY=true; context.COMPACT_OVERLAY_READY=false;
  assert.equal(vm.runInContext('compactStateActive()',context),true);
  requested.add('ar');assert.deepEqual(services(),['cameraOdometry','carrotNavi']);
  requested.add('tracks');assert.deepEqual(services(),['liveTracks','cameraOdometry','carrotNavi']);
  window.CarrotVisionReplay={isActive:()=>true};assert.deepEqual(services(),[]);
});

test("live cockpit requests missing camera and planner services only during the active stream", () => {
  const window={CarrotCockpitSharedServices:SERVICES,document:{body:{dataset:{cockpitLive:"true"}}}};
  const context=vm.createContext({window,TextDecoder,COMPACT_OVERLAY_REQUESTED:false,
    shouldRunCarrotVisionRealtime:()=>true,isCarrotDriveDataRequested:()=>false});
  vm.runInContext(source("vision_compact"),context);
  context.RAW_OVERLAY_SERVICES=window.CarrotVisionCompact.OVERLAY_SERVICES;
  vm.runInContext(section(source("vision_raw"), "function compactStateActive()", "function buildCompactStateUrl"),context);
  const services=()=>Array.from(vm.runInContext("compactDesiredServices()",context));
  assert.deepEqual(services(),[]);
  context.COMPACT_OVERLAY_REQUESTED=true;
  assert.deepEqual(services(),["roadCameraState","lateralPlan","liveDelay","liveTorqueParameters"]);
  window.CarrotVisionReplay={isActive:()=>true};
  assert.deepEqual(services(),[]);
  delete window.CarrotVisionReplay;
  context.shouldRunCarrotVisionRealtime=()=>false;
  assert.deepEqual(services(),[]);
  context.shouldRunCarrotVisionRealtime=()=>true;
  window.document.body.dataset.cockpitLive="false";
  assert.deepEqual(services(),[]);
});

test("split Live View decodes the additional camera stream for C3X and C4 projection", async () => {
  const window={CarrotCockpitSharedServices:SERVICES,CarrotVisionSetState(){},
    document:{body:{dataset:{cockpitLive:"true"}}}};
  let socket;
  const context=vm.createContext({window,TextDecoder,URLSearchParams,Blob,performance,console,
    location:{protocol:"http:",host:"localhost"},setTimeout:()=>1,clearTimeout(){},
    shouldRunCarrotVisionRealtime:()=>true,isCarrotDriveDataRequested:()=>false,
    WebSocket:class{constructor(url){socket=this;this.url=url;} close(){this.closed=true;}},
    emitCarrotRenderRequest(){}});
  vm.runInContext(source("vision_compact"),context);
  vm.runInContext(source("vision_raw"),context);
  const drive=source("home_drive");
  vm.runInContext(section(drive,"function normalizeEnumName","function isCalibrationComplete")+
    section(drive,"function selectRoadCameraProfile","function applyRoadCameraProfile"),context);
  const profile=device=>vm.runInContext(
    `selectRoadCameraProfile("${device}",window.CarrotOverlayState.roadCameraState?.sensor)?.key`,context);
  const api=window.CarrotVisionRaw;
  api.connectOverlay();
  assert.match(socket.url,/services=roadCameraState/);
  assert.equal(profile("mici"),undefined);
  for(const [device,sensor,key] of [["tizi",2,"ar_ox"],["mici",3,"os04c10"]]){
    const data=Uint8Array.of(67,86,83,49,11,0,1,0,42,0,0,0,sensor);
    await socket.onmessage({data});
    assert.equal(profile(device),key);
    assert.equal(api.hasCompactState(),false);
  }
  api.applyCompactFrames([{service:"modelV2",decoded:{frameId:42}}],{cockpitShared:true});
  assert.equal(api.hasCompactState(),true);
  await api.disconnectOverlay();
  assert.equal(socket.closed,true);
});
