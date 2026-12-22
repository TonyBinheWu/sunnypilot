from pathlib import Path
from decoder import CORNERS, PROBES, SHORT


def signal(name, start, width, signed=False, scale=.05, offset=0, unit="m"):
  low = -(1 << (width-1)) if signed else 0
  high = low + (1 << width) - 1
  return f' SG_ {name} : {start}|{width}@1{"-" if signed else "+"} ({scale},{offset}) [{low*scale+offset:g}|{high*scale+offset:g}] "{unit}" XXX'


def generate():
  for mode in ('signed13', 'signed14', 'offset', 'direction'):
    lines = ['VERSION "EV6 Bus 1 experimental only"', 'NS_ :', 'BS_:', 'BU_: XXX']
    for addr in sorted(CORNERS | PROBES | SHORT):
      short = addr in SHORT
      lines.append(f'\nBO_ {addr} TEST_{addr:X}: {24 if short else 32} XXX')
      if short:
        width = dict(signed13=13, signed14=14, offset=12, direction=11)[mode]
        lines.append(signal(f'RAW{width}', 64, width, False, 1, 0, ''))
        continue
      for index in range(2):
        start = 64 + index*128
        lines.append(signal(f'S{index+1}_X_{mode}', start, 14 if mode == 'signed14' else 13,
                            mode.startswith('signed'), .05, -102.4 if mode == 'offset' else 0))
        if mode == 'direction':
          lines.append(signal(f'S{index+1}_FLAG', start+13, 1, False, 1, 0, ''))
    yield mode, '\n'.join(lines)+'\n'


if __name__ == '__main__':
  for name, content in generate():
    Path(__file__).with_name(f'ev6_{name}.dbc').write_text(content)
