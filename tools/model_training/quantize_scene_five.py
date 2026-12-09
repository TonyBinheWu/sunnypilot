"""Split ONNX post-training quantization: collect calibrated activations on a parked C3X/C4."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


def digest(path):
  return hashlib.sha256(path.read_bytes()).hexdigest()


def augment(model, target):
  import onnx
  from onnxruntime.quantization.calibrate import MinMaxCalibrater

  with TemporaryDirectory() as td:
    src, dst = Path(td) / "source.onnx", Path(td) / "augmented.onnx"
    shutil.copyfile(model, src)
    calibrator = MinMaxCalibrater(src, ["Conv"], augmented_model_path=str(dst))
    calibrator.augment_graph()
    graph = onnx.load(dst)
    source = graph.metadata_props.add()
    source.key, source.value = "carrot_calibration_source_sha256", digest(model)
    onnx.save(graph, target)


def collect(augment_path, raw_folder, model_meta, target, guard):
  import numpy as np
  import onnxruntime as ort

  opts = ort.SessionOptions()
  opts.intra_op_num_threads = 2
  opts.inter_op_num_threads = 1
  for group in ("intra", "inter"):
    opts.add_session_config_entry(f"session.{group}_op.allow_spinning", "0")
  session = ort.InferenceSession(str(augment_path), opts, providers=["CPUExecutionProvider"])
  if session.get_providers() != ["CPUExecutionProvider"]:
    raise RuntimeError("onboard CPU only")
  if session.get_modelmeta().custom_metadata_map.get("carrot_calibration_source_sha256") != model_meta["onnx_sha256"]:
    raise ValueError("augmented graph does not match source model")
  outputs = [x.name for x in session.get_outputs() if x.name != model_meta["output_name"]]
  if not outputs or any(not x.endswith(("_ReduceMin", "_ReduceMax")) for x in outputs):
    raise ValueError("unrecognized calibration graph output")
  calib = raw_folder / "calibration.json"
  samples = json.loads(calib.read_text())["records"]
  if not samples:
    raise ValueError("no calibration inputs")
  ranges = {}
  for sample in samples:
    guard()
    data = (raw_folder / (sample["id"] + ".raw")).read_bytes()
    if hashlib.sha256(data).hexdigest() != sample["raw_sha256"]:
      raise ValueError("bad calibration input hash")
    image = np.ascontiguousarray(np.frombuffer(data, "<f4").reshape(1, 416, 416, 3).transpose(0, 3, 1, 2))
    values = session.run(outputs, {"images": image})
    for key, value in zip(outputs, values, strict=True):
      v = float(np.asarray(value).item())
      if not np.isfinite(v):
        raise ValueError("nonfinite activation")
      name, stat = key.rsplit("_", 1)
      lo, hi = ranges.get(name, [None, None])
      if stat == "ReduceMin":
        lo = v if lo is None else min(lo, v)
      else:
        hi = v if hi is None else max(hi, v)
      ranges[name] = [lo, hi]
  target.write_text(
    json.dumps(
      {
        "model_sha256": model_meta["onnx_sha256"],
        "augmented_sha256": digest(augment_path),
        "calibration_sha256": digest(calib),
        "samples": len(samples),
        "ranges": ranges,
      }
    )
  )


def finish(model, ranges_file, meta, out):
  import numpy as np
  import onnx
  from onnxruntime.quantization.calibrate import CalibrationMethod, TensorsData
  from onnxruntime.quantization.qdq_quantizer import QDQQuantizer
  from onnxruntime.quantization.quant_utils import QuantType, load_model_with_shape_infer

  report = json.loads(ranges_file.read_text())
  if report["model_sha256"] != digest(model) or report["model_sha256"] != meta["onnx_sha256"] or not report["samples"]:
    raise ValueError("calibration/model provenance mismatch")
  ranges = TensorsData(CalibrationMethod.MinMax, {k: tuple(np.array(x, np.float32) for x in pair) for k, pair in report["ranges"].items()})
  with TemporaryDirectory() as td:
    local_model = Path(td) / "source.onnx"
    graph = onnx.load(model)
    opset = next(o.version for o in graph.opset_import if not o.domain)
    # Per-channel Q/DQ axis was introduced in opset 13.
    if opset < 13:
      graph = onnx.version_converter.convert_version(graph, 13)
    onnx.save(graph, local_model)
    inferred = load_model_with_shape_infer(local_model)
  q = QDQQuantizer(inferred, True, False, QuantType.QInt8, QuantType.QInt8, ranges, [], [], ["Conv"], extra_options={})
  q.quantize_model()
  q.model.topological_sort()
  onnx.checker.check_model(q.model.model)
  q.model.save_model_to_file(str(out), False)
  result = {
    **meta,
    "precision": "INT8 QDQ per-channel Conv (FP32 graph I/O)",
    "float_sha256": meta["onnx_sha256"],
    "onnx_sha256": digest(out),
    "activation_range_sha256": digest(ranges_file),
  }
  out.with_suffix(".json").write_text(json.dumps(result, indent=2))


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  sub = parser.add_subparsers(dest="mode", required=True)
  for mode, keys in [
    ("augment", ("model", "out")),
    ("collect", ("augmented", "raw_folder", "metadata", "out")),
    ("finish", ("model", "ranges", "metadata", "out")),
  ]:
    p = sub.add_parser(mode)
    for key in keys:
      p.add_argument("--" + key.replace("_", "-"), dest=key, type=Path, required=True)
  args = parser.parse_args()
  if args.out.exists():
    parser.error("choose a new output path")
  if args.mode == "augment":
    augment(args.model, args.out)
  elif args.mode == "collect":
    from openpilot.common.params import Params
    from openpilot.system.hardware import HARDWARE
    from openpilot.selfdrive.alpamayo.carrot import parking_mode, strictly_parked

    params = Params()
    mode = parking_mode(params)
    if HARDWARE.get_device_type() not in ("tizi", "mici") or mode is None or not strictly_parked(params, mode, wait=True):
      parser.error("a parked C3X/C4 is required for activation measurements")

    def guard():
      if not strictly_parked(params, mode):
        raise RuntimeError("device must remain parked")

    collect(args.augmented, args.raw_folder, json.loads(args.metadata.read_text()), args.out, guard)
  else:
    finish(args.model, args.ranges, json.loads(args.metadata.read_text()), args.out)


if __name__ == "__main__":
  main()
