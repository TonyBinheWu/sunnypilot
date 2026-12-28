package me.shind0.carrotweb;

import android.content.Context;
import android.net.Uri;
import android.webkit.WebResourceResponse;
import java.io.IOException;
import java.util.Collections;

/** The display meshes that come with the app, so the vehicle does not have to send them. */
final class CockpitAssets {
  /** Null for everything the vehicle answers itself. The caller has checked the origin. */
  static WebResourceResponse response(Context context, Uri uri) {
    String path = CockpitModels.asset(uri.getEncodedPath());
    if (path == null) return null;
    try {
      return new WebResourceResponse(path.endsWith(".glb") ? "model/gltf-binary" : "application/octet-stream",
        null, 200, "OK", Collections.singletonMap("Cache-Control", "no-store"), context.getAssets().open(path));
    } catch (IOException missing) {
      return new WebResourceResponse("text/plain", "UTF-8", 404, "Missing local mesh", null, null);
    }
  }
  private CockpitAssets() {}
}
