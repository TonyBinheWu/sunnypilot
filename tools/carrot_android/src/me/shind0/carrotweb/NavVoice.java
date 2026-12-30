package me.shind0.carrotweb;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import java.util.Locale;

/** Speaks the turns of the cockpit page, which has no voice inside an app. Music gets quieter meanwhile. */
public final class NavVoice {
  /** Told once per language that this device cannot speak. */
  interface Missing { void missing(); }
  /** In the user agent, so that the page knows it can ask. */
  static final String SPEAKS = " CarrotCockpitVoice/1", LISTENS = " CarrotCockpitListen/1";
  static final int LONGEST = 160;
  private final Handler ui = new Handler(Looper.getMainLooper());
  private final AudioManager audio;
  private final AudioFocusRequest focus;
  private final AudioAttributes sound = new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();
  private final Context context;
  private final Missing missing;
  private TextToSpeech engine;
  private boolean ready, closed;
  private String waiting, waitingLanguage = "", complained = "";
  private int number;

  NavVoice(Context context, Missing missing) {
    this.context = context.getApplicationContext(); this.missing = missing;
    audio = (AudioManager)context.getSystemService(Context.AUDIO_SERVICE);
    focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(sound).setOnAudioFocusChangeListener(change -> {
      if (change == AudioManager.AUDIOFOCUS_LOSS) stop();
    },ui).build();
  }
  /** What the page asked for in carrotassist://app/say, or null. Empty means silence. */
  static String text(Uri uri) { return text(uri.getQueryParameter("text")); }
  public static String text(String raw) {
    if (raw == null) return null;
    String clean = raw.replaceAll("\\p{Cntrl}"," ").trim();
    return clean.length() > LONGEST ? clean.substring(0,LONGEST) : clean;
  }
  /** A language the page may ask for. */
  public static Locale language(String tag) {
    return tag != null && tag.matches("[a-z]{2}(-[A-Z]{2})?") ? Locale.forLanguageTag(tag) : Locale.TAIWAN;
  }
  void say(Uri uri) {
    String text = text(uri);
    if (closed || text == null) return;
    if (text.isEmpty()) { stop(); return; }
    String tag = uri.getQueryParameter("lang");
    if (engine == null) {
      waiting = text; waitingLanguage = tag;
      engine = new TextToSpeech(context, status -> ui.post(() -> {
        if (closed) return;
        ready = status == TextToSpeech.SUCCESS;
        if (!ready) { complain(""); release(); return; }
        engine.setAudioAttributes(sound);
        engine.setOnUtteranceProgressListener(new UtteranceProgressListener() {
          @Override public void onStart(String id) {}
          @Override public void onDone(String id) { ended(id); }
          @Override public void onError(String id) { ended(id); }
          @Override public void onStop(String id, boolean interrupted) { ended(id); }
        });
        String next = waiting; waiting = null;
        if (next != null) speak(next,waitingLanguage);
      }));
    } else if (!ready) { waiting = text; waitingLanguage = tag; }
    else speak(text,tag);
  }
  private void speak(String text, String tag) {
    Locale locale = language(tag);
    int known = engine.setLanguage(locale);
    if (known < TextToSpeech.LANG_AVAILABLE && "zh".equals(locale.getLanguage())) known = engine.setLanguage(Locale.CHINESE); // any Mandarin is better than none
    if (known < TextToSpeech.LANG_AVAILABLE) { complain(locale.toLanguageTag()); return; }
    audio.requestAudioFocus(focus);
    if (engine.speak(text,TextToSpeech.QUEUE_FLUSH,null,String.valueOf(++number)) != TextToSpeech.SUCCESS) { audio.abandonAudioFocusRequest(focus); release(); }
  }
  private void ended(String id) { ui.post(() -> { if (String.valueOf(number).equals(id)) audio.abandonAudioFocusRequest(focus); }); }
  private void complain(String language) {
    if (language.equals(complained) && !language.isEmpty()) return;
    complained = language; missing.missing();
  }
  void stop() { waiting = null; if (engine != null && ready) engine.stop(); audio.abandonAudioFocusRequest(focus); }
  private void release() { if (engine != null) engine.shutdown(); engine = null; ready = false; }
  void close() { closed = true; stop(); release(); ui.removeCallbacksAndMessages(null); }
}
