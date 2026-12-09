"""Build the browser tile renderer using the same raylib revision as the car."""
import argparse
import os
from pathlib import Path
import subprocess

REVISION = "3425bd9d1fb292ede4d80f97a1f4f258f614cffc"
ROOT = Path(__file__).resolve().parents[3]
OUTPUT = ROOT / "openpilot/selfdrive/carrot/web/vendor/raylib/tiles.wasm"


def main():
  parser = argparse.ArgumentParser()
  parser.add_argument("checkout", type=Path, help="clean checkout of commaai/raylib at " + REVISION)
  parser.add_argument("--emcc", default="emcc", help="Emscripten 4.0.21 compiler")
  args = parser.parse_args()
  rev = subprocess.check_output(["git", "-C", args.checkout, "rev-parse", "HEAD"], text=True).strip()
  if rev != REVISION:
    parser.error("raylib checkout must use " + REVISION)
  subprocess.run(["git", "-C", args.checkout, "diff", "--quiet", "HEAD", "--", "src"], check=True)
  src = args.checkout / "src"
  OUTPUT.parent.mkdir(parents=True, exist_ok=True)
  subprocess.run([args.emcc, str(Path(__file__).with_name("tiles.c")), str(src / "rtextures.c"),
                  "-I" + str(src), "-Oz", "-flto", "-DPLATFORM_WEB", "-DEXTERNAL_CONFIG_FLAGS",
                  "-DSUPPORT_MODULE_RTEXTURES", "-fno-ident",
                  "--no-entry", "-sSTANDALONE_WASM=1", "-sFILESYSTEM=0", "-sMALLOC=none",
                  "-sINITIAL_MEMORY=65536", "-sSTACK_SIZE=8192",
                  "-sEXPORTED_FUNCTIONS=_tile_begin,_tile_rect", "-o", str(OUTPUT)],
                 check=True, env={**os.environ, "SOURCE_DATE_EPOCH": "0"})


if __name__ == "__main__":
  main()
