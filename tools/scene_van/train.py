"""Rebuild the display-only van body classifier from attributed image crops."""
import argparse
import csv
import hashlib
import io
from pathlib import Path
import random
import tempfile
from urllib.request import urlopen

import numpy as np
from PIL import Image
import timm
import torch
import torch.nn.functional as F
from safetensors.torch import load_file
from sklearn.linear_model import LogisticRegression


HERE = Path(__file__).resolve().parent
BACKBONE = 'mobilenetv4_conv_medium.e500_r256_in1k'
REVISION = 'ad66898c045c1b5223ea3f2c0830b74cf2e75bac'
WEIGHT_HASH = '35ca23dc46c0075d9acdcab06d30e5395c4d97e422d8cb5e5e627823aeb7c1fa'
ASSET = HERE.parents[1] / 'openpilot/selfdrive/ui/models/van/body_type.onnx'


def fetch(url):
  with urlopen(url, timeout=30) as response:
    return response.read()


def crop(row, directory):
  path = directory / (row['image_id'] + '_' + row['label'] + '.jpg')
  if not path.exists():
    data = fetch('https://s3.amazonaws.com/open-images-dataset/{source_split}/{image_id}.jpg'.format_map(row))
    with Image.open(io.BytesIO(data)) as original:
      image = original.convert('RGB')
    box = [int(float(row[k]) * n) for k, n in zip(('xmin', 'ymin', 'xmax', 'ymax'), image.size * 2, strict=True)]
    image = image.crop(box)
    image.thumbnail((280, 280))
    output = io.BytesIO()
    image.save(output, format='JPEG', quality=90)
    data = output.getvalue()
    if hashlib.sha256(data).hexdigest() != row['crop_sha256']:
      raise ValueError(f'Image source or JPEG encoder differs for {path.name}')
    path.write_bytes(data)
  if hashlib.sha256(path.read_bytes()).hexdigest() != row['crop_sha256']:
    raise ValueError(f'Crop digest differs for {path.name}')
  with Image.open(path) as image:
    return image.convert('RGB')


def training_views(image):
  w, h = image.size
  dx, dy = round(w*.05), round(h*.05)
  inset = image.crop((dx, dy, w-dx, h-dy))
  small = image.resize((max(16, min(w, 88)), max(16, round(h*min(1., 88/w)))), Image.Resampling.BILINEAR)
  return (image, image.transpose(Image.Transpose.FLIP_LEFT_RIGHT), inset, small, small.transpose(Image.Transpose.FLIP_LEFT_RIGHT))


def encode(model, images):
  batch = np.stack([np.asarray(im.resize((160, 160), Image.Resampling.BILINEAR), np.float32) / 255. for im in images])
  return model.features(torch.from_numpy(batch).permute(0, 3, 1, 2)).numpy()


class BodyType(torch.nn.Module):
  def __init__(self, backbone):
    super().__init__()
    self.backbone = backbone
    self.register_buffer('mean', torch.tensor([.485, .456, .406]).reshape(1, 3, 1, 1))
    self.register_buffer('std', torch.tensor([.229, .224, .225]).reshape(1, 3, 1, 1))
    self.head = torch.nn.Linear(backbone.feature_info[-1]['num_chs'], 4)

  def features(self, rgb):
    encoded = self.backbone.forward_features((rgb - self.mean) / self.std)
    return F.normalize(encoded.mean((2, 3)), dim=1)

  def forward(self, rgb):
    return self.head(self.features(rgb)).softmax(dim=1)


def export_quantized(model, output, images, rows):
  import cv2
  from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static
  from onnxruntime.quantization.shape_inference import quant_pre_process

  class Calibration(CalibrationDataReader):
    def __init__(self):
      rng = random.Random(573)
      selected = []
      for label in ('Bus', 'Car', 'Truck', 'Van'):
        group = [r for r in rows if r['partition'] == 'train' and r['label'] == label]
        selected.extend(rng.sample(group, 48))
      self.rows = iter(selected)

    def get_next(self):
      row = next(self.rows, None)
      if row is None:
        return None
      bgr = cv2.imread(str(images / (row['image_id'] + '_' + row['label'] + '.jpg')))
      patch = cv2.resize(bgr, (160, 160), interpolation=cv2.INTER_AREA if min(bgr.shape[:2]) > 160 else cv2.INTER_LINEAR)
      return {'rgb': np.ascontiguousarray(patch[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255.}

  with tempfile.TemporaryDirectory() as tmp:
    floating, optimized = Path(tmp)/'features.onnx', Path(tmp)/'optimized.onnx'
    torch.onnx.export(model, (torch.zeros(1, 3, 160, 160),), str(floating), input_names=['rgb'], output_names=['body_type'],
                      opset_version=13, dynamo=False, external_data=False)
    quant_pre_process(floating, optimized, skip_symbolic_shape=True)
    quantize_static(str(optimized), str(output), Calibration(), quant_format=QuantFormat.QDQ,
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8, per_channel=True,
                    op_types_to_quantize=['Conv'])


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('cache', type=Path, help='directory for downloaded weights and JPEG crops in oi/')
  parser.add_argument('--output', type=Path, default=ASSET)
  args = parser.parse_args()
  images = args.cache / 'oi'
  images.mkdir(parents=True, exist_ok=True)
  weight = args.cache / (BACKBONE + '.safetensors')
  if not weight.is_file():
    weight.write_bytes(fetch(f'https://huggingface.co/timm/{BACKBONE}/resolve/{REVISION}/model.safetensors'))
  if hashlib.sha256(weight.read_bytes()).hexdigest() != WEIGHT_HASH:
    raise ValueError('Backbone digest mismatch')
  with (HERE / 'open_images.csv').open(newline='', encoding='utf-8') as file:
    rows = list(csv.DictReader(file))
  with (HERE / 'open_images_traffic.csv').open(newline='', encoding='utf-8') as file:
    rows.extend(csv.DictReader(file))
  torch.set_num_threads(6)
  backbone = timm.create_model(BACKBONE, pretrained=False)
  backbone.load_state_dict(load_file(str(weight)))
  model = BodyType(backbone).eval()
  features, labels, train = [], [], []
  pending = []
  with torch.inference_mode():
    for row in rows:
      original = crop(row, images)
      is_train = row['partition'] == 'train'
      for view in training_views(original) if is_train else (original,):
        pending.append(view)
        labels.append(row['label'])
        train.append(is_train)
        if len(pending) == 32:
          features.append(encode(model, pending))
          pending.clear()
    if pending:
      features.append(encode(model, pending))
  x, train, labels = np.concatenate(features), np.array(train), np.array(labels)
  head = LogisticRegression(C=3, max_iter=1200, class_weight='balanced').fit(x[train], labels[train])
  assert head.classes_.tolist() == ['Bus', 'Car', 'Truck', 'Van']
  with torch.no_grad():
    model.head.weight.copy_(torch.from_numpy(head.coef_))
    model.head.bias.copy_(torch.from_numpy(head.intercept_))
  args.output.parent.mkdir(parents=True, exist_ok=True)
  export_quantized(model, args.output, images, rows)
  print(args.output, hashlib.sha256(args.output.read_bytes()).hexdigest())


if __name__ == '__main__':
  main()
