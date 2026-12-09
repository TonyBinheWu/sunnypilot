"""Offline, single-camera replay of alternating Hexagon object and paint inferences."""

import argparse
from collections import Counter
from contextlib import ExitStack
import ctypes as ct
import hashlib
import json
from pathlib import Path
import time

import cv2
import numpy as np


LABELS = {
  "object": {"vehicle", "pedestrian", "tl_red", "tl_yellow", "tl_green"},
  "paint": {"background", "double_yellow", "double_white", "dashed_white", "red_yellow_curb", "gore_area", "stop_line"},
}
NS = 1_000_000_000


def frames(manifest):
  last_id, last_eof, stream = -1, -1, None
  with manifest.open(encoding="utf-8") as src:
    for line in src:
      row = json.loads(line)
      fid, eof, camera = row["source_frame_id"], row["source_eof_ns"], row["camera"]
      if type(fid) is not int or type(eof) is not int or fid <= last_id or eof <= last_eof or eof <= 0:
        raise ValueError("source frame ID and EOF must increase strictly within one recording")
      identity = row["recording"], camera
      if not identity[0] or camera not in ("road", "wide") or stream is not None and identity != stream:
        raise ValueError("use exactly one recording and camera per manifest")
      last_id, last_eof, stream = fid, eof, identity
      yield row


def admissions(rows, paint_hz):
  # Anchor rate slots to the exposure clock. A missed frame is never replayed on the other task.
  anchors, last = {}, {}
  jitter = 12_500_000  # one quarter of a 20 Hz exposure interval
  for row in rows:
    task = "object" if row["source_frame_id"] % 2 else "paint"
    eof = row["source_eof_ns"]
    period = NS // (10 if task == "object" else paint_hz)
    anchor = anchors.setdefault(task, eof)
    slot = (eof - anchor + jitter) // period
    if task in last:
      old_slot, old_eof = last[task]
      if slot <= old_slot or eof - old_eof < period - 2 * jitter:
        yield row, task, False
        continue
    last[task] = slot, eof
    yield row, task, True


def model_contract(task, spec, folder):
  if set(spec["labels"]) != LABELS[task] or len(spec["labels"]) != len(LABELS[task]):
    raise ValueError(f"{task}: explicit export label order required")
  is_object = task == "object"
  w, h = (416, 416) if is_object else (512, 256)
  input_layout, layout = spec["input_layout"], spec["output_layout"]
  if input_layout not in ("NHWC", "NCHW") or spec["color"] not in ("RGB", "BGR"):
    raise ValueError(f"{task}: unsupported input layout/color")
  for key in ("mean", "scale"):
    a = np.asarray(spec[key], dtype=np.float32)
    if a.shape != (3,) or not np.isfinite(a).all() or key == "scale" and (a == 0).any():
      raise ValueError(f"{task}: expected three finite channel values for {key}")
  roi = np.asarray(spec["roi"], dtype=float)
  if roi.shape != (4,) or not (0 <= roi[0] < roi[2] <= 1 and 0 <= roi[1] < roi[3] <= 1):
    raise ValueError(f"{task}: invalid normalized source ROI")
  if not spec["input_name"] or not spec["output_name"] or not 0 < spec["threshold"] <= 1:
    raise ValueError(f"{task}: missing tensor name or invalid display threshold")
  if is_object:
    if spec["resize"] != "letterbox_top_left_114" or tuple(roi) != (0, 0, 1, 1) or layout != "NRC" or spec["encoding"] != "yolox_raw_grid_probability":
      raise ValueError("expected full-frame YOLOX raw 8/16/32 head and top-left 114 padding")
    out = (1, 3549, 10)
  else:
    mw, mh = spec["mask_size"]
    if (
      (mw, mh) not in ((128, 64), (256, 128))
      or layout not in ("NHWC", "NCHW")
      or spec["resize"] != "stretch"
      or spec["encoding"] not in ("logits", "probabilities")
    ):
      raise ValueError("unsupported paint grid, resize, output layout or encoding")
    out = (1, mh, mw, 7) if layout == "NHWC" else (1, 7, mh, mw)
  model = folder / spec["dlc"]
  with model.open("rb") as src:
    digest = hashlib.sha256()
    for chunk in iter(lambda: src.read(1024 * 1024), b""):
      digest.update(chunk)
  if digest.hexdigest() != spec["sha256"]:
    raise ValueError(f"{task}: DLC hash does not match the export contract")
  return {**spec, "path": model, "input_size": (w, h), "input_shape": (1, h, w, 3) if input_layout == "NHWC" else (1, 3, h, w), "output_shape": out}


