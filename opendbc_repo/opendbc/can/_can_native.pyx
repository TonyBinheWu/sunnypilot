# cython: language_level=3
# distutils: language=c++
"""CAN integer loops. Keep Python arbitrary-width integers and rounding semantics."""
import math
from libc.stdint cimport uint8_t, uint16_t, uint32_t, uint64_t, int64_t
from libcpp.vector cimport vector
from opendbc.car.carlog import carlog
from opendbc.can.dbc import SignalType

cdef object raw_value(object dat, object sig):
  cdef int i, bits, lsb, msb, size
  cdef int sig_lsb = sig.lsb, sig_msb = sig.msb
  cdef bint little = sig.is_little_endian
  cdef object ret, d
  ret = 0
  i = sig_msb // 8
  bits = sig.size
  while 0 <= i < len(dat) and bits > 0:
    lsb = sig_lsb if (sig_lsb // 8) == i else i * 8
    msb = sig_msb if (sig_msb // 8) == i else (i + 1) * 8 - 1
    size = msb - lsb + 1
    d = (dat[i] >> (lsb - (i * 8))) & (((<object>1) << size) - 1)
    ret |= d << (bits - size)
    bits -= size
    i = i - 1 if little else i + 1
  return ret


def raw_values(dat, signals):
  cdef object sig, value
  cdef list result = []
  for sig in signals:
    value = raw_value(dat, sig)
    if sig.is_signed:
      value -= ((value >> (sig.size - 1)) & 1) * (1 << sig.size)
    result.append(value)
  return result


cpdef set_value(bytearray msg, object sig, object ival):
  cdef int i, bits, shift, size, mask, lsb = sig.lsb
  cdef bint little = sig.is_little_endian
  i = lsb // 8
  bits = sig.size
  if sig.size < 64:
    ival &= (1 << sig.size) - 1
  while 0 <= i < len(msg) and bits > 0:
    shift = lsb % 8 if (lsb // 8) == i else 0
    size = min(bits, 8 - shift)
    mask = (((<object>1) << size) - 1) << shift
    msg[i] &= ~mask
    msg[i] |= (ival & (((<object>1) << size) - 1)) << shift
    bits -= size
    ival >>= size
    i = i + 1 if little else i - 1


def pack(dbc, dict counters, address, dict values, rx_counter=None):
  msg = dbc.addr_to_msg.get(address)
  if msg is None:
    carlog.error(f"msg not found for {address=}")
    return bytearray()
  dat = bytearray(msg.size)
  counter_set = False
  for name, value in values.items():
    sig = msg.sigs.get(name)
    if sig is None:
      carlog.error(f"unknown signal {name=} in {msg.name}")
      continue
    ival = int(math.floor((value - sig.offset) / sig.factor + 0.5))
    if ival < 0:
      ival = (1 << sig.size) + ival
    set_value(dat, sig, ival)
    if sig.type == SignalType.COUNTER or sig.name == "COUNTER":
      counters[address] = int(value)
      counter_set = True
  sig_counter = next((s for s in msg.sigs.values() if s.type == SignalType.COUNTER or s.name == "COUNTER"), None)
  if sig_counter and not counter_set:
    if address not in counters:
      counters[address] = 0 if rx_counter is None else (int(rx_counter) + 1) % (1 << sig_counter.size)
    set_value(dat, sig_counter, counters[address])
    counters[address] = (counters[address] + 1) % (1 << sig_counter.size)
  sig_checksum = next((s for s in msg.sigs.values() if s.type > SignalType.COUNTER), None)
  if sig_checksum and sig_checksum.calc_checksum:
    checksum = sig_checksum.calc_checksum(address, sig_checksum, dat)
    set_value(dat, sig_checksum, checksum)
  return dat


# *** receiving ***
# One MessageDecoder per message keeps the layout of its signals in C. The results are the ones of MessageState.parse and
# CANParser.update in parser.py, which stay as the reference and for a device without this module.

cdef uint16_t CRC16[256]

cdef void _crc_init() noexcept nogil:
  cdef int i, b
  cdef uint32_t crc
  for i in range(256):
    crc = <uint32_t>i << 8
    for b in range(8):
      crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
    CRC16[i] = <uint16_t>(crc & 0xFFFF)

_crc_init()


cdef uint16_t _hkg(uint32_t address, const uint8_t *d, Py_ssize_t n) noexcept nogil:
  cdef Py_ssize_t i
  cdef uint16_t crc = 0
  for i in range(2, n):
    crc = <uint16_t>(crc << 8) ^ CRC16[(crc >> 8) ^ d[i]]
  crc = <uint16_t>(crc << 8) ^ CRC16[(crc >> 8) ^ (address & 0xFF)]
  crc = <uint16_t>(crc << 8) ^ CRC16[(crc >> 8) ^ ((address >> 8) & 0xFF)]
  if n == 8:
    crc ^= 0x5F29
  elif n == 16:
    crc ^= 0x041D
  elif n == 24:
    crc ^= 0x819D
  elif n == 32:
    crc ^= 0x9F5B
  return crc


def hkg_can_fd_checksum(address, sig, d):
  cdef const uint8_t[::1] view = d
  return _hkg(address, &view[0] if view.shape[0] else NULL, view.shape[0])


cdef struct SignalLayout:
  int msb, lsb, size, kind   # kind: 1 counter, 2 checksum in C, 3 checksum of the brand's Python function
  bint little, is_signed
  double factor, offset


cdef uint64_t _raw(const uint8_t *d, Py_ssize_t n, const SignalLayout *s) noexcept nogil:
  cdef uint64_t ret = 0
  cdef int i = s.msb // 8, bits = s.size, lsb, msb, size
  while 0 <= i < n and bits > 0:
    lsb = s.lsb if s.lsb // 8 == i else i * 8
    msb = s.msb if s.msb // 8 == i else (i + 1) * 8 - 1
    size = msb - lsb + 1
    ret |= <uint64_t>((d[i] >> (lsb - i * 8)) & ((1 << size) - 1)) << (bits - size)
    bits -= size
    i = i - 1 if s.little else i + 1
  return ret


cdef class MessageDecoder:
  cdef vector[SignalLayout] layout
  cdef list signals, names
  cdef uint32_t address
  cdef public bint usable

  def __init__(self, address, signals):
    cdef SignalLayout s
    self.address, self.signals, self.names = address, list(signals), [sig.name for sig in signals]
    self.usable = all(0 < sig.size <= 64 and type(sig.factor) is float and type(sig.offset) is float for sig in signals)
    if not self.usable:
      return
    for sig in signals:
      s.msb, s.lsb, s.size, s.little, s.is_signed = sig.msb, sig.lsb, sig.size, sig.is_little_endian, sig.is_signed
      s.factor, s.offset = sig.factor, sig.offset
      s.kind = 1 if sig.type == 1 else 0
      if sig.calc_checksum is not None:
        s.kind = 2 if sig.type == 9 and not s.is_signed else 3
      self.layout.push_back(s)

  cdef bint decode(self, object state, object nanos, bytes dat, dict vl, object vl_all, dict ts) except *:
    cdef const uint8_t *d = dat
    cdef Py_ssize_t n = len(dat), i, count = <Py_ssize_t>self.layout.size()
    cdef const SignalLayout *s
    cdef uint64_t raw
    cdef int64_t number
    cdef bint checksum_failed = False, counter_failed = False, check_sum = not state.ignore_checksum, check_count = not state.ignore_counter
    cdef double values[256]
    cdef list vals, all_vals
    cdef object tmp, expected, value
    if count > 256:
      raise OverflowError(count)
    if state.first_seen_nanos == 0:
      state.first_seen_nanos = nanos
    for i in range(count):
      s = &self.layout[i]
      raw = _raw(d, n, s)
      if s.is_signed:
        number = <int64_t>(raw << (64 - s.size)) >> (64 - s.size)
        values[i] = <double>number * s.factor + s.offset
      else:
        values[i] = <double>raw * s.factor + s.offset
      if s.kind == 0:
        continue
      if s.kind != 1 and check_sum:
        tmp = number if s.is_signed else raw
        expected = _hkg(self.address, d, n) if s.kind == 2 else (<object>self.signals[i]).calc_checksum(self.address, self.signals[i], bytearray(dat))
        if tmp != expected:
          checksum_failed = True
          state.rate_limited_log(nanos, f"checksum failed: received {hex(tmp)}, calculated {hex(expected)}")
      if s.kind == 1 and check_count:
        number = number if s.is_signed else <int64_t>raw
        if s.size < 32 and state.counter_fail == 0 and ((<int64_t>state.counter + 1) & ((<int64_t>1 << s.size) - 1)) == number:
          state.counter = number  # the usual case of MessageState.update_counter
        elif not state.update_counter(number if s.is_signed else raw, s.size):
          counter_failed = True
    if checksum_failed or counter_failed:
      return False
    vals = state.vals
    if not vals:
      state.vals = vals = [0.0] * count
      state.all_vals = [[] for _ in range(count)]
    all_vals = state.all_vals
    for i in range(count):
      value = values[i]
      vals[i] = value
      (<list>all_vals[i]).append(value)
      name = self.names[i]
      vl[name] = value
      vl_all[name] = all_vals[i]
      ts[name] = nanos
    if state.frequency < 1e-5:
      state.received(nanos)
    else:
      state.timestamps.append(nanos)  # all that MessageState.received does once the frequency is known
    return True


def update(parser, strings):
  """CANParser.update"""
  cdef set updated = set(), seen = parser.seen_addresses
  cdef dict states = parser.message_states, decoders = parser.decoders, dats = parser.dat, vl_all = parser.vl_all, ts = parser.ts_nanos
  cdef object vl = parser.vl  # VLDict
  cdef list lists = parser._updated_lists
  cdef object bus = parser.bus, address, dat, src, state
  cdef bint ready = parser.controls_ready, empty
  cdef MessageDecoder decoder
  cdef bytes payload
  cdef object values
  for values in lists:
    (<list>values).clear()
  lists.clear()
  for entry in strings:
    t = entry[0]
    empty = True
    for address, dat, src in entry[1]:
      if src != bus:
        continue
      if ready:
        seen.add(address)
      empty = False
      state = states.get(address)
      if state is None or len(dat) > 64:
        continue
      decoder = decoders.get(address)
      if decoder is None:
        decoder = decoders[address] = MessageDecoder(address, state.signals)
      payload = bytes(dat)
      if decoder.usable:
        if not decoder.decode(state, t, payload, vl[address], vl_all[address], ts[address]):
          continue
      elif state.parse(t, dat):
        parser.store(address, state)
      else:
        continue
      if address not in updated:
        lists.extend(state.all_vals)
        updated.add(address)
      dats[address] = payload
    if not empty:
      parser.last_nonempty_nanos = t
    parser._last_update_nanos = t
  return updated
