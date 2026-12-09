"""Evaluate the five-class candidate on the fixed held-out BDD100K frames using the parked onboard CPU."""

import argparse
import hashlib
import json
from pathlib import Path
import time

import cv2
import numpy as np

from ..carrot_mapping.hexagon_scene_replay import decode_objects, prepare


def overlap(box, boxes):
  if not boxes:
    return np.empty(0)
  a, b = np.asarray(box), np.asarray(boxes)
  wh = np.maximum(0, np.minimum(a[2:], b[:, 2:]) - np.maximum(a[:2], b[:, :2]))
  inter = wh.prod(axis=1)
  return inter / ((a[2:] - a[:2]).prod() + (b[:, 2:] - b[:, :2]).prod(axis=1) - inter)


def metrics(predictions, annotations, labels, cut=0.25):
  per_class = {}
  for i, label in enumerate(labels):
    truth = {name: [b[1:] for b in boxes if b[0] == i] for name, boxes in annotations.items()}
    count = sum(len(v) for v in truth.values())
    used = {name: set() for name in truth}
    ordered = sorted(((p["score"], name, p["xyxy"]) for name, dets in predictions.items() for p in dets if p["label"] == label), reverse=True)
    curve, correct, fp, tp = [], 0, 0, 0
    for score, name, box in ordered:
      ious = overlap(box, truth[name])
      for k in used[name]:
        ious[k] = -1
      hit = len(ious) and ious.max() >= 0.5
      if hit:
        used[name].add(int(ious.argmax()))
        correct += 1
      if score >= cut:
        if hit:
          tp += 1
        else:
          fp += 1
      curve.append((correct / count if count else 0.0, correct / (len(curve) + 1)))
    ap = None
    if count:
      ap = float(np.mean([max((p for r, p in curve if r >= t), default=0.0) for t in np.linspace(0, 1, 101)]))
    per_class[label] = {
      "gt": count,
      "tp": tp,
      "fp": fp,
      "fn": count - tp,
      "precision": tp / (tp + fp) if tp + fp else None,
      "recall": tp / count if count else None,
      "ap50_above_floor": ap,
    }
  return per_class


def run(data, model_path, metadata, output, check):
  import resource
  import onnxruntime as ort

  rss_start = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
  if hashlib.sha256(model_path.read_bytes()).hexdigest() != metadata["onnx_sha256"]:
    raise ValueError("candidate ONNX hash mismatch")
  val = data / "val.json"
  if hashlib.sha256(val.read_bytes()).hexdigest() != metadata["labels_sha256"]["val"]:
    raise ValueError("validation manifest hash mismatch")
  catalogue = json.loads(val.read_text())
  opt = ort.SessionOptions()
  opt.intra_op_num_threads = 2
  opt.inter_op_num_threads = 1
  for group in ("intra", "inter"):
    opt.add_session_config_entry(f"session.{group}_op.allow_spinning", "0")
  session = ort.InferenceSession(str(model_path), opt, providers=["CPUExecutionProvider"])
  if session.get_providers() != ["CPUExecutionProvider"]:
    raise RuntimeError("onboard CPU only")
  (inp,) = session.get_inputs()
  (out,) = session.get_outputs()
  if inp.shape != [1, 3, 416, 416] or out.shape != [1, 3549, 10] or inp.name != "images" or out.name != "raw_heads":
    raise ValueError("output differs from five-class export")
  spec = {
    "input_size": (416, 416),
    "roi": (0, 0, 1, 1),
    "resize": "letterbox_top_left_114",
    "color": "BGR",
    "input_layout": "NCHW",
    "mean": (0.0, 0.0, 0.0),
    "scale": (1.0, 1.0, 1.0),
    "threshold": 0.01,
    "labels": metadata["classes"],
  }
  predictions, annotations, durations = {}, {}, []
  minimum, maximum = 1.0, 0.0
  for row in catalogue:
    check()
    name = row["id"]
    contents = (data / "val" / (name + ".jpg")).read_bytes()
    if hashlib.sha256(contents).hexdigest() != row["image_sha256"]:
      raise ValueError("validation frame hash mismatch")
    img = cv2.imdecode(np.frombuffer(contents, np.uint8), cv2.IMREAD_COLOR)
    if img is None or img.shape[:2] != (720, 1280):
      raise ValueError("wrong source shape")
    value, _, content = prepare(img, spec)
    check()
    start = time.perf_counter()
    (raw,) = session.run([out.name], {inp.name: value})
    durations.append(time.perf_counter() - start)
    if not np.isfinite(raw).all():
      raise ValueError("nonfinite held-out prediction")
    minimum = min(minimum, float(raw[..., 4:].min()))
    maximum = max(maximum, float(raw[..., 4:].max()))
    preds = decode_objects(raw, spec, (1280, 720), content)
    predictions[name] = preds
    annotations[name] = row["boxes"]
  per_class = metrics(predictions, annotations, metadata["classes"])
  report = {
    "backend": session.get_providers(),
    "images": len(catalogue),
    "observed_probability_range": [minimum, maximum],
    "weights": metadata["onnx_sha256"],
    "score_cut": 0.25,
    "candidate_floor": 0.01,
    "ap_definition": "101-point interpolated AP@IoU .50; candidate floor .01; classwise NMS .45",
    "split": "colour-enriched official validation subset",
    "class_metrics": per_class,
    "warm_call_ms": {k: float(np.quantile(durations[1:], v) * 1000) for k, v in (("p50", 0.50), ("p90", 0.90), ("p95", 0.95))},
    "start_high_water_rss_kib": rss_start,
    "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
  }
  output.write_text(json.dumps(report, indent=2, allow_nan=False))
  return report


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  for key in ("data", "model", "metadata", "output"):
    parser.add_argument("--" + key, type=Path, required=True)
  args = parser.parse_args()
  from openpilot.common.params import Params
  from openpilot.selfdrive.alpamayo.carrot import parking_mode, strictly_parked
  from openpilot.system.hardware import HARDWARE

  if HARDWARE.get_device_type() not in ("mici", "tizi"):
    parser.error("run held-out inference on a parked C3X or C4")
  params = Params()
  mode = parking_mode(params)

  def check(wait=False):
    if mode is None or not strictly_parked(params, mode, wait=wait):
      raise RuntimeError("device must remain parked")

  check(wait=True)
  cv2.setNumThreads(1)
  cv2.ocl.setUseOpenCL(False)
  print(json.dumps(run(args.data, args.model, json.loads(args.metadata.read_text()), args.output, check)))


if __name__ == "__main__":
  main()
