#pragma once

#include <algorithm>
#include <cstdint>
#include <string>

struct CarrotVisionResolution {
  int width;
  int height;
  int bitrate;
};

// Only the dedicated Carrot Vision encoder uses these profiles. Four-pixel
// alignment is accepted by VIDC; preserve aspect and never upscale the source.
inline CarrotVisionResolution carrot_vision_resolution(const std::string &mode, int source_width, int source_height, int base_bitrate) {
  // The usual size is half the source, at least 540 lines: half of C4's OS04C10 frame is blurred on a whole screen.
  // Keep the whole source frame and its aspect for calibrated projection.
  int height = mode == "360" ? 360 : mode == "540" ? 540 : mode == "720" ? 720 : std::max(540, source_height / 2);
  height = std::max(4, std::min(height, source_height) / 4 * 4);
  const int width = std::max(4, std::min(source_width, source_width * height / source_height) / 4 * 4);
  // Baseline H.264 of a moving road needs about 0.2 bits per pixel at 20 Hz: 4 bit/s per pixel with the base of 600 kbit/s.
  const int bitrate = std::clamp<int64_t>(int64_t(base_bitrate) * width * height / 150000, 200000, 4000000);
  return {width, height, bitrate};
}
