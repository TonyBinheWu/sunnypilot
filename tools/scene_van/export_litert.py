"""Export the released four-way MobileNetV4 QDQ weights to an integer NHWC LiteRT graph.

The input digest identifies the exact topology, normalization, and classifier handled here.
The conversion is offline. Only constants already present in the ONNX model are used.
"""

import argparse
import collections
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import flatbuffers
import numpy as np
import onnx
import onnxruntime as ort
from ai_edge_litert import schema_py_generated as t
from onnx import helper, numpy_helper

SOURCE_SHA256 = "413bd15134e6379b32f084783fd8afd37cddbe388f509ad441b4346f2f5b3967"

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("input", type=Path, help="Released four-way QDQ ONNX model")
parser.add_argument("output", type=Path, help="NHWC LiteRT destination")
args = parser.parse_args()
if sha256(args.input.read_bytes()).hexdigest() != SOURCE_SHA256:
  parser.error("Unrecognized MobileNetV4 body model; check the input SHA-256.")

with TemporaryDirectory() as temporary:
  qop_model = Path(temporary) / "integer.onnx"
  options = ort.SessionOptions()
  options.intra_op_num_threads = 1
  options.log_severity_level = 4
  options.optimized_model_filepath = str(qop_model)
  # Portable QLinearConv/Add patterns. NCHWc/CPU-specific graph rewrites
  # would lose the logical shapes required to reproduce PyTorch padding.
  options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
  ort.InferenceSession(str(args.input), options, providers=["CPUExecutionProvider"])
  qgraph = onnx.load(qop_model).graph
original = onnx.shape_inference.infer_shapes(onnx.load(args.input)).graph
shapes = {v.name: [d.dim_value for d in v.type.tensor_type.shape.dim] for v in [*original.input, *original.value_info, *original.output]}


def shape(k):
  s = shapes[k]
  return [s[0], s[2], s[3], s[1]] if len(s) == 4 else s


vals = {i.name: numpy_helper.to_array(i) for i in qgraph.initializer}
B = t.BuiltinOperator
typ = t.TensorType
opts = t.BuiltinOptions
m = t.ModelT()
m.version = 3
m.description = "MobileNetV4 four-way body type, original per-channel INT8 scales"
m.operatorCodes = []
sub = t.SubGraphT()
sub.tensors = []
sub.operators = []
sub.name = "main"
m.subgraphs = [sub]
m.buffers = [t.BufferT()]
names = {}
codes = {}


def tensor(name, sz, tt, data=None, quant=None):
  x = t.TensorT()
  x.name = name
  x.shape = list(sz)
  x.type = tt
  x.hasRank = True
  if data is not None:
    b = t.BufferT()
    b.data = np.ascontiguousarray(data).ravel().view(np.uint8)
    x.buffer = len(m.buffers)
    m.buffers.append(b)
  if quant is not None:
    scale, zp, axis = quant
    x.quantization = t.QuantizationParametersT()
    x.quantization.scale = np.atleast_1d(scale).astype("float32")
    x.quantization.zeroPoint = np.atleast_1d(zp).astype("int64")
    x.quantization.quantizedDimension = axis
  names[name] = len(sub.tensors)
  sub.tensors.append(x)
  return names[name]


def const(name, arr, tt):
  return tensor(name, arr.shape, tt, arr)


def op(kind, args, outs, options=None, version=1):
  key = (kind, version)
  if key not in codes:
    cd = t.OperatorCodeT()
    cd.builtinCode = kind
    cd.deprecatedBuiltinCode = min(127, kind)
    cd.version = version
    codes[key] = len(m.operatorCodes)
    m.operatorCodes.append(cd)
  o = t.OperatorT()
  o.opcodeIndex = codes[key]
  o.inputs = list(args)
  o.outputs = list(outs)
  if options is not None:
    o.builtinOptions = options
    o.builtinOptionsType = getattr(opts, type(options).__name__[:-1])
  sub.operators.append(o)


def actquant(s, z):
  return (vals[s], vals[z].astype("int64") - 128, 0)


def qout(key, q):
  return tensor(key, shape(key), typ.INT8, quant=q)


def fout(key):
  return tensor(key, shape(key), typ.FLOAT32)


