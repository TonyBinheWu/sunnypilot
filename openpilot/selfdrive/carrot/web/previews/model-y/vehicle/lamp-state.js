// One display sample drives both rear brake lamps and all three indicators on
// each side. car.capnp reports the rear turn phase, not three bulb sensors.
const turnPhases = ["unknown", "dark", "left", "right", "both"];
const unavailable = Object.freeze({left:null, right:null, brake:null, lowBeam:null, highBeam:null});

const boolOrUnknown = value => typeof value === "boolean" ? value : null;

// sampleMs and nowMs are on the same monotonic timeline (live or replay).
// A retained activation request does not preserve the OEM flash phase.
export function readLampState(carState, sampleMs, nowMs) {
  if (carState?.canValid !== true || carState.canTimeout !== false ||
      !Number.isFinite(sampleMs) || !Number.isFinite(nowMs) || nowMs < sampleMs || nowMs - sampleMs >= 500) return unavailable;

  const rawPhase = carState.turnLampState;
  const phase = Number.isInteger(rawPhase) ? turnPhases[rawPhase] : rawPhase;
  const hasPhase = carState.turnLampPhaseValid === true && turnPhases.indexOf(phase) > 0;
  const hasHeadlights = carState.lightingStateValid === true;
  return {
    left: hasPhase ? phase === "left" || phase === "both" : null,
    right: hasPhase ? phase === "right" || phase === "both" : null,
    brake: carState.brakeLampState === "on" || carState.brakeLampState === 2 ? true :
           carState.brakeLampState === "off" || carState.brakeLampState === 1 ? false : null,
    lowBeam: hasHeadlights ? boolOrUnknown(carState.lowBeamOn) : null,
    highBeam: hasHeadlights ? boolOrUnknown(carState.highBeamOn) : null,
  };
}

// Explicit OEM off and on both establish that a lamp is observable.
export function observeLampSupport(seen, lamps) {
  for (const key of ["left","right","brake","lowBeam","highBeam"]) {
    if (typeof lamps[key] === "boolean") seen.add(key);
  }
}
