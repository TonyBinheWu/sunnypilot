// Lookup of the stock ETCW pixels in one NV12 camera. The same float32 steps as projection_indices in foveation.py:
// NumPy takes 2 ms per camera on a PC, and a calibration update must not cost a C4 its next model frame.
#include <math.h>
#include <stdint.h>

#define COLUMNS 512
#define ROWS 256

static inline int nearest(float value, int length) {
  float r = rintf(value);
  return (int)(r < 0.f ? 0.f : (r > (float)(length - 1) ? (float)(length - 1) : r));
}

// m: 3x3, out: 6 x 128 x 256. Returns how many pixels lie outside the camera, or -1 for a projection that is not valid.
int stock_map(const float *m, int width, int height, int stride, int uv_row, int64_t *out) {
  float sx[COLUMNS], sy[COLUMNS];
  int32_t luma[COLUMNS];
  int outside = 0;
  for (int i = 0; i < 9; i++) {
    if (!isfinite(m[i])) return -1;
  }
  for (int row = 0; row < ROWS; row++) {
    const float y = (float)row;
    const float ay = m[1] * y, by = m[4] * y, zy = m[7] * y;
    int bad = 0;
    for (int col = 0; col < COLUMNS; col++) {
      const float x = (float)col;
      const float z = m[6] * x + zy + m[8];
      sx[col] = (m[0] * x + ay + m[2]) / z;
      sy[col] = (m[3] * x + by + m[5]) / z;
      bad |= !(z > 0.f) | !isfinite(sx[col]) | !isfinite(sy[col]);
    }
    if (bad) return -1;
    for (int col = 0; col < COLUMNS; col++) {
      luma[col] = nearest(sy[col], height) * stride + nearest(sx[col], width);
      outside += (sx[col] < 0.f) | (sx[col] > (float)(width - 1)) | (sy[col] < 0.f) | (sy[col] > (float)(height - 1));
    }
    const int cell = (row / 2) * (COLUMNS / 2), size = (ROWS / 2) * (COLUMNS / 2);
    int64_t *even = out + (row & 1) * size + cell, *odd = even + 2 * size;
    for (int col = 0; col < COLUMNS / 2; col++) {
      even[col] = luma[2 * col];
      odd[col] = luma[2 * col + 1];
    }
    if (row & 1) continue;
    int64_t *u = out + 4 * size + cell, *v = u + size;
    for (int col = 0; col < COLUMNS / 2; col++) {
      const int uv = (uv_row + nearest(sy[2 * col] / 2.f, height / 2)) * stride + 2 * nearest(sx[2 * col] / 2.f, width / 2);
      u[col] = uv;
      v[col] = uv + 1;
    }
  }
  return outside;
}