class DspModel:
  def __init__(self, lib, spec):
    size, ptr = ct.c_size_t, ct.c_void_p
    self.spec, self.lib = spec, lib
    lib.scene_dsp_open.argtypes = [ct.c_char_p, ct.c_char_p, ct.c_char_p, ct.POINTER(size), size, ct.c_char_p, size]
    lib.scene_dsp_open.restype = ptr
    lib.scene_dsp_run.argtypes = [ptr, ptr, size, ptr, size, ct.POINTER(size), size, ct.c_char_p, size]
    lib.scene_dsp_run.restype = ct.c_int
    lib.scene_dsp_close.argtypes = [ptr]
    lib.scene_dsp_close.restype = None
    self.error = ct.create_string_buffer(1024)
    dims = (size * len(spec["input_shape"]))(*spec["input_shape"])
    self.handle = lib.scene_dsp_open(
      bytes(spec["path"]), spec["input_name"].encode(), spec["output_name"].encode(), dims, len(dims), self.error, len(self.error)
    )
    if not self.handle:
      raise RuntimeError(self.error.value.decode(errors="replace"))
    self.out_dims = (size * len(spec["output_shape"]))(*spec["output_shape"])

  def infer(self, image):
    result = np.empty(self.spec["output_shape"], np.float32)
    if not self.lib.scene_dsp_run(
      self.handle, image.ctypes.data, image.size, result.ctypes.data, result.size, self.out_dims, len(self.out_dims), self.error, len(self.error)
    ):
      raise RuntimeError(self.error.value.decode(errors="replace"))
    if not np.isfinite(result).all():
      raise ValueError("non-finite DSP output")
    return result

  def close(self):
    self.lib.scene_dsp_close(self.handle)


def prepare(image, spec):
  sh, sw = image.shape[:2]
  w, h = spec["input_size"]
  l, t, r, b = (round(v * n) for v, n in zip(spec["roi"], (sw, sh, sw, sh), strict=True))
  crop = image[t:b, l:r]
  if not crop.size:
    raise ValueError("empty crop at source resolution")
  if spec["resize"] == "stretch":
    canvas = cv2.resize(crop, (w, h), interpolation=cv2.INTER_LINEAR)
    rw, rh = w, h
  else:
    scale = min(w / (r - l), h / (b - t))
    rw, rh = max(1, int(scale * (r - l))), max(1, int(scale * (b - t)))
    canvas = np.full((h, w, 3), 114, np.uint8)
    cv2.resize(crop, (rw, rh), dst=canvas[:rh, :rw], interpolation=cv2.INTER_LINEAR)
  if spec["color"] == "RGB":
    canvas = canvas[:, :, ::-1]
  tensor = (canvas.astype(np.float32) - np.asarray(spec["mean"], np.float32)) * np.asarray(spec["scale"], np.float32)
  if spec["input_layout"] == "NCHW":
    tensor = tensor.transpose(2, 0, 1)
  return np.ascontiguousarray(tensor[None]), (l, t, r, b), (rw, rh)


