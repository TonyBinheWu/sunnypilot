package me.shind0.carrotweb;

/** Android Auto reports how far a finger moved, not where it is. This follows a finger from a chosen start. */
public final class CarGesture {
  private static final float MARGIN = .06f;
  private static final double STEP = 1.12;
  private final int width, height;
  private float startX, startY, x, y;
  private double zoom = 1;
  public CarGesture(int width, int height) { this.width = width; this.height = height; aim(width*.5f, height*.3f); }
  /** How much of the page another app covers at one side. Margins and buttons are smaller than an app. */
  public static int covered(int inset, int size) { return inset > size*.15f && inset < size ? inset : 0; }
  /** Where the next drag starts: over the open panel, or over the free part of the map. */
  public void aim(float toX, float toY) {
    startX = inside(toX,width); startY = inside(toY,height);
  }
  private static float inside(float value, int size) {
    if (Float.isNaN(value) || Float.isInfinite(value)) return size*.5f;
    return Math.max(size*MARGIN, Math.min(size*(1-MARGIN), value));
  }
  public void press() { x = startX; y = startY; }
  /** False when the finger would leave the screen: lift it, press again and repeat the move. */
  public boolean drag(float distanceX, float distanceY) {
    float nextX = x-distanceX, nextY = y-distanceY;
    if (nextX < 0 || nextY < 0 || nextX > width-1 || nextY > height-1) return false;
    x = nextX; y = nextY;
    return true;
  }
  public float x() { return x; }
  public float y() { return y; }
  /** Wheel steps for a pinch, one for every 12 percent. Positive makes the map larger. */
  public int pinch(float factor) {
    if (!(factor > 0) || Float.isInfinite(factor)) return 0;
    zoom *= factor;
    int steps = 0;
    while (zoom >= STEP && steps < 8) { zoom /= STEP; steps++; }
    while (zoom <= 1/STEP && steps > -8) { zoom *= STEP; steps--; }
    return steps;
  }
}
