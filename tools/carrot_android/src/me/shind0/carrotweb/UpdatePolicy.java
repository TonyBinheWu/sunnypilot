package me.shind0.carrotweb;

import java.net.URI;

public final class UpdatePolicy {
  public static final String MANIFEST = "https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-assist-tw-updates/update.json";
  public static final String COCKPIT_PACKAGE = "me.shind0.carrotweb.tw.cockpit";
  /** Installs beside the released cockpit for tests. Its key differs, so it never takes a released update. */
  public static final String COCKPIT_TEST_PACKAGE = COCKPIT_PACKAGE + ".dev";
  public static boolean cockpit(String packageName) { return COCKPIT_PACKAGE.equals(packageName) || COCKPIT_TEST_PACKAGE.equals(packageName); }
  public static String manifest(String packageName) {
    return cockpit(packageName) ? "https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-cockpit-tw-updates/update.json" : MANIFEST;
  }
  public static boolean validFor(String packageName, long current, long next, String version, String url, String hash) {
    if (COCKPIT_TEST_PACKAGE.equals(packageName)) return false;
    if (!cockpit(packageName)) return "me.shind0.carrotweb.tw".equals(packageName) && valid(current,next,version,url,hash);
    if (next <= current || next > Integer.MAX_VALUE || version == null || !version.matches("[0-9]+\\.[0-9]+\\.[0-9]+") || hash == null || !hash.matches("[a-fA-F0-9]{64}")) return false;
    return ("https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-cockpit-tw-v"+version+"/CarrotCockpit-TW-"+version+".apk").equals(url);
  }
  public static boolean valid(long current, long next, String version, String url, String hash) {
    if (next <= current || next > Integer.MAX_VALUE || version == null || !version.matches("[0-9]+\\.[0-9]+\\.[0-9]+") || hash == null || !hash.matches("[a-fA-F0-9]{64}")) return false;
    return ("https://github.com/TonyBinheWu/sunnypilot/releases/download/carrot-assist-tw-v"+version+"/CarrotAssist-TW-"+version+".apk").equals(url);
  }
  public static final long CHECK_MS = 6*3600000L, LATER_MS = 24*3600000L;
  /** A version the user put off is offered again after a day. A newer one is offered at once. */
  public static boolean offerNow(long code, long laterCode, long laterAt, long now) {
    return code != laterCode || now < laterAt || now-laterAt >= LATER_MS;
  }
  public static boolean downloadHost(String url) {
    try {
      URI uri = new URI(url); String host = uri.getHost();
      return "https".equals(uri.getScheme()) && uri.getUserInfo() == null && (uri.getPort() == -1 || uri.getPort() == 443) &&
        ("github.com".equals(host) || "release-assets.githubusercontent.com".equals(host) || "objects.githubusercontent.com".equals(host));
    } catch (Exception error) { return false; }
  }
}
