#pragma once

// The steering wheel by the parking ECU's own message 0x165, after andy741217's panda-KSDV1 (bfebe6fd). For parking only: the driver does the
// pedals and the gear, this turns the wheel. Off unless the car was started with HyundaiSafetyFlags.CANFD_PARK_STEER, which only an EV6 gets.
//
// The steering takes an angle after state 3 (standby), 4 for about 60 ms, then 5 with the angle. Ours goes out right behind each stock frame and is
// that frame with the state and the angle changed, so nothing else of the parking ECU can be commanded. Seen by andy741217 on a 2022 EV6: the
// wheel follows in D, in P the steering lets go after 0.24 s.
//
// Everything below is checked here with what the Panda itself hears, whatever the host asks for.
#define HYUNDAI_PARK_STATE_MASK 0x1CU
#define HYUNDAI_PARK_STANDBY 0x0CU
#define HYUNDAI_PARK_ASK 0x10U
#define HYUNDAI_PARK_STEER 0x14U
#define HYUNDAI_PARK_MAX_ANGLE 4300      // 0.1 deg
#define HYUNDAI_PARK_MAX_STEP 30         // 0.1 deg in 20 ms: 150 deg/s. The car's own parking has up to 400
#define HYUNDAI_PARK_MAX_OFF 400         // 0.1 deg from where the wheel is
#define HYUNDAI_PARK_MAX_START 20        // 0.1 deg, when it asks
#define HYUNDAI_PARK_MAX_SPEED 160U      // 1/32 km/h of the fastest wheel: 5 km/h
#define HYUNDAI_PARK_GRIP 600            // of the driver's torque: at once
#define HYUNDAI_PARK_HANDS 350           // and this for a while. The car's own parking is above it for 0.3 s at most
#define HYUNDAI_PARK_HANDS_US 400000U
#define HYUNDAI_PARK_HOLD_US 50000U      // an older wish is dropped. It may stand in for one late frame of the host
#define HYUNDAI_PARK_GAP_US 70000U       // without a frame of ours for longer it has to ask again
#define HYUNDAI_PARK_FRESH_US 100000U
#define HYUNDAI_PARK_DOORS_US 600000U    // that message comes 5 times a second
#define HYUNDAI_PARK_LATERAL_US 200000U  // since openpilot last steered in its own way
#define HYUNDAI_PARK_LONGEST_US 120000000U

typedef struct {
  uint32_t ts;
  bool good;  // seen, intact, and the value allows it
} HyundaiParkInput;

static bool hyundai_park_enabled;
static HyundaiParkInput hyundai_park_wheel, hyundai_park_slow, hyundai_park_gear, hyundai_park_closed, hyundai_park_torque;
static int hyundai_park_angle;              // of the wheel, 0.1 deg to the left
static bool hyundai_park_hands, hyundai_park_gripped;
static uint32_t hyundai_park_hands_since;
static bool hyundai_park_lateral;
static uint32_t hyundai_park_lateral_at;
static volatile bool hyundai_park_wish;
static uint8_t hyundai_park_wish_state;
static int hyundai_park_wish_angle;
static uint32_t hyundai_park_wish_at;
static bool hyundai_park_sent;
static int hyundai_park_last;               // that we sent
static uint32_t hyundai_park_sent_at, hyundai_park_since;

static void hyundai_park_init(bool enabled) {
  const HyundaiParkInput unknown = {0U, false};
  hyundai_park_enabled = enabled;
  hyundai_park_wheel = unknown;
  hyundai_park_slow = unknown;
  hyundai_park_gear = unknown;
  hyundai_park_closed = unknown;
  hyundai_park_torque = unknown;
  hyundai_park_angle = 0;
  hyundai_park_hands = hyundai_park_gripped = false;
  hyundai_park_hands_since = 0U;
  hyundai_park_lateral = false;
  hyundai_park_lateral_at = 0U;
  hyundai_park_wish = false;
  hyundai_park_wish_state = 0U;
  hyundai_park_wish_angle = 0;
  hyundai_park_wish_at = 0U;
  hyundai_park_sent = false;
  hyundai_park_last = 0;
  hyundai_park_sent_at = hyundai_park_since = 0U;
}

static int hyundai_park_signed(uint8_t low, uint8_t high) {
  const int value = ((int)high << 8) | (int)low;
  return (value > 32767) ? (value - 65536) : value;
}

