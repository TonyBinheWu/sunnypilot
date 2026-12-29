package me.shind0.carrotweb;

/** How one device setting is shown and stepped. The device checks every value again when it is written. */
public final class SettingRules {
  public enum Kind { SWITCH, CHOICE, NUMBER }
  private SettingRules() {}

  public static Kind kind(String control, int optionCount, double min, double max) {
    if (optionCount > 0) return Kind.CHOICE;
    return "toggle".equals(control) || min == 0 && max == 1 ? Kind.SWITCH : Kind.NUMBER;
  }
  public static double normalize(double value, double previous, double min, double max, double nonzeroMin) {
    double next = Math.max(min, Math.min(max, value));
    if (min == Math.rint(min) && max == Math.rint(max)) next = Math.rint(next);
    // Some values are either off or at least this large
    if (next > 0 && next < nonzeroMin) next = next < previous ? 0 : nonzeroMin;
    return next;
  }
  /** A second, larger step for long ranges. 0 when single steps are enough. */
  public static double largeStep(double min, double max, double unit) { return (max-min)/unit >= 50 ? unit*10 : 0; }
  public static String number(double value) {
    if (value == Math.rint(value) && Math.abs(value) < 1e15) return Long.toString((long)value);
    return new java.math.BigDecimal(Double.toString(value)).stripTrailingZeros().toPlainString();
  }
  public static String unit(String displayUnit) {
    if (displayUnit == null) return "";
    switch (displayUnit) {
      case "speedKph": return " km/h";
      case "distanceCm": return " cm";
      case "timeSec": return " 秒";
      case "timeMs": return " ms";
      case "timeMin": return " 分";
      case "percent": return "%";
      case "degree": return "°";
      default: return "";
    }
  }
  /** Titles of the catalog end with the default value in brackets. The app shows the default on its own line. */
  public static String title(String text) {
    String clean = text == null ? "" : text.trim().replaceFirst("\\s*[(（]\\s*-?\\d+(?:\\.\\d+)?\\s*%?\\s*[)）]$","").trim();
    return clean.isEmpty() ? text == null ? "" : text.trim() : clean;
  }
  /** The words of a catalog entry: Traditional Chinese first, like the rest of the cockpit. */
  public static String words(String traditional, String simplified, String english, String korean) {
    for (String text : new String[]{traditional,simplified,english,korean}) if (text != null && !text.trim().isEmpty() && !"null".equals(text)) return text.trim();
    return "";
  }
}
