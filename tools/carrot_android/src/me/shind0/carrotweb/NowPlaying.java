package me.shind0.carrotweb;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.util.List;
import org.json.JSONException;
import org.json.JSONObject;

/** What the music app of this device plays, for the cockpit page, and its keys. Only while the page shows it. Nothing is stored or sent elsewhere. */
public final class NowPlaying {
  interface Listener { void changed(String json); }
  /** In the user agent, so that the page knows it can ask. */
  static final String TOKEN = " CarrotCockpitMusic/1";
  private static final int PICTURE = 320;
  private final Context context;
  private final Listener listener;
  /** The permission can be given here, not on the screen of the car. */
  private final boolean here;
  private final ComponentName access;
  private final MediaSessionManager manager;
  private final Handler ui = new Handler(Looper.getMainLooper());
  private final MediaSessionManager.OnActiveSessionsChangedListener sessions = this::choose;
  private final Runnable tell = this::tell;
  private boolean wanted, listening;
  private MediaController player;
  private String pictureOf = "", picture = "";
  private final MediaController.Callback callback = new MediaController.Callback() {
    @Override public void onPlaybackStateChanged(PlaybackState state) { refresh(); }
    @Override public void onMetadataChanged(MediaMetadata data) { soon(); }
    @Override public void onSessionDestroyed() { refresh(); }
  };