static void hyundai_park_heard(HyundaiParkInput *input, bool good, uint32_t now) {
  input->ts = now;
  input->good = good;
}

static void hyundai_park_rx(const CANPacket_t *pkt, uint32_t now) {
  if (hyundai_park_enabled && (GET_BUS(pkt) == 0)) {
    const int addr = GET_ADDR(pkt);
    const int len = GET_LEN(pkt);
    if (addr == 0x125) {
      const bool intact = (len == 16) && (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
      if (intact) {
        hyundai_park_angle = hyundai_park_signed(GET_BYTE(pkt, 3), GET_BYTE(pkt, 4));
      }
      hyundai_park_heard(&hyundai_park_wheel, intact, now);
    } else if (addr == 0xA0) {
      bool slow = (len == 24) && (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
      for (int i = 8; i < 16; i += 2) {
        slow = slow && ((GET_BYTES(pkt, i, 2) & 0x3FFFU) <= HYUNDAI_PARK_MAX_SPEED);
      }
      hyundai_park_heard(&hyundai_park_slow, slow, now);
    } else if (addr == 0x35) {
      const uint8_t gear = (len == 32) ? (GET_BYTE(pkt, 24) & 7U) : 0U;  // 5 is D, 7 is R
      hyundai_park_heard(&hyundai_park_gear, ((gear == 5U) || (gear == 7U)) &&
                         (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt)), now);
    } else if (addr == 0x411) {
      // The driver's belt is on and all four doors are closed
      const bool closed = (len == 8) && ((GET_BYTE(pkt, 5) & 0x04U) != 0U) && ((GET_BYTE(pkt, 3) & 0x01U) == 0U) &&
                          ((GET_BYTE(pkt, 4) & 0x04U) == 0U) && ((GET_BYTE(pkt, 6) & 0x10U) == 0U) && ((GET_BYTE(pkt, 7) & 0x01U) == 0U);
      hyundai_park_heard(&hyundai_park_closed, closed, now);
    } else if (addr == 0xEA) {
      const bool intact = (len == 24) && (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
      if (intact) {
        const int torque = (int)(((GET_BYTE(pkt, 11) & 0x1FU) << 8U) | GET_BYTE(pkt, 10)) - 4095;
        const bool hands = ABS(torque) >= HYUNDAI_PARK_HANDS;
        if (hands && !hyundai_park_hands) {
          hyundai_park_hands_since = now;
        }
        hyundai_park_hands = hands;
        hyundai_park_gripped = ABS(torque) >= HYUNDAI_PARK_GRIP;
      }
      hyundai_park_heard(&hyundai_park_torque, intact, now);
    } else {
      // not one of ours
    }
  }
}

static void hyundai_park_openpilot_steers(bool active, uint32_t now) {
  if (active) {
    hyundai_park_lateral = true;
    hyundai_park_lateral_at = now;
  }
}

static bool hyundai_park_fresh(const HyundaiParkInput *input, uint32_t now, uint32_t age) {
  return input->good && (get_ts_elapsed(now, input->ts) < age);
}

static bool hyundai_park_going_on(uint32_t now) {
  return hyundai_park_sent && (get_ts_elapsed(now, hyundai_park_sent_at) < HYUNDAI_PARK_GAP_US);
}

static bool hyundai_park_ready(uint32_t now) {
  const bool driver = hyundai_park_gripped || (hyundai_park_hands && (get_ts_elapsed(now, hyundai_park_hands_since) >= HYUNDAI_PARK_HANDS_US));
  const bool lateral = hyundai_park_lateral && (get_ts_elapsed(now, hyundai_park_lateral_at) < HYUNDAI_PARK_LATERAL_US);
  return hyundai_park_enabled && !relay_malfunction && !controls_allowed && !lateral && !driver &&
         hyundai_park_fresh(&hyundai_park_wheel, now, HYUNDAI_PARK_FRESH_US) && hyundai_park_fresh(&hyundai_park_slow, now, HYUNDAI_PARK_FRESH_US) &&
         hyundai_park_fresh(&hyundai_park_gear, now, HYUNDAI_PARK_FRESH_US) && hyundai_park_fresh(&hyundai_park_torque, now, HYUNDAI_PARK_FRESH_US) &&
         hyundai_park_fresh(&hyundai_park_closed, now, HYUNDAI_PARK_DOORS_US);
}

static bool hyundai_park_wanted(const CANPacket_t *pkt) {
  return (GET_ADDR(pkt) == 0x165) && (GET_LEN(pkt) == 24) && (GET_BYTE(pkt, 11) != 0U);
}

// The host names a state and an angle, every other byte has to be zero
static bool hyundai_park_tx(const CANPacket_t *pkt, uint32_t now) {
  const uint8_t state = GET_BYTE(pkt, 11);
  hyundai_park_wish = false;
  bool ok = (GET_BUS(pkt) == 0) && ((state == HYUNDAI_PARK_ASK) || (state == HYUNDAI_PARK_STEER)) &&
            (GET_BYTES(pkt, 0, 2) == hyundai_common_canfd_compute_checksum(pkt));
  for (int i = 2; i < 24; i++) {
    ok = ok && ((i == 11) || (i == 12) || (i == 13) || (GET_BYTE(pkt, i) == 0U));
  }
  const int angle = hyundai_park_signed(GET_BYTE(pkt, 12), GET_BYTE(pkt, 13));
  ok = ok && (ABS(angle) <= HYUNDAI_PARK_MAX_ANGLE) && hyundai_park_ready(now);
  if (ok) {
    hyundai_park_wish_state = state;
    hyundai_park_wish_angle = angle;
    hyundai_park_wish_at = now;
    hyundai_park_wish = true;
  }
  return ok;
}

// Behind a stock 0x165. True: send `out` now
static bool hyundai_park_release(const CANPacket_t *stock, CANPacket_t *out, uint32_t now) {
  const bool going_on = hyundai_park_going_on(now);
  int angle = hyundai_park_wish_angle;
  if (going_on) {
    // A longer step of a late host is cut, not refused: the steering lets go without our frames
    angle = CLAMP(angle, hyundai_park_last - HYUNDAI_PARK_MAX_STEP, hyundai_park_last + HYUNDAI_PARK_MAX_STEP);
  }
  const int off = ABS(angle - hyundai_park_angle);
  const bool start = (hyundai_park_wish_state == HYUNDAI_PARK_ASK) && (off <= HYUNDAI_PARK_MAX_START);
  const bool stock_ok = (GET_LEN(stock) == 24) && (GET_BYTES(stock, 0, 2) == hyundai_common_canfd_compute_checksum(stock)) &&
                        ((GET_BYTE(stock, 11) & HYUNDAI_PARK_STATE_MASK) == HYUNDAI_PARK_STANDBY);  // the car does not park by itself
  const bool in_time = (get_ts_elapsed(now, hyundai_park_wish_at) < HYUNDAI_PARK_HOLD_US) &&
                       (!going_on || (get_ts_elapsed(now, hyundai_park_since) < HYUNDAI_PARK_LONGEST_US));
  const bool send = stock_ok && in_time && hyundai_park_ready(now) && (off <= HYUNDAI_PARK_MAX_OFF) && (going_on || start);
  if (send) {
    *out = (CANPacket_t){0};
    out->fd = 1U;
    out->addr = 0x165U;
    out->data_len_code = stock->data_len_code;
    for (int i = 2; i < 24; i++) {
      out->data[i] = GET_BYTE(stock, i);
    }
    out->data[2] = (uint8_t)(GET_BYTE(stock, 2) + 1U);  // the receiver takes ours as the next frame
    out->data[11] = (uint8_t)((GET_BYTE(stock, 11) & (uint8_t)~HYUNDAI_PARK_STATE_MASK) | hyundai_park_wish_state);
    out->data[12] = (uint8_t)((uint32_t)angle & 0xFFU);
    out->data[13] = (uint8_t)(((uint32_t)angle >> 8U) & 0xFFU);
    const uint32_t crc = hyundai_common_canfd_compute_checksum(out);
    out->data[0] = (uint8_t)(crc & 0xFFU);
    out->data[1] = (uint8_t)((crc >> 8U) & 0xFFU);
    if (!going_on) {
      hyundai_park_since = now;
    }
    hyundai_park_last = angle;
    hyundai_park_sent_at = now;
  } else {
    hyundai_park_wish = false;  // the host has to ask for it again
  }
  hyundai_park_sent = send;
  return send;
}