def conv(n):
  i = n.input
  key = n.output[0]
  attrs = {a.name: helper.get_attribute_value(a) for a in n.attribute}
  xi = names[i[0]]
  ws = vals[i[3]]
  dep = attrs["group"] > 1
  filt = ws.transpose((1, 2, 3, 0) if dep else (0, 2, 3, 1)).copy()
  wi = tensor(i[3], filt.shape, typ.INT8, filt, (vals[i[4]], vals[i[5]], 3 if dep else 0))
  b = vals[i[8]]
  bi = tensor(i[8], b.shape, typ.INT32, b, (vals[i[1]] * vals[i[4]], np.zeros(b.shape, np.int64), 0))
  p0, p1, p2, p3 = attrs["pads"]
  h, w = shape(i[0])[1:3]
  oh, ow = shape(key)[1:3]
  sy, sx = attrs["strides"]
  ky, kx = attrs["kernel_shape"]
  dy, dx = attrs["dilations"]
  padded_h = max(0, (oh - 1) * sy + 1 + (ky - 1) * dy - h)
  padded_w = max(0, (ow - 1) * sx + 1 + (kx - 1) * dx - w)
  same = (p0, p1, p2, p3) == (padded_h // 2, padded_w // 2, padded_h - padded_h // 2, padded_w - padded_w // 2)
  if any((p0, p1, p2, p3)) and not same:
    axis = np.array([[0, 0], [p0, p2], [p1, p3], [0, 0]], np.int32)
    sz = shape(i[0])
    sz[1] += p0 + p2
    sz[2] += p1 + p3
    padded = tensor(key + "/padded", sz, typ.INT8, quant=actquant(i[1], i[2]))
    op(B.PAD, [xi, const(key + "/pads", axis, typ.INT32)], [padded], t.PadOptionsT(), 2)
    xi = padded
  co = t.DepthwiseConv2DOptionsT() if dep else t.Conv2DOptionsT()
  co.strideW = sx
  co.strideH = sy
  co.dilationWFactor = dx
  co.dilationHFactor = dy
  co.padding = t.Padding.SAME if same else t.Padding.VALID
  if dep:
    co.depthMultiplier = ws.shape[0] // attrs["group"]
  op(B.DEPTHWISE_CONV_2D if dep else B.CONV_2D, [xi, wi, bi], [qout(key, actquant(i[6], i[7]))], co, 3)


sub.inputs = [tensor("rgb", [1, 160, 160, 3], typ.FLOAT32)]
tag = {}
consumer = collections.defaultdict(list)
for n in qgraph.node:
  for inp in n.input:
    consumer[inp].append(n)
for n in qgraph.node:
  i = n.input
  key = n.output[0]
  k = n.op_type
  if k in ("Sub", "Div") and i[1] in vals and vals[i[1]].size == 3:
    v = vals[i[1]].reshape(3)
    op(
      B.SUB if k == "Sub" else B.DIV,
      [names[i[0]], const(i[1], v, typ.FLOAT32)],
      [fout(key)],
      t.SubOptionsT() if k == "Sub" else t.DivOptionsT(),
    )
  elif k == "QuantizeLinear":
    x = tag.get(i[0], names.get(i[0]))
    op(B.QUANTIZE, [x], [qout(key, actquant(i[1], i[2]))], t.QuantizeOptionsT(), 2)
  elif k == "DequantizeLinear":
    if len(consumer[key]) == 1 and consumer[key][0].op_type == "QuantizeLinear":
      tag[key] = names[i[0]]
    else:
      op(B.DEQUANTIZE, [names[i[0]]], [fout(key)], t.DequantizeOptionsT(), 2)
  elif k == "QLinearConv":
    conv(n)
  elif k == "QLinearAdd":
    op(B.ADD, [names[i[0]], names[i[3]]], [qout(key, actquant(i[6], i[7]))], t.AddOptionsT(), 2)
  elif k == "Relu":
    op(B.RELU, [names[i[0]]], [fout(key)])
  elif k == "ReduceMean":
    op(B.MEAN, [names[i[0]], const("spatial_axes", np.array([1, 2], np.int32), typ.INT32)], [fout(key)], t.ReducerOptionsT())
  elif k in ("ReduceL2", "Clip", "Expand"):
    pass
  elif k == "Div":
    op(B.L2_NORMALIZATION, [names[i[0]]], [fout(key)], t.L2NormOptionsT())
  elif k == "Gemm":
    w = vals[i[1]]
    b = vals[i[2]]
    op(B.FULLY_CONNECTED, [names[i[0]], const(i[1], w, typ.FLOAT32), const(i[2], b, typ.FLOAT32)], [fout(key)], t.FullyConnectedOptionsT())
  elif k == "Softmax":
    sm = t.SoftmaxOptionsT()
    sm.beta = 1.0
    op(B.SOFTMAX, [names[i[0]]], [fout(key)], sm)
  else:
    raise RuntimeError(k)
sub.outputs = [names["body_type"]]
fb = flatbuffers.Builder(1 << 20)
cursor = m.Pack(fb)
fb.Finish(cursor, b"TFL3")
dst = args.output
dst.write_bytes(fb.Output())
print(dst, dst.stat().st_size, sha256(dst.read_bytes()).hexdigest())
