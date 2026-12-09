from importlib import import_module
import hashlib
import json

import numpy as np
import pytest

prep = import_module("tools.model_training.prepare_scene_five")
evaluate = import_module("tools.model_training.evaluate_scene_five")


def test_manual_lamp_state_is_required_for_whole_image_and_riders_are_distinct():
  box = {"x1": 10, "y1": 2, "x2": 18, "y2": 13}
  objects = [
    {"category": kind, "box2d": box, "attributes": {"trafficLightColor": color}}
    for kind, color in [("person", "none"), ("rider", "none"), ("truck", "none"), ("traffic light", "yellow")]
  ]
  record = {"frames": [{"objects": objects}]}
  assert [b[0] for b in prep.boxes(record)] == [1, 0, 3]
  objects[-1]["attributes"]["trafficLightColor"] = "none"
  assert prep.boxes(record) is None
  objects[-1]["attributes"].clear()
  assert prep.boxes(record) is None


def test_five_class_evaluation_matches_once_and_preserves_colour_confusion():
  pred = {
    "a": [
      {"label": "tl_red", "score": 0.8, "xyxy": [0, 0, 10, 10]},
      {"label": "tl_red", "score": 0.7, "xyxy": [0, 0, 10, 10]},
      {"label": "tl_yellow", "score": 0.6, "xyxy": [0, 0, 10, 10]},
    ]
  }
  val = {"a": [[2, 0, 0, 10, 10], [4, 20, 20, 28, 30]]}
  result = evaluate.metrics(pred, val, prep.LABELS)
  assert (result["tl_red"]["tp"], result["tl_red"]["fp"]) == (1, 1)
  assert result["tl_green"]["fn"] == result["tl_yellow"]["fp"] == 1
  assert result["tl_red"]["ap50_above_floor"] == pytest.approx(1.0)
  assert not np.isnan(result["tl_green"]["ap50_above_floor"])


def test_restore_checks_original_boxes_and_pinned_sources(tmp_path, monkeypatch):
  source = tmp_path / "manifests"
  source.mkdir()
  replies = {}
  for i, split in enumerate(("train", "val")):
    name = f"{i:08x}-00000000"
    url = f"{prep.DATA}/resolve/{prep.REV}/data/images_100k/100k/{split}/shard_001/{name}.jpg"
    image = b"\xff\xd8" + split.encode()
    spec = {"name": name + ".jpg", "frames": [{"objects": []}]}
    ann = json.dumps(spec).encode()
    row = {
      "id": name,
      "image_url": url,
      "image_sha256": hashlib.sha256(image).hexdigest(),
      "label_blob": hashlib.sha1(b"blob " + str(len(ann)).encode() + b"\0" + ann).hexdigest(),
      "boxes": [],
    }
    replies[url] = image
    replies[url.replace("/data/images_100k/100k/", "/data/labels/100k/")[:-4] + ".json"] = ann
    (source / (split + ".json")).write_text(json.dumps([row]))
  monkeypatch.setattr(prep, "get", replies.__getitem__)
  dest = tmp_path / "data"
  prep.restore(source, dest, 1)
  assert (dest / "val.json").read_bytes() == (source / "val.json").read_bytes()
  path = source / "val.json"
  rows = json.loads(path.read_text())
  rows[0]["boxes"] = [[1, 0, 0, 4, 4]]
  path.write_text(json.dumps(rows))
  with pytest.raises(ValueError, match="box mismatch"):
    prep.restore(source, dest, 1)
  rows[0]["image_url"] = "https://example.invalid/sample.jpg"
  path.write_text(json.dumps(rows))
  with pytest.raises(ValueError, match="pinned BDD"):
    prep.restore(source, dest, 1)
