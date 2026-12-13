"""Explicit platform scope; never infer steering authority from a model name."""

PHASE1_PLATFORMS = frozenset({
  'KIA_EV6', 'KIA_EV6_PE',
  'HYUNDAI_IONIQ_5', 'HYUNDAI_IONIQ_5_PE', 'HYUNDAI_IONIQ_5_N',
  'KIA_CARNIVAL_4TH_GEN',
  'KIA_SORENTO', 'KIA_SORENTO_4TH_GEN', 'KIA_SORENTO_2024', 'KIA_SORENTO_HEV_4TH_GEN',
})


# Separate from Phase 1: this switch only adjusts the model curvature filter.
# Deliberately exclude KIA_NIRO_PHEV and KIA_OPTIMA_G4 (minimum steer speed
# above the entire turn-in range). New platforms require an explicit review.
KIA_TURN_PLATFORMS = frozenset({
  'KIA_FORTE', 'KIA_K5_2021', 'KIA_K5_HEV_2020', 'KIA_K5_DL3_24', 'KIA_K5_DL3_24_HEV',
  'KIA_K8_HEV_1ST_GEN', 'KIA_NIRO_EV', 'KIA_NIRO_EV_2ND_GEN', 'KIA_NIRO_PHEV_2022',
  'KIA_NIRO_HEV_2021', 'KIA_NIRO_HEV_2ND_GEN', 'KIA_OPTIMA_G4_FL', 'KIA_OPTIMA_H',
  'KIA_OPTIMA_H_G4_FL', 'KIA_SELTOS', 'KIA_SPORTAGE_5TH_GEN', 'KIA_SORENTO',
  'KIA_SORENTO_4TH_GEN', 'KIA_SORENTO_2024', 'KIA_SORENTO_HEV_4TH_GEN',
  'KIA_STINGER', 'KIA_STINGER_2022', 'KIA_CEED', 'KIA_EV4', 'KIA_EV6', 'KIA_EV6_PE',
  'KIA_EV5', 'KIA_CARNIVAL_4TH_GEN', 'KIA_MOHAVE', 'KIA_K5', 'KIA_K5_HEV',
  'KIA_K5_HEV_2022', 'KIA_K7', 'KIA_K7_HEV', 'KIA_K7_PE', 'KIA_K7_HEV_PE', 'KIA_K9',
  'KIA_EV_SK3', 'KIA_EV9', 'KIA_EV3', 'KIA_PV5', 'KIA_RAY_EV',
})


def kia_turn_enabled(cp, params):
  return (cp.brand == 'hyundai' and cp.carFingerprint in KIA_TURN_PLATFORMS
          and not cp.dashcamOnly and not cp.notCar and cp.steerControlType in ('torque', 'angle')
          and cp.minSteerSpeed < 30 / 3.6 and params.get_bool('KiaTurnInAssist'))


def supports_phase1(cp):
  return (cp.brand == 'hyundai' and cp.carFingerprint in PHASE1_PLATFORMS
          and not cp.dashcamOnly and not cp.notCar and cp.steerControlType in ('torque', 'angle'))


def phase1_enabled(cp, params):
  return supports_phase1(cp) and params.get_bool('HkgPhase1Assist')
