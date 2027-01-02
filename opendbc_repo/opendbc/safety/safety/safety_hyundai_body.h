#pragma once

#include "safety_hyundai_park_steer.h"

// Locking, unlocking and the tailgate of an EV6 through its body computer (0x770), in P and standing only. Agreed to by the owner on 2027-01-02.
// Exactly these requests can get out, nothing else to that computer and to no other one:
//   10 03  a diagnostic session        2F BC 10 03  lock        2F BC 11 03  unlock        2F BC 09 03  the tailgate
//   2F BC xx 00  take it back          10 01  end the session
// Off unless the car was started with HyundaiSafetyFlags.CANFD_BODY. Driving is not touched: nothing here is allowed out of P, while the car
// moves or while openpilot may control.
#define HYUNDAI_BODY_ADDR 0x770
#define HYUNDAI_BODY_FRESH_US 100000U
#define HYUNDAI_BODY_AGAIN_US 2000000U   // from one session to the next
#define HYUNDAI_BODY_OPEN_US 4000000U    // a session takes one command, and not later than this

static bool hyundai_body_enabled;
static HyundaiParkInput hyundai_body_parked, hyundai_body_standing;
static bool hyundai_body_asked, hyundai_body_used;
static uint32_t hyundai_body_asked_at;

static void hyundai_body_init(bool enabled) {
  const HyundaiParkInput unknown = {0U, false};
  hyundai_body_enabled = enabled;
  hyundai_body_parked = unknown;
  hyundai_body_standing = unknown;
  hyundai_body_asked = hyundai_body_used = false;
  hyundai_body_asked_at = 0U;
}

static void hyundai_body_rx(const CANPacket_t *pkt, uint32_t now) {
  if (hyundai_body_enabled && (GET_BUS(pkt) == 0)) {
    const int addr = GET_ADDR(pkt);
    const int len = GET_LEN(pkt);
    if (addr == 0x35) {  // P, and the gas pedal is not touched
      hyundai_park_heard(&hyundai_body_parked, (len == 32) && ((GET_BYTE(pkt, 24) & 7U) == 0U) && (GET_BYTE(pkt, 5) == 0U) &&
                         (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt)), now);
    } else if (addr == 0xA0) {
      bool standing = (len == 24) && (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
      for (int i = 8; i < 16; i += 2) {
        standing = standing && ((GET_BYTES(pkt, i, 2) & 0x3FFFU) == 0U);
      }
      hyundai_park_heard(&hyundai_body_standing, standing, now);
    } else {
      // not one of ours
    }
  }
}

static bool hyundai_body_ready(uint32_t now) {
  return hyundai_body_enabled && !relay_malfunction && !controls_allowed &&
         hyundai_park_fresh(&hyundai_body_parked, now, HYUNDAI_BODY_FRESH_US) && hyundai_park_fresh(&hyundai_body_standing, now, HYUNDAI_BODY_FRESH_US);
}

static bool hyundai_body_tx(const CANPacket_t *pkt, uint32_t now) {
  const uint32_t first = GET_BYTES(pkt, 0, 4);
  const uint32_t rest = GET_BYTES(pkt, 4, 4);
  const bool shaped = hyundai_body_enabled && (GET_BUS(pkt) == 0) && (GET_LEN(pkt) == 8) && !relay_malfunction;
  const bool known = (first == 0x10BC2F04U) || (first == 0x11BC2F04U) || (first == 0x09BC2F04U);
  bool ok = false;
  if (shaped && (rest == 0U) && ((first == 0x00011002U) || known)) {
    ok = hyundai_body_asked;  // the way back is always open
  } else if (shaped && (rest == 0U) && (first == 0x00031002U)) {
    ok = hyundai_body_ready(now) && (!hyundai_body_asked || (get_ts_elapsed(now, hyundai_body_asked_at) >= HYUNDAI_BODY_AGAIN_US));
    if (ok) {
      hyundai_body_asked = true;
      hyundai_body_used = false;
      hyundai_body_asked_at = now;
    }
  } else if (shaped && (rest == 3U) && known) {
    ok = hyundai_body_ready(now) && hyundai_body_asked && !hyundai_body_used && (get_ts_elapsed(now, hyundai_body_asked_at) < HYUNDAI_BODY_OPEN_US);
    hyundai_body_used = hyundai_body_used || ok;
  } else {
    // nothing else
  }
  return ok;
}
