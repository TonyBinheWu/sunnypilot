#!/usr/bin/env bash

export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1

# models get lower priority than ui
# - ui is ~5ms
# - modeld is 20ms
# - DM is 10ms
# in order to run ui at 60fps (16.67ms), we need to allow
# it to preempt the model workloads. we have enough
# headroom for this until ui is moved to the CPU.
export QCOM_PRIORITY=12
export STAGING_ROOT="/data/safe_staging"

# The running updater also sources the staged copy of this file. Keep the
# version and partition list paired, including on the first upgrade from bt1.
unset AGNOS_MANIFEST
agnos_model_path=/sys/firmware/devicetree/base/model
if [ ! -f /AGNOS ]; then
  agnos_model_path="${AGNOS_DEVICE_MODEL_PATH:-$agnos_model_path}"
fi
agnos_model=""
if [ -r "$agnos_model_path" ]; then
  agnos_model="$(tr -d '\000\r\n' < "$agnos_model_path" | tr '[:upper:]' '[:lower:]')"
fi
case "${agnos_model#comma }" in
  tizi|mici)
    export AGNOS_VERSION="20.8"
    export AGNOS_MANIFEST="openpilot/system/hardware/tici/agnos.json"
    ;;
  tici|c3)
    export AGNOS_VERSION="19.8-carrot-bt1"
    export AGNOS_MANIFEST="openpilot/system/hardware/tici/agnos-tici.json"
    ;;
  *)
    if [ -f /AGNOS ] || [ -n "${AGNOS_DEVICE_MODEL_PATH:-}" ]; then
      echo "AGNOS update blocked: unreadable or unsupported device model" >&2
      unset AGNOS_VERSION
      return 1
    fi
    export AGNOS_VERSION="${AGNOS_VERSION:-20.8}"
    ;;
esac
unset agnos_model_path agnos_model

# A manually selected, verified Studio release takes effect only on the next boot.
if [ -z "${CARROT_BIG_MODEL_MANIFEST:-}" ]; then
  studio_manifest="$(python3 -m openpilot.sunnypilot.formosalink.training_models manifest-url 2>/dev/null)"
  if [ -n "$studio_manifest" ]; then export CARROT_BIG_MODEL_MANIFEST="$studio_manifest"; fi
  unset studio_manifest
fi
