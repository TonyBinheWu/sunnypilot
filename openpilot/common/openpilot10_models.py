"""Pinned openpilot 1.0 packages. QCOM exports are from release-mici/tizi-staging."""
from pathlib import Path

SOURCE = '5df3948e31e94c423a7402d06a19d7c3cf64383d'
QCOM = '4cbaf87aa42dba546c8b9cc019bf1a6a6733d2e7'
RUNTIME = '9ae5c0bd3d41b172e156ad3298b7be17d9321afe'
RUNTIME_SHA = '8f0f0ea11f9e8fdf07d240daf38027813ff6d3d7965cf54c792335fb74c7501d'
SCARAB = 'comma-1-scarab-66ac18c7'
SPRINGBOK = 'comma-1-springbok-165e00a3'
HOST_HEADER = 512  # Four 128-byte aligned float inputs before the NV12 pair.
PREFIX = {
  False: f'https://raw.githubusercontent.com/commaai/openpilot/{QCOM}/openpilot/selfdrive/modeld/models/',
  True: f'https://media.githubusercontent.com/media/commaai/openpilot/{SOURCE}/openpilot/selfdrive/modeld/models/',
}

MODELS = {
  SCARAB: dict(name='Scarab (openpilot 1.0)', big=False, size=79749195,
               sha256='66ac18c7695d13296254c0c5ae95cd0ed6b1e89519a24c6a95f9d01b1c3607c5',
               url=PREFIX[False]+'driving_tinygrad.pkl'),
  SPRINGBOK: dict(name='Springbok (openpilot 1.0)', big=True, size=764648487,
                  sha256='165e00a350b6361bf8fb06c296fb8e5f1f5b65464b48836bb88080f32d2b1ed0',
                  url=PREFIX[True]+'big_driving_tinygrad.pkl'),
}
WARPS = {
  'driving_warp_1344x760_tinygrad.pkl': ('fa76e675c09b9792b80e3f240e825bbe95484f9fc2f9aac09f6e9b0d82ae5799', 454957),
  'driving_warp_1928x1208_tinygrad.pkl': ('804d13bae87a698a53e5b612f8e65929ed97dfe5a7bc3e956daf61a9b740db50', 454768),
  'big_driving_warp_1344x760_tinygrad.pkl': ('03e239d1ab9775c3e329a181199b0f9e5b0e905c0e891c67e86722827308c879', 463324),
  'big_driving_warp_1928x1208_tinygrad.pkl': ('1e8b4e7be07b2b3040a33c0abdd9798b55514ee9bae2069c9babdec506cdd360', 463325),
}


def warp_dir(root: Path):
  return root / ('warps-' + SOURCE)


def install(key, offroad, progress):
  from openpilot.common import sunny_models as library
  entry = MODELS[key]
  big = entry['big']
  library.install_runtime(offroad, progress, official=True)
  for name, (sha, size) in WARPS.items():
    if name.startswith('big_') == big:
      library.download(PREFIX[big]+name, sha, warp_dir(library.directory()) / name, offroad, size, progress, name, size)
  library.download(entry['url'], entry['sha256'], library.model_file(key), offroad, entry['size'], progress, entry['name'], entry['size'])
  if not offroad():
    raise ValueError('Installation interrupted')
