import me.shind0.carrotweb.SettingRules;

public final class SettingRulesTest {
  private static void same(Object wanted, Object got) { if (!wanted.equals(got)) throw new AssertionError(wanted+" but was "+got); }
  public static void main(String[] args) {
    same(SettingRules.Kind.SWITCH,SettingRules.kind("",0,0,1));
    same(SettingRules.Kind.SWITCH,SettingRules.kind("toggle",0,0,1));
    same(SettingRules.Kind.CHOICE,SettingRules.kind("select",2,0,1)); // two named choices are no on and off
    same(SettingRules.Kind.NUMBER,SettingRules.kind("select",0,0,15)); // no names in the catalog
    same(150.0,SettingRules.normalize(151,150,-150,150,Double.NaN));
    same(31.0,SettingRules.normalize(1,0,0,69,31)); same(0.0,SettingRules.normalize(30,31,0,69,31));
    same(0.0,SettingRules.largeStep(0,10,1)); same(10.0,SettingRules.largeStep(-150,150,1)); same(0.0,SettingRules.largeStep(0,100,5));
    same("5",SettingRules.number(5)); same("0.25",SettingRules.number(.25)); same("-150",SettingRules.number(-150));
    same("車道偏移左右修正",SettingRules.title("車道偏移左右修正(0)")); same("音量調節",SettingRules.title("音量調節 (100%)"));
    same("低速打燈暫停轉向（km/h）",SettingRules.title("低速打燈暫停轉向（km/h）")); same("(0)",SettingRules.title("(0)"));
    same("繁",SettingRules.words("繁","简","en","ko")); same("en",SettingRules.words(""," ","en","ko")); same("",SettingRules.words(null,"null","",null));
  }
}
