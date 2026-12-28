import me.shind0.carrotweb.CarGesture;

public class CarGestureTest {
  private static int checks;
  private static void check(boolean value) { checks++; if (!value) throw new AssertionError("Car gesture check "+checks); }
  public static void main(String[] args) {
    CarGesture g = new CarGesture(1000,500);
    g.press(); check(g.x()==500 && g.y()==150);
    check(g.drag(100,-50)); check(g.x()==400 && g.y()==200);
    check(!g.drag(500,0)); check(g.x()==400);
    g.press(); check(g.x()==500);
    g.aim(5000,-20); g.press(); check(g.x()==940 && g.y()==30);
    g.aim(Float.NaN,Float.POSITIVE_INFINITY); g.press(); check(g.x()==500 && g.y()==250);
    check(g.pinch(1.05f)==0); check(g.pinch(1.07f)==1);
    CarGesture out = new CarGesture(800,480);
    check(out.pinch(.5f)==-6);
    check(out.pinch(0)==0); check(out.pinch(-1)==0); check(out.pinch(Float.NaN)==0);
    check(new CarGesture(800,480).pinch(1000f)==8);
    check(CarGesture.covered(20,1816)==0); check(CarGesture.covered(130,1816)==0);
    check(CarGesture.covered(1204,1816)==1204); check(CarGesture.covered(-5,1816)==0); check(CarGesture.covered(1816,1816)==0);
    System.out.println("Car gesture checks passed: "+checks);
  }
}
