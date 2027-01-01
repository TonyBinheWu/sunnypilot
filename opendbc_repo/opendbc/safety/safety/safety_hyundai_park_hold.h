#pragma once

#include "safety_hyundai_park_steer.h"

// A test whether an EV6 takes its parking ECU's request for control from us, as a first step towards moving it that way: in P, standing, for at most
// three seconds. 0x165 and 0x16A go out right behind the stock frames and are those frames with state 4 (ask), then 5 (active), and 'hold still'.
// The car's own parking begins the same way while it is still in P. The gear, the speed and the pedal that 0x16A can ask for are always sent as
// zero here, and the steering angle is the one the wheel has. The host names nothing but the state.
#define HYUNDAI_HOLD_ASK 4U
#define HYUNDAI_HOLD_ACTIVE 5U
#define HYUNDAI_HOLD_STANDBY 3U
#define HYUNDAI_HOLD_STILL 6U            // low bits of byte 18, 0 is 'go'
#define HYUNDAI_HOLD_LONGEST_US 3000000U
#define HYUNDAI_HOLD_PAUSE_US 5000000U

static HyundaiParkInput hyundai_hold_parked, hyundai_hold_standing;
static volatile bool hyundai_hold_wish;
static uint8_t hyundai_hold_wish_state;
static uint32_t hyundai_hold_wish_at;
static bool hyundai_hold_sent, hyundai_hold_used;
static uint32_t hyundai_hold_sent_at, hyundai_hold_since;

static void hyundai_hold_init(void) {
  const HyundaiParkInput unknown = {0U, false};
  hyundai_hold_parked = unknown;
  hyundai_hold_standing = unknown;
  hyundai_hold_wish = false;
  hyundai_hold_wish_state = 0U;
  hyundai_hold_sent = hyundai_hold_used = false;
  hyundai_hold_wish_at = hyundai_hold_sent_at = hyundai_hold_since = 0U;
}

static void hyundai_hold_rx(const CANPacket_t *pkt, uint32_t now) {
  if (hyundai_park_enabled && (GET_BUS(pkt) == 0)) {
    const int addr = GET_ADDR(pkt);
    const int len = GET_LEN(pkt);
    if (addr == 0x35) {  // P, and the gas pedal is not touched
      hyundai_park_heard(&hyundai_hold_parked, (len == 32) && ((GET_BYTE(pkt, 24) & 7U) == 0U) && (GET_BYTE(pkt, 5) == 0U) &&
                         (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt)), now);
    } else if (addr == 0xA0) {
      bool standing = (len == 24) && (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
      for (int i = 8; i < 16; i += 2) {
        standing = standing && ((GET_BYTES(pkt, i, 2) & 0x3FFFU) == 0U);
      }
      hyundai_park_heard(&hyundai_hold_standing, standing, now);
    } else {
      // not one of ours
    }
  }
}

static bool hyundai_hold_going_on(uint32_t now) {
  return hyundai_hold_sent && (get_ts_elapsed(now, hyundai_hold_sent_at) < HYUNDAI_PARK_GAP_US);
}

static bool hyundai_hold_ready(uint32_t now) {
  const bool lateral = hyundai_park_lateral && (get_ts_elapsed(now, hyundai_park_lateral_at) < HYUNDAI_PARK_LATERAL_US);
  return hyundai_park_enabled && !relay_malfunction && !controls_allowed && !lateral && !hyundai_park_hands && !hyundai_park_gripped &&
         !hyundai_park_going_on(now) &&
         hyundai_park_fresh(&hyundai_hold_parked, now, HYUNDAI_PARK_FRESH_US) && hyundai_park_fresh(&hyundai_hold_standing, now, HYUNDAI_PARK_FRESH_US) &&
         hyundai_park_fresh(&hyundai_park_wheel, now, HYUNDAI_PARK_FRESH_US) && hyundai_park_fresh(&hyundai_park_torque, now, HYUNDAI_PARK_FRESH_US) &&
         hyundai_park_fresh(&hyundai_park_closed, now, HYUNDAI_PARK_DOORS_US);
}

static bool hyundai_hold_wanted(const CANPacket_t *pkt) {
  return (GET_ADDR(pkt) == 0x16A) && (GET_LEN(pkt) == 32) && (GET_BYTE(pkt, 15) != 0U);
}