def decode_paint(result, spec):
  data = result[0] if spec["output_layout"] == "NHWC" else result[0].transpose(1, 2, 0)
  if spec["encoding"] == "logits":
    data = np.exp(data - data.max(axis=-1, keepdims=True))
    data /= data.sum(axis=-1, keepdims=True)
  elif data.min() < 0 or data.max() > 1 or not np.allclose(data.sum(axis=-1), 1, atol=0.03):
    raise ValueError("DLC output disagrees with declared probability encoding")
  confidence = data.max(axis=-1)
  ids = data.argmax(axis=-1).astype(np.uint8)
  ids[confidence < spec["threshold"]] = 255
  return ids, confidence


def decode_objects(result, spec, size, content):
  from openpilot.selfdrive.ui.onroad.scene_yolox import output_grid

  pred = result[0]
  if not np.isfinite(pred).all():
    raise ValueError("nonfinite YOLOX head")
  probabilities = pred[:, 4:]
  lo, hi = probabilities.min(), probabilities.max()
  if lo < -1e-6 or hi > 1 + 1e-6:
    raise ValueError(f"output disagrees with declared YOLOX probability head: [{lo:g}, {hi:g}]")
  probabilities = np.clip(probabilities, 0, 1)
  scores = probabilities[:, :1] * probabilities[:, 1:]
  ids = scores.argmax(axis=1)
  scores = scores.max(axis=1)
  ix = np.flatnonzero(scores >= spec["threshold"])
  grid, stride = output_grid(416)
  centers = (pred[ix, :2] + grid[ix]) * stride[ix]
  half = np.exp(np.clip(pred[ix, 2:4], -12, 8)) * stride[ix] / 2
  scale = np.asarray(size) / content
  p0, p1 = np.clip((centers - half) * scale, 0, size), np.clip((centers + half) * scale, 0, size)
  rects = np.concatenate((p0, p1 - p0), axis=1)
  valid = (rects[:, 2:] > 0).all(axis=1)
  boxes = []
  for label, name in enumerate(spec["labels"]):
    selected = np.flatnonzero((ids[ix] == label) & valid)
    if selected.size:
      keep = cv2.dnn.NMSBoxes(rects[selected].tolist(), scores[ix[selected]].tolist(), 0.0, 0.45)
      for k in np.asarray(keep, dtype=int).reshape(-1):
        i = selected[k]
        boxes.append({"label": name, "score": float(scores[ix[i]]), "xyxy": [*p0[i], *p1[i]]})
  return sorted(boxes, key=lambda box: -box["score"])


