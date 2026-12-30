package me.shind0.carrotweb;

import android.app.Presentation;
import android.content.Context;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Rect;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.net.Uri;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.View;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;

/** One cockpit page drawn on the surface that Android Auto lends us. */
final class CockpitCarView {
  private static final String TAG = "CockpitCar";
  private static final long LIFT_MS = 160;
  // The middle of the open panel in CSS pixels, or null over the map
  private static final String PANEL = "(()=>{const s=document.getElementById('sheet');if(!s||s.hidden)return null;"
    + "const r=s.getBoundingClientRect();return r.width?[(r.left+r.width/2)/innerWidth,(r.top+r.height/2)/innerHeight]:null;})()";
  // Android Auto shows its back button over the upper right corner after every touch. Keep our own buttons clear of it.
  private static final String CORNER = "(()=>{const id='carrot-cockpit-car';if(location.pathname!=='/cockpit'||document.getElementById(id))return;"
    + "const style=document.createElement('style');style.id=id;style.textContent='#link,[data-panel=music] #sheetClose{margin-right:112px}#cameraBack{display:none!important}';"
    + "document.head.appendChild(style);})()";
  private final Handler ui = new Handler(Looper.getMainLooper());
  private final Context context;
  private final SharedPreferences preferences;
  private final int width, height, dpi;
  private VirtualDisplay display;
  private Presentation window;
  private FrameLayout root;
  private TextView notice;
  private WebView web;
  private CarGesture gesture;
  private CarLink link;
  private NavVoice voice;
  private NowPlaying music;
  private SettingsHome settingsHome;
  private String address;
  private boolean closed, pressed, pageReady;
  private long pressedAt;
  private final Runnable lift = this::lift;
  private final Runnable aim = this::aim;

