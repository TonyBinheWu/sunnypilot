# Browser raylib surfaces

C3X and C4 run the Python UI through pyray and native raylib. The browser uses HTML for text, forms, focus and accessibility. JavaScript asks a small WebAssembly build of raylib's C image functions to paint reusable panel and control surfaces. The module uses a fixed pixel buffer and creates no WebGL context. The onroad mirror displays the image already rendered on the vehicle.

To reproduce `openpilot/selfdrive/carrot/web/vendor/raylib/tiles.wasm`, use Emscripten 4.0.21 and a clean checkout of `commaai/raylib` at `3425bd9d1fb292ede4d80f97a1f4f258f614cffc`. This is the revision pinned in the native build script.

```sh
python tools/carrot_web/raylib/build.py /path/to/raylib
```

The upstream raylib license is distributed beside the module.