  NowPlaying(Context context, boolean here, Listener listener) {
    this.context = context.getApplicationContext(); this.here = here; this.listener = listener;
    access = new ComponentName(this.context,MusicAccess.class);
    manager = (MediaSessionManager)this.context.getSystemService(Context.MEDIA_SESSION_SERVICE);
  }
  /** carrotassist://app/music?do=... from the page. */
  void ask(Uri uri) {
    String what = uri.getQueryParameter("do");
    if ("on".equals(what)) { wanted = true; resume(); return; }
    if ("off".equals(what)) { wanted = false; pause(); return; }
    MediaController now = player;
    if (now == null || what == null) return;
    MediaController.TransportControls keys = now.getTransportControls();
    switch (what) {
      case "play": keys.play(); break;
      case "pause": keys.pause(); break;
      case "next": keys.skipToNext(); break;
      case "prev": keys.skipToPrevious(); break;
      case "seek": long to = position(uri.getQueryParameter("to")); if (to >= 0) keys.seekTo(to); break;
      default:
    }
  }
  /** Milliseconds, or -1. */
  public static long position(String text) { return text != null && text.matches("\\d{1,9}") ? Long.parseLong(text) : -1; }
  /** Where the user gives the permission. */
  Intent permission() {
    Intent all = new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS);
    if (Build.VERSION.SDK_INT < 30) return all;
    Intent own = new Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
      .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME,access.flattenToString());
    return own.resolveActivity(context.getPackageManager()) != null ? own : all;
  }
  void resume() {
    if (!wanted || manager == null) return;
    pause();
    try {
      manager.addOnActiveSessionsChangedListener(sessions,access,ui); listening = true;
      choose(manager.getActiveSessions(access));
    } catch (SecurityException missing) {
      send("{\"access\":false,\"here\":"+here+"}");
    }
  }
  void pause() {
    ui.removeCallbacks(tell);
    if (listening) manager.removeOnActiveSessionsChangedListener(sessions);
    listening = false; hold(null);
  }
  void close() { wanted = false; pause(); }
  private void refresh() {
    if (!listening) return;
    try { choose(manager.getActiveSessions(access)); } catch (SecurityException taken) { resume(); }
  }
  /** The one that plays, else the one shown before, else the latest. */
  private void choose(List<MediaController> all) {
    MediaController best = null;
    if (all != null) for (MediaController c : all) if (plays(c)) { best = c; break; }
    if (best == null && all != null && player != null) for (MediaController c : all) if (c.getSessionToken().equals(player.getSessionToken())) best = c;
    if (best == null && all != null) for (MediaController c : all) if (c.getMetadata() != null) { best = c; break; }
    if (best == null || player == null || !best.getSessionToken().equals(player.getSessionToken())) hold(best);
    soon();
  }
  private static boolean plays(MediaController c) {
    PlaybackState state = c.getPlaybackState();
    return state != null && (state.getState() == PlaybackState.STATE_PLAYING || state.getState() == PlaybackState.STATE_BUFFERING);
  }
  private void hold(MediaController next) {
    if (player != null) player.unregisterCallback(callback);
    player = next;
    if (player != null) player.registerCallback(callback,ui);
  }
  // Apps change the title, the artist and the picture one after the other
  private void soon() { ui.removeCallbacks(tell); ui.postDelayed(tell,150); }
  private void tell() {
    if (!listening) return;
    try {
      JSONObject out = new JSONObject().put("access",true).put("here",here);
      MediaController now = player;
      MediaMetadata data = now == null ? null : now.getMetadata();
      if (data != null) {
        String title = first(data,MediaMetadata.METADATA_KEY_DISPLAY_TITLE,MediaMetadata.METADATA_KEY_TITLE);
        String artist = first(data,MediaMetadata.METADATA_KEY_ARTIST,MediaMetadata.METADATA_KEY_ALBUM_ARTIST,MediaMetadata.METADATA_KEY_DISPLAY_SUBTITLE);
        PlaybackState state = now.getPlaybackState();
        long length = data.getLong(MediaMetadata.METADATA_KEY_DURATION), can = state == null ? 0 : state.getActions();
        out.put("title",title).put("artist",artist).put("app",label(now.getPackageName())).put("playing",plays(now)).put("length",Math.max(0,length))
          .put("at",at(state)).put("next",(can & PlaybackState.ACTION_SKIP_TO_NEXT) != 0).put("prev",(can & PlaybackState.ACTION_SKIP_TO_PREVIOUS) != 0)
          .put("seek",(can & PlaybackState.ACTION_SEEK_TO) != 0).put("picture",picture(data,title+"\n"+artist));
      }
      send(out.toString());
    } catch (JSONException impossible) { /* only plain values above */ }
  }
  private static long at(PlaybackState state) {
    if (state == null || state.getPosition() < 0) return 0;
    long since = state.getState() == PlaybackState.STATE_PLAYING && state.getLastPositionUpdateTime() > 0
      ? (long)((SystemClock.elapsedRealtime()-state.getLastPositionUpdateTime())*state.getPlaybackSpeed()) : 0;
    return Math.max(0,state.getPosition()+since);
  }
  private static String first(MediaMetadata data, String... keys) {
    for (String key : keys) { CharSequence text = data.getText(key); if (text != null && text.length() > 0) return text.length() > 160 ? text.toString().substring(0,160) : text.toString(); }
    return "";
  }
  private String label(String name) {
    try { return context.getPackageManager().getApplicationLabel(context.getPackageManager().getApplicationInfo(name,0)).toString(); }
    catch (android.content.pm.PackageManager.NameNotFoundException hidden) { return ""; } // Android hides which apps are installed
  }
  private String picture(MediaMetadata data, String of) {
    Bitmap art = null;
    for (String key : new String[]{MediaMetadata.METADATA_KEY_ALBUM_ART,MediaMetadata.METADATA_KEY_ART,MediaMetadata.METADATA_KEY_DISPLAY_ICON}) if (art == null) art = data.getBitmap(key);
    if (art == null || art.isRecycled() || art.getWidth() < 1 || art.getHeight() < 1) return "";
    String id = of+"\n"+art.getGenerationId()+"\n"+art.getWidth();
    if (id.equals(pictureOf)) return picture;
    float scale = Math.min(1f,(float)PICTURE/Math.max(art.getWidth(),art.getHeight()));
    ByteArrayOutputStream bytes = new ByteArrayOutputStream();
    Bitmap small = Bitmap.createScaledBitmap(art,Math.max(1,Math.round(art.getWidth()*scale)),Math.max(1,Math.round(art.getHeight()*scale)),true);
    small.compress(Bitmap.CompressFormat.JPEG,82,bytes);
    pictureOf = id; picture = "data:image/jpeg;base64,"+Base64.encodeToString(bytes.toByteArray(),Base64.NO_WRAP);
    return picture;
  }
  private void send(String json) { listener.changed(json); }
}