  CockpitCarView(Context context, Surface surface, int width, int height, int dpi) {
    this.context = context; this.width = width; this.height = height; this.dpi = dpi;
    preferences = context.getSharedPreferences("carrot-web", Context.MODE_PRIVATE);
    gesture = new CarGesture(width,height);
    try {
      display = ((DisplayManager)context.getSystemService(Context.DISPLAY_SERVICE)).createVirtualDisplay("formosa-cockpit-car",
        width, height, Math.max(120,dpi), surface, DisplayManager.VIRTUAL_DISPLAY_FLAG_PRESENTATION | DisplayManager.VIRTUAL_DISPLAY_FLAG_OWN_CONTENT_ONLY);
      window = new Presentation(context, display.getDisplay(), R.style.CockpitTheme);
      root = new FrameLayout(window.getContext()); root.setBackgroundColor(Color.BLACK);
      notice = new TextView(window.getContext()); notice.setTextColor(Color.WHITE); notice.setTextSize(22); notice.setGravity(Gravity.CENTER);
      notice.setPadding(40,20,40,20);
      root.addView(notice, new FrameLayout.LayoutParams(-1,-1));
      window.setContentView(root);
      window.show();
    } catch (WindowManager.InvalidDisplayException | WindowManager.BadTokenException | SecurityException problem) {
      Log.e(TAG,"The car's screen could not be used",problem);
      close(); return;
    }
    reconnect();
  }
  /** Whether this page can go on on the surface the car gives us now. */
  boolean fits(int newWidth, int newHeight, int newDpi) { return !closed && display != null && width == newWidth && height == newHeight && dpi == newDpi; }
  /** The car shows its own cameras or another app. The page and its connection stay. */
  void detach() {
    if (closed || display == null) return;
    lift(); page("pause"); if (music != null) music.pause(); display.setSurface(null);
  }
  void attach(Surface surface) {
    if (closed || display == null) return;
    display.setSurface(surface); page("resume"); if (music != null) music.resume();
    ui.removeCallbacks(aim); ui.postDelayed(aim,350);
  }
  private void page(String action) {
    if (web != null && pageReady) web.evaluateJavascript("(location.origin===" + JSONObject.quote("http://"+address+":7000") + "&&window.CarrotCockpit?."+action+"?.())",null);
  }
  /** Another app beside us covers a part of the surface. The small button above the page does not count. */
  void beside(Rect area) {
    if (closed || root == null || area == null || area.isEmpty()) return;
    int left = CarGesture.covered(area.left,width), right = CarGesture.covered(width-area.right,width);
    if (root.getPaddingLeft() == left && root.getPaddingRight() == right) return;
    root.setPadding(left,0,right,0);
    ui.removeCallbacks(aim); ui.postDelayed(aim,350);
  }
  void reconnect() {
    if (closed) return;
    dropPage();
    say("正在尋找車機…");
    if (link != null) link.close();
    link = new CarLink(context, new CarLink.Listener() {
      @Override public void found(String ip) { open(ip); }
      @Override public void waiting(String text) { say(text); }
    });
    link.start();
  }
  private void say(String text) { if (closed) return; notice.setText(text); notice.setVisibility(View.VISIBLE); }
  private boolean current(Uri uri) {
    return address != null && "http".equals(uri.getScheme()) && address.equals(uri.getHost()) && uri.getPort() == 7000 && uri.getUserInfo() == null;
  }
  @android.annotation.SuppressLint("SetJavaScriptEnabled")
  private void open(String ip) {
    if (closed) return;
    address = ip;
    preferences.edit().putString("last_address",ip).apply();
    ConnectionRecovery.remember(context,"http://"+ip+":7000");
    final WebView page = new WebView(window.getContext());
    web = page; page.setBackgroundColor(Color.rgb(11,22,34));
    WebSettings settings = page.getSettings(); settings.setJavaScriptEnabled(true); settings.setDomStorageEnabled(true);
    settings.setTextZoom(100); settings.setAllowFileAccess(false); settings.setAllowContentAccess(false);
    settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW); settings.setSupportMultipleWindows(false);
    settings.setUserAgentString(settings.getUserAgentString()+" CarrotWebAndroid/0.1 CarrotAssistPhone/1"+CockpitLayout.SETTINGS+NavVoice.SPEAKS+NowPlaying.TOKEN);
    CookieManager.getInstance().setAcceptThirdPartyCookies(page,false);
    page.setWebChromeClient(new WebChromeClient());
    page.setWebViewClient(new WebViewClient() {
      @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
        return request.isForMainFrame() || !"GET".equals(request.getMethod()) || !current(request.getUrl()) ? null
          : CockpitAssets.response(context,request.getUrl());
      }
      // No other site and no other app on the car's screen
      @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
        Uri uri = request.getUrl();
        if (view == web && request.isForMainFrame() && pageReady && "carrotassist".equals(uri.getScheme()) && "app".equals(uri.getHost()) && "/settings".equals(uri.getPath()))
          openSettings("1".equals(uri.getQueryParameter("night")));
        else if (view == web && request.isForMainFrame() && pageReady && "carrotassist".equals(uri.getScheme()) && "app".equals(uri.getHost()) && "/say".equals(uri.getPath())) {
          if (voice == null) voice = new NavVoice(context,() -> { if (web != null && pageReady) web.evaluateJavascript("window.CarrotCockpit?.unheard?.('voice')",null); });
          voice.say(uri);
        } else if (view == web && request.isForMainFrame() && pageReady && "carrotassist".equals(uri.getScheme()) && "app".equals(uri.getHost()) && "/music".equals(uri.getPath())) {
          if (music == null) music = new NowPlaying(context,false,json -> { if (web != null && pageReady) web.evaluateJavascript("(location.origin===" + JSONObject.quote("http://"+address+":7000") + "&&window.CarrotCockpit?.music?.(" + json + "))",null); });
          music.ask(uri);
        }
        return !current(uri);
      }
      @Override public void onPageFinished(WebView view, String url) {
        if (view != web || !current(Uri.parse(url))) return;
        pageReady = true; notice.setVisibility(View.GONE);
        view.evaluateJavascript(CockpitLayout.SCRIPT,null);
        view.evaluateJavascript(CORNER,null);
        aim();
      }
      @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
        if (view == web && request.isForMainFrame()) lost();
      }
      @Override public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
        if (view == web && request.isForMainFrame()) lost();
      }
      @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
        if (view == web) lost();
        return true;
      }
    });
    root.addView(page,0,new FrameLayout.LayoutParams(-1,-1));
    page.loadUrl("http://"+ip+":7000/cockpit");
  }
  private void openSettings(boolean night) {
    if (closed || settingsHome != null) return;
    settingsHome = new SettingsHome(window.getContext(),address,night,true,new SettingsHome.Host() {
      @Override public void page(String expression, android.webkit.ValueCallback<String> answer) {
        if (web == null || !pageReady) { answer.onReceiveValue(null); return; }
        web.evaluateJavascript("(location.origin===" + JSONObject.quote("http://"+address+":7000") + "?(" + expression + "):null)",answer);
      }
      @Override public void app(String action) { /* the car's screen shows none of these */ }
      @Override public void closed() { settingsHome = null; aim(); }
    });
    lift(); root.addView(settingsHome,new FrameLayout.LayoutParams(-1,-1));
  }
  private void lost() {
    // Leave the callback of the page before the page is destroyed.
    ui.post(() -> { if (!closed) reconnect(); });
  }
  private void dropPage() {
    lift(); ui.removeCallbacks(aim); pageReady = false; address = null;
    if (settingsHome != null) { settingsHome.close(); settingsHome = null; }
    if (web == null) return;
    WebView old = web; web = null;
    if (root != null) root.removeView(old);
    old.stopLoading(); old.destroy();
  }
  private void touch(int action, float x, float y) {
    long now = SystemClock.uptimeMillis();
    if (action == MotionEvent.ACTION_DOWN) pressedAt = now;
    MotionEvent event = MotionEvent.obtain(pressedAt,now,action,x,y,0);
    event.setSource(InputDevice.SOURCE_TOUCHSCREEN);
    root.dispatchTouchEvent(event);
    event.recycle();
  }
  void tap(float x, float y) {
    if (closed) return;
    if (!pageReady) { if (web == null) reconnect(); return; } // only the notice is on the screen
    lift();
    touch(MotionEvent.ACTION_DOWN,x,y); touch(MotionEvent.ACTION_UP,x,y);
    ui.removeCallbacks(aim); ui.postDelayed(aim,350);
  }
  void scroll(float distanceX, float distanceY) {
    if (closed || !pageReady) return;
    if (settingsHome != null) { settingsHome.scrollList(distanceY); return; }
    if (!pressed) { pressed = true; gesture.press(); touch(MotionEvent.ACTION_DOWN,gesture.x(),gesture.y()); }
    if (!gesture.drag(distanceX,distanceY)) {
      touch(MotionEvent.ACTION_UP,gesture.x(),gesture.y());
      gesture.press(); touch(MotionEvent.ACTION_DOWN,gesture.x(),gesture.y());
      if (!gesture.drag(distanceX,distanceY)) return;
    }
    touch(MotionEvent.ACTION_MOVE,gesture.x(),gesture.y());
    ui.removeCallbacks(lift); ui.postDelayed(lift,LIFT_MS);
  }
  void lift() {
    ui.removeCallbacks(lift);
    if (!pressed) return;
    pressed = false;
    if (web != null) touch(MotionEvent.ACTION_UP,gesture.x(),gesture.y());
  }
  void fling(float velocityY) { if (settingsHome != null) settingsHome.fling(velocityY); else lift(); }
  void pinch(float x, float y, float factor) {
    if (closed || !pageReady || settingsHome != null) return;
    lift();
    int steps = gesture.pinch(factor);
    if (x < 0 || y < 0) { x = width*.5f; y = height*.3f; } // a double tap has no centre on some cars
    for (int i=0; i<Math.abs(steps); i++) wheel(x,y,steps > 0 ? 1 : -1);
  }
  private void wheel(float x, float y, float amount) {
    long now = SystemClock.uptimeMillis();
    MotionEvent.PointerProperties finger = new MotionEvent.PointerProperties(); finger.id = 0; finger.toolType = MotionEvent.TOOL_TYPE_MOUSE;
    MotionEvent.PointerCoords at = new MotionEvent.PointerCoords(); at.x = x; at.y = y; at.setAxisValue(MotionEvent.AXIS_VSCROLL,amount);
    MotionEvent event = MotionEvent.obtain(now,now,MotionEvent.ACTION_SCROLL,1,new MotionEvent.PointerProperties[]{finger},
      new MotionEvent.PointerCoords[]{at},0,0,1,1,0,0,InputDevice.SOURCE_MOUSE,0);
    root.dispatchGenericMotionEvent(event);
    event.recycle();
  }
  /** A drag starts on the open panel, so that lists scroll. Otherwise it starts on the map. */
  private void aim() {
    if (closed || web == null || !pageReady) return;
    if (settingsHome != null) return;
    final WebView page = web;
    page.evaluateJavascript(PANEL, value -> {
      if (page != web) return;
      float x = .5f, y = .3f; // above the notices in the middle
      try { JSONArray middle = new JSONArray(value); x = (float)middle.getDouble(0); y = (float)middle.getDouble(1); }
      catch (org.json.JSONException | NullPointerException overTheMap) { /* no panel is open */ }
      gesture.aim(page.getLeft()+x*page.getWidth(), page.getTop()+y*page.getHeight());
    });
  }
  void back() {
    if (closed || web == null || !pageReady) return;
    if (settingsHome != null && settingsHome.back()) return;
    web.evaluateJavascript("(location.origin===" + JSONObject.quote("http://"+address+":7000") + "&&!!window.CarrotCockpit?.back?.())",null);
    ui.removeCallbacks(aim); ui.postDelayed(aim,350);
  }
  void close() {
    if (closed) return;
    dropPage(); closed = true;
    ui.removeCallbacksAndMessages(null);
    if (link != null) { link.close(); link = null; }
    if (voice != null) { voice.close(); voice = null; }
    if (music != null) { music.close(); music = null; }
    if (window != null) { try { window.dismiss(); } catch (RuntimeException gone) { Log.w(TAG,"The window was already gone",gone); } window = null; }
    if (display != null) { display.release(); display = null; }
  }
}
