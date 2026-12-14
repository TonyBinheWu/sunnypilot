package me.shind0.carrotweb;

import java.util.regex.Pattern;

final class CockpitModels {
  private static final Pattern MESH = Pattern.compile("/assets/showroom/[a-z0-9]{2,20}\\.bin");

  static String asset(String path) {
    if (path == null) return null;
    if ("/assets/road-models-v1.glb".equals(path) || "/assets/ego-cuv-v1.glb".equals(path)
        || "/assets/scene-extras-v1.bin".equals(path) || MESH.matcher(path).matches()) {
      return path.substring("/assets/".length());
    }
    return null;
  }
}
