#pragma once

#include "safety_hyundai_park_hold.h"

// An EV6 moved at walking pace by its parking ECU's own messages, 0x165 and 0x16A. For moving it by phone, see openpilot/selfdrive/car/park_move.py.
// The numbers are those of the car's own parking, in recordings of one EV6 on 2027-01-01: after the other ECUs agreed it names the gear until that is
// in, then asks for the parking brake to be released for 1.4 s while it builds up, then 'go' with a speed in 0.01 km/h. The car keeps that speed by
// itself. With 'stop' it stands within 0.3 m. At the end it asks for P, and then for the parking brake.
//
// The first try in the car (2027-01-01) did not ask for the parking brake. The car stood in D with it applied, and 0.8 s after the gear was in the
// drive ECU (0xF5) stopped listening: it did not go and not shift to P either. So that one is watched too, and is asked again before the P.
//
// The host names a direction and whether to go, nothing else, and no gear is asked for before it says go. Gear, speed, build-up and the end are made here. It begins in P and ends in P: when the
// host is silent, or something below is not as it has to be, the Panda stops the car and shifts to P by itself, without the host.
#define HYUNDAI_MOVE_SPEED 100U           // 0.01 km/h that the car is asked for, the slowest pace of its own parking but one
#define HYUNDAI_MOVE_TOO_FAST 80U         // 1/32 km/h of the fastest wheel: 2.5 km/h
#define HYUNDAI_MOVE_STANDS 5U            // 1/32 km/h. Byte 21 goes down from there on
#define HYUNDAI_MOVE_BUILT 100U           // byte 21 at most, +2 and -3 with each frame
#define HYUNDAI_MOVE_ASK_US 150000U
#define HYUNDAI_MOVE_AGREE_US 600000U     // until the brake ECU has to agree
#define HYUNDAI_MOVE_WISH_US 100000U
#define HYUNDAI_MOVE_RELEASE_US 1300000U  // the parking brake is asked to release for at least that long
#define HYUNDAI_MOVE_DEAF_US 300000U      // the drive ECU does not listen for that long: ended
#define HYUNDAI_MOVE_AGAIN_US 1500000U    // between two times of asking it again
#define HYUNDAI_MOVE_GO_US 60000000U      // of one go
#define HYUNDAI_MOVE_LONGEST_US 180000000U
#define HYUNDAI_MOVE_GAP_US 200000U       // between two stock frames
#define HYUNDAI_MOVE_MOST_OFF 400         // 0.1 deg of the wheel from where it was at the start
#define HYUNDAI_MOVE_IN_P_US 1000000U     // the end goes on for that long once P is in
#define HYUNDAI_MOVE_NO_EPB_US 4000000U   // in P without the parking brake
#define HYUNDAI_MOVE_GIVE_UP_US 20000000U // P does not go in: then the driver's foot on a pedal ends it
#define HYUNDAI_MOVE_PAUSE_US 3000000U

#define HYUNDAI_MOVE_ASKS_P 1U
#define HYUNDAI_MOVE_ASKS_R 2U
#define HYUNDAI_MOVE_ASKS_N 3U
#define HYUNDAI_MOVE_ASKS_D 4U
#define HYUNDAI_MOVE_EPB_OFF 0x08U        // in the byte of the gear
#define HYUNDAI_MOVE_EPB_ON 0x10U
#define HYUNDAI_MOVE_IN_P 0U              // as 0x35 tells it
#define HYUNDAI_MOVE_IN_D 5U
#define HYUNDAI_MOVE_IN_R 7U

static HyundaiParkInput hyundai_move_shift, hyundai_move_wheels, hyundai_move_agreed, hyundai_move_drive;
static uint8_t hyundai_move_gear;
static uint32_t hyundai_move_fastest;     // of the four wheels, 1/32 km/h
static bool hyundai_move_gas, hyundai_move_brake, hyundai_move_epb;
static bool hyundai_move_releasing, hyundai_move_free;  // the parking brake
static uint32_t hyundai_move_release_since, hyundai_move_heard_at, hyundai_move_again_at, hyundai_move_no_epb_at;
static uint8_t hyundai_move_wish_state, hyundai_move_wish_way;
static bool hyundai_move_wish_go, hyundai_move_wish;
static uint32_t hyundai_move_wish_at;
static bool hyundai_move_active, hyundai_move_ended, hyundai_move_used, hyundai_move_went, hyundai_move_going;
static uint32_t hyundai_move_since, hyundai_move_sent_at, hyundai_move_ended_at, hyundai_move_go_since, hyundai_move_not_p_at;
static uint32_t hyundai_move_built;
static uint8_t hyundai_move_ahead;        // of our counter, see safety_hyundai_park_hold.h
static int hyundai_move_angle;

