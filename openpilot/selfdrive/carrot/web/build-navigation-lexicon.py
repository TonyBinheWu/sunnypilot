"""Rebuild the small offline Taiwan navigation keyboard dictionary. No user queries."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from urllib.request import urlopen

REVISION = 'f7e5c1c27daf02139879eea891d902d8b647d8b0'
ROOT = 'https://raw.githubusercontent.com/openvanilla/McBopomofo/' + REVISION + '/'
FILES = {
  'LICENSE.txt': '72ed32193b0c629def66df63791b2fb125946b593a3251380e6b949488f47b72',
  'BPMFBase.txt': '0acea11158afb2d4bf6e81729b427c3807c377c9656f6438221ac510ccae29bd',
  'BPMFMappings.txt': 'b52c39c83802112458210bfff3836b501618e8c9637b1bcb20df4e3bf5ae5da0',
  'phrase.occ': '49c21712500f63bbf742bc745fa5c40da36fdd8e8f95a2351bfe03c4e76928fc',
}


def source(name):
  path = name if name == 'LICENSE.txt' else 'Source/Data/' + name
  with urlopen(ROOT + path, timeout=25) as response:
    data = response.read()
  if sha256(data).hexdigest() != FILES[name]:
    raise ValueError(name)
  return data.decode('utf8')


def build():
  weights = {}
  for line in source('phrase.occ').splitlines():
    word, weight = line.rsplit(maxsplit=1)
    weights[word] = float(weight)
  characters = defaultdict(list)
  for line in source('BPMFBase.txt').splitlines():
    char, reading, *meta = line.split()
    if len(char) == 1 and char >= '㐀' and ('big5' in meta or weights.get(char, 0) > 0):
      characters[reading].append(char)
  cities = ('台北 新北 台中 台南 高雄 基隆 桃園 新竹 苗栗 彰化 南投 雲林 嘉義 屏東 宜蘭 花蓮 台東 澎湖 金門 連江 '
            '中山 中正 信義 松山 內湖 南港 大安 士林 北投 萬華 文山 大同 板橋 新店 永和 新莊 汐止 中和 三重 淡水 '
            '復興 忠孝 仁愛 和平 民生 南京 文化 民權 自由 中華 中央 成功 光復 建國 公館 西門 西屯 鳳山 左營 '
            '停車場 加油站 充電站 高鐵 捷運 車站 飯店 餐廳 土城 林口 蘆洲 泰山 三峽 鶯歌 樹林 五股 三芝 八里 萬里 金山 深坑 汐止 竹北 咖啡 便利商店 超市 市政府 百貨 商場 世貿 中心').split()
  destinations = set(cities)
  terms = {}
  for line in source('BPMFMappings.txt').splitlines():
    word, *reading = line.split()
    if word in destinations or (2 <= len(word) <= 6 and word.endswith(
        ('市','區','縣','鄉','鎮','車站','機場','醫院','公園','夜市','園區','站','街','國小','大學','路','車場','國中','高中','市場','捷運'))):
      if len(word) == len(reading):
        terms.setdefault(word, ''.join(reading))
        if len(word) == 3 and word[-1] in '鄉鎮市區縣':
          terms.setdefault(word[:-1], ''.join(reading[:-1]))
  priority = '台北市新區路中山南東西大街站高雄車公園信義桃竹港機場學醫院夜停金門縣巷段號鄉鎮村里弄樓'
  def rank(char):
    return priority.index(char) if char in priority else 100 + 1 / (weights.get(char, 0) + 1)
  data = {
    'credits': 'McBopomofo • https://github.com/openvanilla/McBopomofo/tree/' + REVISION + '\n' + source('LICENSE.txt'),
    'chars': {k: ''.join(sorted(dict.fromkeys(v), key=rank)) for k, v in characters.items()},
    'places': [[terms[k], k] for k in sorted(terms, key=lambda w: (w not in destinations, -weights.get(w, 0)))],
  }
  dest = Path(__file__).parent / 'src/features/cockpit/nav_lexicon.json'
  dest.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'))+'\n', encoding='utf8', newline='\n')


if __name__ == '__main__':
  build()
