"""The playback interrupt of the Panda shares one CPU with SPI. Runs the real C function against a DAC in virtual time."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SOUND = Path(__file__).parents[4] / 'panda/board/stm32h7/sound.h'
HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define DMA_SxCR_EN 1U
#define DMA_SxCR_CT_Pos 19U
#define DMA_SxCR_CT (1U << DMA_SxCR_CT_Pos)
#define PERIOD (500. / 48000. * 1e6)  // one buffer in us
typedef struct { uint32_t CR; } stream;
static double now, lag;
static int enabled = 1;
static uint32_t ct(double t) { return ((uint64_t)((t + 2 * PERIOD - lag) / PERIOD)) & 1U; }
static stream *dac(void) { static stream s; now += .05; s.CR = (ct(now) << DMA_SxCR_CT_Pos) | (enabled ? DMA_SxCR_EN : 0U); return &s; }
#define DMA1_Stream1 (dac())
static uint32_t microsecond_timer_get(void) { return (uint32_t)now; }
static uint32_t get_ts_elapsed(uint32_t a, uint32_t b) { return a - b; }
@FUNCTION@
int main(void) {
  for (int block = 0; block < 40000; block += 500) {
    for (int phase = 0; phase < 20; phase++) {
      lag = 40 + phase * 8;
      enabled = 1;
      const double off = 20 * PERIOD + phase * PERIOD / 20;  // interrupts are off from here for `block`
      uint8_t buf = 1U - ct(lag + 1);
      uint64_t n = 1;
      double longest = 0, late = 0;
      for (now = 0; now < 100 * PERIOD;) {
        const double due = n * PERIOD;
        if (now < due) now = due;
        if ((now >= off) && (now < off + block)) now = off + block;
        n = (uint64_t)(now / PERIOD + 1e-9) + 1;  // missed ones are one interrupt
        const double start = now;
        buf = sound_free_buffer(buf);
        if (ct(now) == buf) return printf("fills the buffer that plays, block %d\n", block), 1;
        if (now - start > longest) longest = now - start;
        if ((now > off + block + 3 * PERIOD) && (now - start > late)) late = now - start;
      }
      if (longest > 1100 || late > 250) return printf("waits %.0f us, later %.0f us, block %d\n", longest, late, block), 1;
    }
  }
  enabled = 0;
  const double start = now;
  if (sound_free_buffer(0) != 1 || now - start > 1) return printf("waits for a DAC that is off\n"), 1;
  return 0;
}
'''


def test_a_missed_interrupt_does_not_keep_the_cpu_busy(tmp_path):
  compiler = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')
  if compiler is None:
    pytest.skip('no C compiler')
  source = SOUND.read_text(encoding='utf-8', errors='replace')
  function = re.search(r'#define SOUND_MAX_WAIT_US.*?\n}\n', source, re.S).group()
  (tmp_path / 'sound.c').write_text(HARNESS.replace('@FUNCTION@', function))
  subprocess.run([compiler, '-Wall', '-Werror', '-o', tmp_path / 'sound', tmp_path / 'sound.c'], check=True)
  result = subprocess.run([tmp_path / 'sound'], capture_output=True, text=True, timeout=20, check=False)
  assert result.returncode == 0, result.stdout
