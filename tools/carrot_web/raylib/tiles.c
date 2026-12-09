// Rasterizes CSS-sized skin tiles using raylib's CPU image API. Only these
// image functions are linked, so the browser doesn't need a second GL context.
#include <math.h>
#include <stdint.h>
#include "raylib.h"

#define TILE_LIMIT 96
static Color pixels[TILE_LIMIT * TILE_LIMIT];
static Image tile;

uintptr_t tile_begin(int width, int height) {
  if (width < 1 || height < 1 || width > TILE_LIMIT || height > TILE_LIMIT) return 0;
  tile = (Image){ pixels, width, height, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8 };
  ImageClearBackground(&tile, BLANK);
  return (uintptr_t)pixels;
}

static Color unpack(uint32_t rgba) {
  return (Color){ rgba >> 24, rgba >> 16, rgba >> 8, rgba };
}

// Four subpixel scan lines preserve the fractional coverage of rounded edges.
static void rounded_rect(int x, int y, int width, int height, float radius, Color color) {
  if (width <= 0 || height <= 0) return;
  radius = fminf(fmaxf(0, radius), fminf(width, height) * 0.5f);
  if (radius == 0) {
    ImageDrawRectangle(&tile, x, y, width, height, color);
    return;
  }
  for (int row = 0; row < height; ++row) {
    float inset[4];
    for (int sample = 0; sample < 4; ++sample) {
      float py = row + (sample + 0.5f) * 0.25f;
      float dy = fmaxf(0, radius - fminf(py, height - py));
      inset[sample] = radius - sqrtf(fmaxf(0, radius * radius - dy * dy));
    }
    int edge = (int)ceilf(fmaxf(inset[0], inset[3]));
    if (width > 2 * edge) ImageDrawRectangle(&tile, x + edge, y + row, width - 2 * edge, 1, color);
    for (int col = 0; col < edge; ++col) {
      float coverage = 0;
      for (int sample = 0; sample < 4; ++sample) coverage += fminf(1, fmaxf(0, col + 1 - inset[sample]));
      if (coverage <= 0) continue;
      int right = x + width - 1 - col;
      Color left_dst = GetImageColor(tile, x + col, y + row);
      Color right_dst = GetImageColor(tile, right, y + row);
      Color tint = WHITE;
      tint.a = (unsigned char)(coverage * (255.0f / 4) + 0.5f);
      ImageDrawPixel(&tile, x + col, y + row, ColorAlphaBlend(left_dst, color, tint));
      if (right != x + col) ImageDrawPixel(&tile, right, y + row, ColorAlphaBlend(right_dst, color, tint));
    }
  }
}

void tile_rect(int x, int y, int width, int height, float radius, uint32_t fill, uint32_t border, int stroke) {
  if (x < 0 || y < 0 || x > tile.width || y > tile.height || width > tile.width - x || height > tile.height - y ||
      width <= 0 || height <= 0) return;
  if (stroke > 0) {
    rounded_rect(x, y, width, height, radius, unpack(border));
    x += stroke;
    y += stroke;
    width -= 2 * stroke;
    height -= 2 * stroke;
    radius -= stroke;
  }
  rounded_rect(x, y, width, height, radius, unpack(fill));
}
