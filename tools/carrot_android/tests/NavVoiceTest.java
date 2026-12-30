import me.shind0.carrotweb.NavVoice;
import me.shind0.carrotweb.NowPlaying;

public class NavVoiceTest {
  private static int checks;
  private static void check(boolean value) { checks++; if (!value) throw new AssertionError("Voice check "+checks); }
  public static void main(String[] args) {
    check(NavVoice.text((String)null) == null);
    check(NavVoice.text("  300 公尺後左轉\n").equals("300 公尺後左轉"));
    check(NavVoice.text("").isEmpty());
    check(NavVoice.text(new String(new char[900]).replace('\0','a')).length() == 160);
    check(NavVoice.language("zh-TW").toLanguageTag().equals("zh-TW"));
    check(NavVoice.language("ko-KR").getLanguage().equals("ko"));
    for (String bad : new String[]{null,"","zh_TW","x; rm","english"}) check(NavVoice.language(bad).toLanguageTag().equals("zh-TW"));
    check(NowPlaying.position("61000") == 61000);
    for (String bad : new String[]{null,"","-1","1e9","12345678901"}) check(NowPlaying.position(bad) == -1);
    System.out.println("Navigation voice checks passed: "+checks);
  }
}