static void hyundai_move_init(void) {
  const HyundaiParkInput unknown = {0U, false};
  hyundai_move_shift = hyundai_move_wheels = hyundai_move_agreed = hyundai_move_drive = unknown;
  hyundai_move_gear = HYUNDAI_MOVE_IN_P;
  hyundai_move_fastest = 0U;
  hyundai_move_gas = hyundai_move_brake = hyundai_move_epb = false;
  hyundai_move_releasing = hyundai_move_free = false;
  hyundai_move_release_since = hyundai_move_heard_at = hyundai_move_again_at = hyundai_move_no_epb_at = 0U;
  hyundai_move_wish_state = hyundai_move_wish_way = 0U;
  hyundai_move_wish_go = hyundai_move_wish = false;
  hyundai_move_wish_at = 0U;
  hyundai_move_active = hyundai_move_ended = hyundai_move_used = hyundai_move_went = hyundai_move_going = false;
  hyundai_move_since = hyundai_move_sent_at = hyundai_move_ended_at = hyundai_move_go_since = hyundai_move_not_p_at = 0U;
  hyundai_move_built = 0U;
  hyundai_move_ahead = 1U;
  hyundai_move_angle = 0;
}

static void hyundai_move_rx(const CANPacket_t *pkt, uint32_t now) {
  if (hyundai_park_enabled && (GET_BUS(pkt) == 0)) {
    const int addr = GET_ADDR(pkt);
    const int len = GET_LEN(pkt);
    if ((addr == 0x35) || (addr == 0xA0) || (addr == 0x175) || (addr == 0xF5)) {
      const bool intact = (len == (((addr == 0x35) || (addr == 0xF5)) ? 32 : 24)) && (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
      if (addr == 0x35) {
        if (intact) {
          hyundai_move_gear = GET_BYTE(pkt, 24) & 7U;
          hyundai_move_gas = GET_BYTE(pkt, 5) != 0U;
        }
        hyundai_park_heard(&hyundai_move_shift, intact, now);
      } else if (addr == 0xA0) {
        if (intact) {
          uint32_t fastest = 0U;
          for (int i = 8; i < 16; i += 2) {
            const uint32_t wheel = GET_BYTES(pkt, i, 2) & 0x3FFFU;
            fastest = MAX(fastest, wheel);
          }
          hyundai_move_fastest = fastest;
        }
        hyundai_park_heard(&hyundai_move_wheels, intact, now);
      } else if (addr == 0xF5) {
        hyundai_park_heard(&hyundai_move_drive, intact && ((GET_BYTE(pkt, 24) & 6U) == 4U), now);
      } else {
        if (intact) {
          hyundai_move_brake = (GET_BYTE(pkt, 10) & 2U) != 0U;
          hyundai_move_epb = ((GET_BYTE(pkt, 10) >> 6U) & 3U) == 1U;
        }
        hyundai_park_heard(&hyundai_move_agreed, intact && ((GET_BYTE(pkt, 17) & 6U) == 4U), now);
      }
    }
  }
}

// What has to be so all the time. Otherwise it stops
static bool hyundai_move_ready(uint32_t now) {
  const bool driver = hyundai_park_gripped || (hyundai_park_hands && (get_ts_elapsed(now, hyundai_park_hands_since) >= HYUNDAI_PARK_HANDS_US));
  const bool lateral = hyundai_park_lateral && (get_ts_elapsed(now, hyundai_park_lateral_at) < HYUNDAI_PARK_LATERAL_US);
  return hyundai_park_enabled && !relay_malfunction && !controls_allowed && !lateral && !driver && !hyundai_move_gas &&
         (hyundai_move_fastest <= HYUNDAI_MOVE_TOO_FAST) &&
         hyundai_park_fresh(&hyundai_move_shift, now, HYUNDAI_PARK_FRESH_US) && hyundai_park_fresh(&hyundai_move_wheels, now, HYUNDAI_PARK_FRESH_US) &&
         hyundai_park_fresh(&hyundai_park_wheel, now, HYUNDAI_PARK_FRESH_US) && hyundai_park_fresh(&hyundai_park_torque, now, HYUNDAI_PARK_FRESH_US) &&
         hyundai_park_fresh(&hyundai_park_closed, now, HYUNDAI_PARK_DOORS_US);
}

static bool hyundai_move_may_begin(uint32_t now) {
  // In P and standing, as for the test without movement
  return hyundai_move_ready(now) && hyundai_hold_ready(now) && !hyundai_hold_going_on(now) && !hyundai_move_brake &&
         (!hyundai_move_used || (get_ts_elapsed(now, hyundai_move_sent_at) >= HYUNDAI_MOVE_PAUSE_US));
}

static bool hyundai_move_wanted(const CANPacket_t *pkt) {
  return (GET_ADDR(pkt) == 0x16A) && (GET_LEN(pkt) == 32) && (GET_BYTE(pkt, 15) != 0U) && (GET_BYTE(pkt, 16) != 0U);
}

// The host names the state, the direction and whether to go. Every other byte has to be zero
static bool hyundai_move_tx(const CANPacket_t *pkt, uint32_t now) {
  const uint8_t state = GET_BYTE(pkt, 15);
  const uint8_t way = GET_BYTE(pkt, 16);
  const uint8_t go = GET_BYTE(pkt, 19);
  bool ok = (GET_BUS(pkt) == 0) && ((state == HYUNDAI_HOLD_ASK) || (state == HYUNDAI_HOLD_ACTIVE)) &&
            ((way == HYUNDAI_MOVE_ASKS_R) || (way == HYUNDAI_MOVE_ASKS_D)) && (go <= 1U) &&
            hyundai_hold_ahead_ok(GET_BYTE(pkt, 17)) && (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
  for (int i = 2; i < 32; i++) {
    ok = ok && ((i == 15) || (i == 16) || (i == 17) || (i == 19) || (GET_BYTE(pkt, i) == 0U));
  }
  ok = ok && (hyundai_move_active ? !hyundai_move_ended : ((state == HYUNDAI_HOLD_ASK) && hyundai_move_may_begin(now)));
  hyundai_move_wish = false;
  hyundai_hold_wish = false;  // one of them at a time
  if (ok) {
    hyundai_move_wish_state = state;
    hyundai_move_wish_way = way;
    hyundai_move_wish_go = go == 1U;
    if (!hyundai_move_active) {
      hyundai_move_ahead = MAX(GET_BYTE(pkt, 17), 1U);
    }
    hyundai_move_wish_at = now;
    hyundai_move_wish = true;
  }
  return ok;
}

static void hyundai_move_finish(void) {
  hyundai_move_active = hyundai_move_ended = hyundai_move_going = hyundai_move_wish = false;
  hyundai_move_built = 0U;
}

// Once for each stock 0x16A while it is active. What the next frame says: the gear it asks for, 0 for none
static uint8_t hyundai_move_step(uint32_t now) {
  const bool wished = hyundai_move_wish && (get_ts_elapsed(now, hyundai_move_wish_at) < HYUNDAI_MOVE_WISH_US);
  const bool drives = hyundai_park_fresh(&hyundai_move_drive, now, HYUNDAI_PARK_FRESH_US);
  const bool agreed = hyundai_park_fresh(&hyundai_move_agreed, now, HYUNDAI_PARK_FRESH_US) && drives;
  if (agreed) {
    hyundai_move_heard_at = now;
  }
  const bool agree = (get_ts_elapsed(now, hyundai_move_since) < HYUNDAI_MOVE_AGREE_US) || (get_ts_elapsed(now, hyundai_move_heard_at) < HYUNDAI_MOVE_DEAF_US);
  const int off = ABS(hyundai_park_angle - hyundai_move_angle);
  if (!hyundai_move_ended && (!wished || !agree || !hyundai_move_ready(now) || (off > HYUNDAI_MOVE_MOST_OFF) ||
                              (get_ts_elapsed(now, hyundai_move_sent_at) >= HYUNDAI_MOVE_GAP_US) ||
                              (get_ts_elapsed(now, hyundai_move_since) >= HYUNDAI_MOVE_LONGEST_US))) {
    hyundai_move_ended = true;  // until it is in P, whatever the host asks for
    hyundai_move_ended_at = hyundai_move_not_p_at = now;
  }
  const bool standing = hyundai_park_fresh(&hyundai_move_wheels, now, HYUNDAI_PARK_FRESH_US) && (hyundai_move_fastest <= HYUNDAI_MOVE_STANDS);
  const uint8_t in = (hyundai_move_wish_way == HYUNDAI_MOVE_ASKS_R) ? HYUNDAI_MOVE_IN_R : HYUNDAI_MOVE_IN_D;
  const bool may = !hyundai_move_ended && agreed && hyundai_move_wish_go && !hyundai_move_brake && (hyundai_move_gear == in) &&
                   (hyundai_move_wish_state == HYUNDAI_HOLD_ACTIVE);
  if (may && !hyundai_move_free && !hyundai_move_releasing) {
    hyundai_move_releasing = true;
    hyundai_move_release_since = now;
  }
  if (hyundai_move_ended || (hyundai_move_gear == HYUNDAI_MOVE_IN_P)) {
    hyundai_move_releasing = hyundai_move_free = false;
  } else if (!may) {
    hyundai_move_releasing = false;  // let go meanwhile: from the beginning at the next press
  } else if (hyundai_move_releasing && !hyundai_move_epb && (get_ts_elapsed(now, hyundai_move_release_since) >= HYUNDAI_MOVE_RELEASE_US)) {
    hyundai_move_releasing = false;
    hyundai_move_free = true;
  } else {
    // still being released, or nothing to do
  }
  const bool go = may && hyundai_move_free && !hyundai_move_epb;
  if (go && !hyundai_move_going) {
    hyundai_move_go_since = now;
  }
  hyundai_move_going = go;
  if (go && (get_ts_elapsed(now, hyundai_move_go_since) >= HYUNDAI_MOVE_GO_US)) {
    hyundai_move_ended = true;
    hyundai_move_ended_at = hyundai_move_not_p_at = now;
    hyundai_move_going = false;
  }
  uint8_t gear = 0U;
  if (hyundai_move_going || (hyundai_move_releasing && may)) {
    hyundai_move_went = hyundai_move_went || hyundai_move_going;
    hyundai_move_built = MIN(hyundai_move_built + 2U, HYUNDAI_MOVE_BUILT);
  } else if (standing && (hyundai_move_built > 0U)) {
    hyundai_move_built -= MIN(hyundai_move_built, 3U);
  } else if (standing) {
    if (hyundai_move_ended) {
      gear = (hyundai_move_gear != HYUNDAI_MOVE_IN_P) ? HYUNDAI_MOVE_ASKS_P : (hyundai_move_epb ? 0U : (HYUNDAI_MOVE_ASKS_P | HYUNDAI_MOVE_EPB_ON));
      if ((hyundai_move_gear != HYUNDAI_MOVE_IN_P) && !drives && (get_ts_elapsed(now, hyundai_move_again_at) >= HYUNDAI_MOVE_AGAIN_US)) {
        hyundai_move_again_at = now;  // it does not listen: ask it as at the beginning
      }
    } else if (agreed && hyundai_move_wish_go && (hyundai_move_gear != in)) {
      // Between D and R by way of N, as the car's own parking does
      const bool opposite = (hyundai_move_gear == HYUNDAI_MOVE_IN_D) || (hyundai_move_gear == HYUNDAI_MOVE_IN_R);
      gear = opposite ? HYUNDAI_MOVE_ASKS_N : hyundai_move_wish_way;
    } else {
      // the gear is in
    }
  } else {
    // it still rolls
  }
  if (hyundai_move_gear != HYUNDAI_MOVE_IN_P) {
    hyundai_move_not_p_at = now;
  }
  if (!hyundai_move_epb) {
    hyundai_move_no_epb_at = now;
  }
  if (hyundai_move_releasing) {
    gear |= HYUNDAI_MOVE_EPB_OFF;
  }
  return gear;
}

// The parking ECU has not begun something itself. Its lamp bits may change meanwhile, they are passed on
static bool hyundai_move_stock_rests(const CANPacket_t *stock) {
  bool rests;
  if (GET_ADDR(stock) == 0x165) {
    rests = (GET_LEN(stock) == 24) && ((GET_BYTE(stock, 11) & HYUNDAI_PARK_STATE_MASK) == HYUNDAI_PARK_STANDBY);
  } else {
    rests = (GET_LEN(stock) == 32) && ((GET_BYTE(stock, 15) & 7U) == HYUNDAI_HOLD_STANDBY) && ((GET_BYTE(stock, 16) & 7U) == 0U) &&
            (GET_BYTE(stock, 19) == 0U) && ((GET_BYTE(stock, 20) & 0x0FU) == 0U) && (GET_BYTE(stock, 21) == 0U);
  }
  return rests;
}

// Behind a stock 0x165 or 0x16A. True: send `out` now
static bool hyundai_move_release(const CANPacket_t *stock, CANPacket_t *out, uint32_t now) {
  const bool steering = GET_ADDR(stock) == 0x165;
  if (!hyundai_move_active) {
    if (steering && hyundai_hold_stock_idle(stock) && hyundai_move_wish && (hyundai_move_wish_state == HYUNDAI_HOLD_ASK) &&
        (get_ts_elapsed(now, hyundai_move_wish_at) < HYUNDAI_PARK_HOLD_US) && hyundai_move_may_begin(now)) {
      hyundai_move_active = hyundai_move_used = true;
      hyundai_move_ended = hyundai_move_went = hyundai_move_going = false;
      hyundai_move_since = hyundai_move_sent_at = hyundai_move_heard_at = now;
      hyundai_move_releasing = hyundai_move_free = false;
      hyundai_move_again_at = now - HYUNDAI_MOVE_AGAIN_US;
      hyundai_move_built = 0U;
      hyundai_move_angle = hyundai_park_angle;
    } else if (steering || (get_ts_elapsed(now, hyundai_move_wish_at) >= HYUNDAI_PARK_HOLD_US)) {
      hyundai_move_wish = false;
    } else {
      // a wish that came between the two messages waits for the next 0x165
    }
  } else if (GET_BYTES(stock, 0, 2) != hyundai_common_canfd_compute_checksum(stock)) {
    return false;  // a damaged one is left out
  } else if (!hyundai_move_stock_rests(stock)) {
    hyundai_move_finish();  // the car parks by itself now
  } else {
    // goes on
  }
  bool send = hyundai_move_active;
  if (send) {
    const int len = steering ? 24 : 32;
    *out = (CANPacket_t){0};
    out->fd = 1U;
    out->addr = GET_ADDR(stock);
    out->data_len_code = stock->data_len_code;
    for (int i = 2; i < len; i++) {
      out->data[i] = GET_BYTE(stock, i);
    }
    out->data[2] = (uint8_t)(GET_BYTE(stock, 2) + hyundai_move_ahead);
    const bool again = hyundai_move_ended && (hyundai_move_gear != HYUNDAI_MOVE_IN_P) && (get_ts_elapsed(now, hyundai_move_again_at) < HYUNDAI_MOVE_ASK_US);
    const bool asks = again || (get_ts_elapsed(now, hyundai_move_since) < HYUNDAI_MOVE_ASK_US);
    const uint8_t state = asks ? HYUNDAI_HOLD_ASK : HYUNDAI_HOLD_ACTIVE;
    if (steering) {
      // Holds the wheel where it was. At the end the steering is let go first, as the car's own parking does
      send = !hyundai_move_ended && hyundai_move_ready(now);
      out->data[11] = (uint8_t)((GET_BYTE(stock, 11) & (uint8_t)~HYUNDAI_PARK_STATE_MASK) | (uint8_t)(state << 2U));
      out->data[12] = (uint8_t)((uint32_t)hyundai_move_angle & 0xFFU);
      out->data[13] = (uint8_t)(((uint32_t)hyundai_move_angle >> 8U) & 0xFFU);
    } else {
      const uint8_t asked = hyundai_move_step(now);
      const uint8_t gear = again ? 0U : asked;
      const uint32_t speed = hyundai_move_going ? HYUNDAI_MOVE_SPEED : 0U;
      const uint8_t still = hyundai_move_going ? 0U : (hyundai_move_went ? 5U : HYUNDAI_HOLD_STILL);
      out->data[15] = (uint8_t)((GET_BYTE(stock, 15) & (uint8_t)~7U) | state);
      out->data[16] = (uint8_t)(GET_BYTE(stock, 16) | gear);  // the low bits are zero in the stock frame, and so is the speed
      out->data[18] = (uint8_t)((GET_BYTE(stock, 18) & (uint8_t)~7U) | (asks ? 0U : still));
      out->data[19] = (uint8_t)speed;
      out->data[21] = (uint8_t)hyundai_move_built;
      hyundai_move_sent_at = now;
      if (hyundai_move_ended) {
        const uint32_t in_p = get_ts_elapsed(now, hyundai_move_not_p_at);
        const bool parked = (hyundai_move_gear == HYUNDAI_MOVE_IN_P) && (in_p >= HYUNDAI_MOVE_IN_P_US) &&
                            ((get_ts_elapsed(now, hyundai_move_no_epb_at) >= HYUNDAI_MOVE_IN_P_US) || (in_p >= HYUNDAI_MOVE_NO_EPB_US));
        const bool taken = (hyundai_move_gas || hyundai_move_brake) && (get_ts_elapsed(now, hyundai_move_ended_at) >= HYUNDAI_MOVE_GIVE_UP_US);
        if (parked || taken) {
          hyundai_move_finish();
        }
      }
    }
    const uint32_t crc = hyundai_common_canfd_compute_checksum(out);
    out->data[0] = (uint8_t)(crc & 0xFFU);
    out->data[1] = (uint8_t)((crc >> 8U) & 0xFFU);
  }
  return send;
}