static bool hyundai_hold_tx(const CANPacket_t *pkt, uint32_t now) {
  const uint8_t state = GET_BYTE(pkt, 15);
  hyundai_hold_wish = false;
  bool ok = (GET_BUS(pkt) == 0) && ((state == HYUNDAI_HOLD_ASK) || (state == HYUNDAI_HOLD_ACTIVE)) &&
            (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
  for (int i = 2; i < 32; i++) {
    ok = ok && ((i == 15) || (GET_BYTE(pkt, i) == 0U));
  }
  ok = ok && hyundai_hold_ready(now);
  if (ok) {
    hyundai_hold_wish_state = state;
    hyundai_hold_wish_at = now;
    hyundai_hold_wish = true;
  }
  return ok;
}

// The parking ECU is in standby and asks for nothing itself
static bool hyundai_hold_stock_idle(const CANPacket_t *stock) {
  bool idle = GET_BYTES(stock, 0, 2) == hyundai_common_canfd_compute_checksum(stock);
  if (GET_ADDR(stock) == 0x165) {
    idle = idle && (GET_LEN(stock) == 24) && ((GET_BYTE(stock, 11) & HYUNDAI_PARK_STATE_MASK) == HYUNDAI_PARK_STANDBY);
  } else {
    idle = idle && (GET_LEN(stock) == 32) && ((GET_BYTE(stock, 15) & 7U) == HYUNDAI_HOLD_STANDBY) && (GET_BYTE(stock, 16) == 0U) &&
           ((GET_BYTE(stock, 18) & 7U) == 0U) && (GET_BYTE(stock, 19) == 0U) && ((GET_BYTE(stock, 20) & 0x0FU) == 0U) && (GET_BYTE(stock, 21) == 0U);
  }
  return idle;
}

// Behind a stock 0x165 or 0x16A. True: send `out` now
static bool hyundai_hold_release(const CANPacket_t *stock, CANPacket_t *out, uint32_t now) {
  const bool going_on = hyundai_hold_going_on(now);
  const bool may = going_on ? (get_ts_elapsed(now, hyundai_hold_since) < HYUNDAI_HOLD_LONGEST_US) :
                   ((hyundai_hold_wish_state == HYUNDAI_HOLD_ASK) &&
                    (!hyundai_hold_used || (get_ts_elapsed(now, hyundai_hold_sent_at) >= HYUNDAI_HOLD_PAUSE_US)));
  const bool send = hyundai_hold_wish && (get_ts_elapsed(now, hyundai_hold_wish_at) < HYUNDAI_PARK_HOLD_US) && may &&
                    hyundai_hold_stock_idle(stock) && hyundai_hold_ready(now);
  if (send) {
    const bool steering = GET_ADDR(stock) == 0x165;
    const int len = steering ? 24 : 32;
    *out = (CANPacket_t){0};
    out->fd = 1U;
    out->addr = GET_ADDR(stock);
    out->data_len_code = stock->data_len_code;
    for (int i = 2; i < len; i++) {
      out->data[i] = GET_BYTE(stock, i);
    }
    out->data[2] = (uint8_t)(GET_BYTE(stock, 2) + 1U);  // the receiver takes ours as the next frame
    if (steering) {
      out->data[11] = (uint8_t)((GET_BYTE(stock, 11) & (uint8_t)~HYUNDAI_PARK_STATE_MASK) | (uint8_t)(hyundai_hold_wish_state << 2U));
      out->data[12] = (uint8_t)((uint32_t)hyundai_park_angle & 0xFFU);
      out->data[13] = (uint8_t)(((uint32_t)hyundai_park_angle >> 8U) & 0xFFU);
    } else {
      // Gear, speed and pedal are zero in the stock frame, or there is nothing to send. See hyundai_hold_stock_idle
      out->data[15] = (uint8_t)((GET_BYTE(stock, 15) & (uint8_t)~7U) | hyundai_hold_wish_state);
      if (hyundai_hold_wish_state == HYUNDAI_HOLD_ACTIVE) {
        out->data[18] = (uint8_t)(GET_BYTE(stock, 18) | HYUNDAI_HOLD_STILL);
      }
    }
    const uint32_t crc = hyundai_common_canfd_compute_checksum(out);
    out->data[0] = (uint8_t)(crc & 0xFFU);
    out->data[1] = (uint8_t)((crc >> 8U) & 0xFFU);
    if (!going_on) {
      hyundai_hold_since = now;
    }
    hyundai_hold_sent_at = now;
    hyundai_hold_sent = true;
    hyundai_hold_used = true;
  } else {
    hyundai_hold_wish = false;  // the host has to ask for it again
    hyundai_hold_sent = false;  // and from the beginning, after the pause
  }
  return send;
}