def replay(manifest, output, models, paint_hz, deadline_ms, check_offroad):
  clock = time.monotonic_ns
  totals, first, began = Counter(), None, None
  output.mkdir(parents=True, exist_ok=False)
  with (output / "events.jsonl").open("x", encoding="utf-8") as events:
    for row, task, admit in admissions(frames(manifest), paint_hz):
      eof, fid = row["source_eof_ns"], row["source_frame_id"]
      if first is None:
        first, began = eof, clock()
      release = began + eof - first
      remaining = release - clock()
      if remaining > 0:
        time.sleep(remaining / NS)
      check_offroad()
      event = {k: row[k] for k in ("recording", "camera", "source_frame_id", "source_eof_ns")}
      video_source = {k: row[k] for k in ("video_sha256", "video_sei_verified") if k in row}
      if "rlog_set_sha256" in row:
        event["rlog_set_sha256"] = row["rlog_set_sha256"]
      event.update(video_source)
      event["task"] = task
      deadline = release + deadline_ms * 1_000_000
      status = "rate_skip" if not admit else "expired_before_input"
      if admit and clock() < deadline:
        input_start = clock()
        image = cv2.imread(str(manifest.parent / row["image"]), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        if image is None or tuple(row["source_size"]) != (image.shape[1], image.shape[0]):
          raise ValueError(f"frame {fid}: missing image or wrong source dimensions")
        model = models[task]
        tensor, roi, content = prepare(image, model.spec)
        status = "expired_before_inference"
        check_offroad()
        before = clock()
        event["host_input_ms"] = (before - input_start) / 1e6
        if before < deadline:
          result = model.infer(tensor)
          after = clock()
          event["dsp_call_ms"] = (after - before) / 1e6
          event["backend"] = "snpe-dsp"
          event["model_sha256"] = model.spec["sha256"]
          event["output_name"] = model.spec["output_name"]
          if task == "object":
            event["boxes"] = decode_objects(result, model.spec, row["source_size"], content)
          else:
            ids, confidence = decode_paint(result, model.spec)
            name = f"paint-{fid}.npz"
            np.savez(
              output / name,
              source_frame_id=fid,
              source_eof_ns=eof,
              camera=row["camera"],
              recording=row["recording"],
              rlog_set_sha256=row.get("rlog_set_sha256", ""),
              **video_source,
              model_sha256=model.spec["sha256"],
              output_name=model.spec["output_name"],
              source_size=row["source_size"],
              roi=roi,
              content_roi=(0, 0, ids.shape[1], ids.shape[0]),
              label_ids=ids,
              confidence=confidence,
              labels=model.spec["labels"],
            )
            event["mask"] = name
          completed = clock()
          event["host_output_ms"] = (completed - after) / 1e6
          event["exposure_to_result_ms"] = (completed - release) / 1e6
          status = "late_result" if completed > deadline else "ready"
      event["status"] = status
      totals[task, status] += 1
      events.write(json.dumps(event, allow_nan=False) + "\n")
    if not totals:
      raise ValueError("empty frame manifest")
  elapsed = (clock() - began) / NS
  return {
    "recorded_span_s": (eof - first) / NS,
    "wall_s": elapsed,
    "tasks": {
      task: {
        "counts": {status: n for (name, status), n in totals.items() if name == task},
        "ready_per_wall_s": totals[task, "ready"] / elapsed if elapsed > 0 else None,
      }
      for task in LABELS
    },
  }


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("frames", type=Path, help="one image and original camera metadata per JSONL row")
  parser.add_argument("--paint-hz", type=int, choices=(5, 10), default=5)
  parser.add_argument("--admission-only", action="store_true", help="count eligible recorded exposures without inference")
  parser.add_argument("--contracts", type=Path)
  parser.add_argument("--library", type=Path)
  parser.add_argument("--output", type=Path)
  parser.add_argument("--deadline-ms", type=int, default=50, help="maximum time from source exposure to result")
  args = parser.parse_args()
  if args.admission_only:
    counts = Counter((t if ok else t + "_skipped") for _, t, ok in admissions(frames(args.frames), args.paint_hz))
    if not counts:
      parser.error("empty frame manifest")
    print(json.dumps({"mode": "admission-only", "inferences": 0, "frames": counts}))
    return
  if not (args.contracts and args.library and args.output and args.deadline_ms > 0):
    parser.error("inference requires --contracts, --library, --output and a positive deadline")
  device_path = Path("/sys/firmware/devicetree/base/model")
  if not device_path.is_file() or device_path.read_bytes().rstrip(b"\0").split(b"comma ")[-1] not in (b"tizi", b"mici"):
    parser.error("DSP replay requires a C3X (tizi) or C4 (mici)")
  from openpilot.common.params import Params
  from openpilot.selfdrive.alpamayo.carrot import parking_mode, strictly_parked

  params = Params()
  mode = parking_mode(params)

  def check_offroad(*, wait=False):
    if mode is None or not strictly_parked(params, mode, wait=wait):
      raise RuntimeError("offline replay requires the device to remain offroad")

  check_offroad(wait=True)
  contracts = json.loads(args.contracts.read_text(encoding="utf-8"))
  specs = {k: model_contract(k, contracts[k], args.contracts.parent) for k in LABELS}
  cv2.ocl.setUseOpenCL(False)
  library = ct.CDLL(str(args.library.resolve()))
  with ExitStack() as stack:
    models = {}
    for key, spec in specs.items():
      check_offroad()
      models[key] = DspModel(library, spec)
      stack.callback(models[key].close)
    print(json.dumps(replay(args.frames, args.output, models, args.paint_hz, args.deadline_ms, check_offroad)))


if __name__ == "__main__":
  main()
