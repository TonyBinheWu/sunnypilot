"""One negotiated output slot per worker. The next request releases the previous response."""
import mmap
import os
import re
import struct

import numpy as np

VERSION = 'c4-output-v1'
CAPACITY = 256 * 1024
HEADER = struct.Struct('<Q')
DTYPES = ('<f2', '<f4', '<f8', '|b1', '<i4', '<i8', '|u1')


def describe(result):
  """Unsupported output families keep their original IPC path. No dtype conversion."""
  if type(result) is not dict or not 1 <= len(result) <= 64:
    return None
  spec, size = [], 64
  for name, value in result.items():
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,63}', name):
      return None
    if type(value) is np.ndarray:
      kind = 'array'
    elif isinstance(value, np.generic):
      kind = 'scalar'
    elif type(value) in (bool, float):
      kind, value = 'python', np.asarray(value)
    else:
      return None
    if value.dtype.str not in DTYPES or value.ndim > 6 or not value.size:
      return None
    size += (value.nbytes + 7) & ~7
    if size > CAPACITY:
      return None
    spec.append((name, value.dtype.str, value.shape, kind))
  return tuple(spec)


class OutputSlot:
  def __init__(self, fd, spec, *, writer):
    if type(spec) is not tuple or not 1 <= len(spec) <= 64 or os.fstat(fd).st_size != CAPACITY:
      raise ValueError('Invalid eGPU output layout')
    offset = 64
    names = set()
    layout = []
    for name, dtype, shape, kind in spec:
      if (type(name) is not str or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,63}', name) or name in names or
          dtype not in DTYPES or type(shape) is not tuple or len(shape) > 6 or kind not in ('scalar', 'array', 'python') or
          (kind != 'array' and shape) or (kind == 'python' and dtype not in ('|b1', '<f8'))):
        raise ValueError('Invalid eGPU output field')
      size = np.dtype(dtype).itemsize
      for dim in shape:
        if type(dim) is not int or not 0 < dim <= CAPACITY:
          raise ValueError('Invalid eGPU output dimensions')
        size *= dim
      layout.append((name, dtype, shape, kind, offset))
      names.add(name)
      offset += (size+7) & ~7
      if offset > CAPACITY:
        raise ValueError('Oversized eGPU output')
    self.memory = mmap.mmap(fd, CAPACITY, access=mmap.ACCESS_WRITE if writer else mmap.ACCESS_READ)
    self.fields = [(name, np.ndarray(shape, dtype, buffer=self.memory, offset=pos), kind) for name, dtype, shape, kind, pos in layout]
    self.sequence = 0

  def send(self, result):
    if type(result) is not dict or len(result) != len(self.fields):
      raise ValueError('eGPU output count changed')
    self.sequence += 1
    HEADER.pack_into(self.memory, 0, 2*self.sequence-1)
    for name, view, kind in self.fields:
      value = result[name]
      if kind == 'python':
        if type(value) is not (bool if view.dtype.kind == 'b' else float):
          raise ValueError('eGPU scalar changed')
      elif ((kind == 'array' and type(value) is not np.ndarray) or (kind == 'scalar' and not isinstance(value, np.generic))
            or value.shape != view.shape or value.dtype != view.dtype):
        raise ValueError('eGPU output layout changed')
      view[...] = value
    HEADER.pack_into(self.memory, 0, 2*self.sequence)
    return self.sequence

  def receive(self, seq):
    if type(seq) is not int or seq != self.sequence+1 or HEADER.unpack_from(self.memory)[0] != 2*seq:
      raise RuntimeError('Unexpected eGPU output sequence')
    # The parser and downstream consumers may outlive this request and the worker.
    values = {name: view.copy() if kind == 'array' else view[()] if kind == 'scalar' else view.item()
              for name, view, kind in self.fields}
    if HEADER.unpack_from(self.memory)[0] != 2*seq:
      raise RuntimeError('Incomplete eGPU output')
    self.sequence = seq
    return values

  def close(self):
    self.fields.clear()
    self.memory.close()
