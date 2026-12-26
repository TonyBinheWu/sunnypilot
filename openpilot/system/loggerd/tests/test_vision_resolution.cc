#include <cassert>
#include <cmath>
#include "system/loggerd/vision_resolution.h"

int main() {
  for (auto mode : {"standard", "bad", ""}) {
    auto size = carrot_vision_resolution(mode, 1344, 760, 600000);
    assert(size.width == 952 && size.height == 540 && size.bitrate > 1900000 && size.bitrate < 2200000);
  }
  auto original = carrot_vision_resolution("standard", 1928, 1208, 600000);
  assert(original.width == 964 && original.height == 604);
  for (auto source : {std::pair{1344, 760}, std::pair{1928, 1208}, std::pair{640, 480}}) {
    for (auto mode : {"standard", "360", "540", "720"}) {
      auto size = carrot_vision_resolution(mode, source.first, source.second, 600000);
      assert(size.width <= source.first && size.height <= source.second);
      assert(size.width % 4 == 0 && size.height % 4 == 0);
      assert(std::abs(double(size.width) / size.height - double(source.first) / source.second) < .012);
      assert(size.bitrate >= 200000 && size.bitrate <= 4000000);
    }
  }
  auto low = carrot_vision_resolution("360", 1344, 760, 600000);
  auto high = carrot_vision_resolution("720", 1344, 760, 600000);
  // Level 3.1, which browsers accept for sure, ends at 3600 blocks of 16 pixels
  assert((high.width + 15) / 16 * ((high.height + 15) / 16) <= 3600);
  assert(low.bitrate < high.bitrate && low.width < high.width && low.height < high.height);
}
