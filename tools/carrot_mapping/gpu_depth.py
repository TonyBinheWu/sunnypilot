"""Optional loopback-only workstation path for the calibrated cockpit replay."""
import hashlib
from pathlib import Path
import time

import numpy as np


class CudaSurface:
  # depth-anything/Depth-Anything-V2-Metric-Outdoor-Small-hf @ fd2c22027eaf20374204f14099b8341e1925ad39
  FILES = {
    'config.json': '3417ccb9df6fafe7e03c46583db7185d15e8ad4f5bbbdd28295bb06cfb132b48',
    'preprocessor_config.json': '533b16a60445d7cab5086d39b45f92be45624b977972c62d5984d93e98366063',
    'model.safetensors': 'ad065c77a7421ca55159a1f0db9433397a607690f2d76bb8a6fc54b1be7a3124',
  }

  def __init__(self, model: Path, digest: str, folder: Path, adapter: int):
    import torch
    import onnxruntime as ort
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation
    for path, expected in [(model, digest), *((folder/k, v) for k, v in self.FILES.items())]:
      with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
          raise ValueError(f'Unexpected model asset {path.name}')
    if not torch.cuda.is_available() or 'CUDAExecutionProvider' not in ort.get_available_providers():
      raise RuntimeError('Both Torch and ONNX Runtime CUDA are required')
    self.device = torch.device('cuda', adapter)
    ort.preload_dlls()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.add_session_config_entry('session.intra_op.allow_spinning', '0')
    self.session = ort.InferenceSession(str(model), sess_options=opts, providers=[('CUDAExecutionProvider', {'device_id': adapter})])
    self.session.disable_fallback()
    if self.session.get_providers()[0] != 'CUDAExecutionProvider':
      raise RuntimeError('CUDA execution provider unavailable')
    self.processor = AutoImageProcessor.from_pretrained(folder, local_files_only=True, trust_remote_code=False)
    self.net = AutoModelForDepthEstimation.from_pretrained(folder, local_files_only=True, trust_remote_code=False,
                                                         use_safetensors=True).to(self.device).eval()

  def infer_surface(self, pixels):
    import torch
    frame = np.frombuffer(pixels, np.uint8).reshape(126, 224, 4)[:, :, :3]
    values = frame.astype(np.float32)/255
    values -= np.array([.485, .456, .406], np.float32)
    values /= np.array([.229, .224, .225], np.float32)
    started = time.perf_counter()
    occupied, free = self.session.run(['occupied', 'visible_free'], {'rgb': np.ascontiguousarray(values.transpose(2, 0, 1)[None])})
    with torch.inference_mode():
      img = torch.from_numpy(frame.copy()).permute(2, 0, 1).contiguous().to(self.device)
      batch = self.processor(images=img, return_tensors='pt', device=str(self.device))
      raw = self.net(pixel_values=batch.pixel_values.to(self.device)).predicted_depth
      depth = torch.nn.functional.interpolate(raw[:, None], (36, 64), mode='bilinear', align_corners=False)[0, 0].cpu().numpy()
    if occupied.shape != (1,43,36,64) or free.shape != occupied.shape or not np.isfinite(depth).all():
      raise ValueError('Unexpected surface output')
    return occupied, free, depth, (time.perf_counter()-started)*1000
