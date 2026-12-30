package me.shind0.carrotweb;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.assist.AssistContent;
import android.content.Intent;
import android.content.Context;
import android.content.res.Configuration;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONObject;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

public final class MainActivity extends Activity {
  private final Handler ui = new Handler(Looper.getMainLooper());
  private final Map<String, Device> found = new LinkedHashMap<>();
  private final List<DeviceProbe> probes = new ArrayList<>();
  private int background = Color.rgb(16,21,28), foreground = Color.rgb(238,241,246), accent = Color.rgb(237,145,68);
  private LinearLayout root, content, devices;
  private TextView title, status;
  private ProgressBar progress;
  private WebView web;
  private FrameLayout pageArea;
  private SettingsHome settingsHome;
  private Md md;
  private ValueCallback<Uri[]> audioSelection;
  private int audioPickerRequest = 12000;
  private FrameLayout visionFullscreen;
  private WebChromeClient.CustomViewCallback visionFullscreenCallback;
  private int previousSystemUi;
  private View nativeBar, voiceOverlay;
  private boolean visionImmersive;
  private int visionHostSystemUi, visionHostEpoch;
  private final Runnable pollVision = this::pollVisionHost;
  private ExecutorService workers;
  private volatile int generation;
  private long started;
  private boolean scanning, choosing, foregroundActivity;
  private boolean resumeDiscovery;
  private volatile String currentAddress;
  private SharedPreferences preferences;
  private AppUpdater updater;
  private AppDiagnostics diagnostics;
  private boolean pageLoadFailed;
  private ConnectionRecovery recovery;
  private boolean recovering;
  private ConnectionRecovery voiceCheck;
  private long voiceVerifiedUntil;
  private VoiceWelcome welcome;
  private PhoneVoice phoneVoice;
  private SpeechSetup speechSetup;
  private boolean phoneSession, waitingForPermission, resumePhoneVoice, permissionGreeting;
  private int phoneGeneration, permissionDevice;
  private String phoneSearchId;
  private final LocalCommand.DirectionCheck directionCheck = new LocalCommand.DirectionCheck();
  private final SpokenCruise.Check cruiseCheck = new SpokenCruise.Check();
  private static final int PHONE_MIC = 42, PLACE_SPEECH = 43;
  private NavVoice navVoice;
  private NowPlaying nowPlaying;

  private String lastPhoneRequest = "", lastPhoneResult = "failed";
  private boolean voiceStarting, voiceFromAuto, pageReady;
  private int voiceAttempt, autoVoiceGeneration = -1;
  private final Runnable retryVoice = this::beginVoiceAttempt;
  private final Runnable tryAutoVoice = this::maybeStartAutoVoice;
  private CharSequence titleBeforeVoiceCheck;
  private final Runnable voiceTimeout = () -> finishVoiceCheck(ConnectionRecovery.voiceUnavailable());
  private boolean checkAfterBackground;
  private DeviceProbe resumeProbe, reconnectProbe;
  private int connectionRetries;
  private final Runnable retryDevice = this::retryDeviceConnection;
  private static final class Device {
    final String address, name;
    Device(String address, String name) { this.address = address; this.name = name; }
  }
  @Override protected void attachBaseContext(Context base) {
    int percent = DisplayPolicy.normalize(base.getSharedPreferences("carrot-web", MODE_PRIVATE).getInt("native_text_scale",100));
    Configuration config = new Configuration();
    config.fontScale = base.getResources().getConfiguration().fontScale * percent / 100f;
    super.attachBaseContext(base.createConfigurationContext(config));
  }
  private void showTextSize() {
    String[] labels = new String[DisplayPolicy.TEXT_SCALES.length];
    int current = DisplayPolicy.normalize(preferences.getInt("native_text_scale",100));
    final int[] selected = {current};
    int checked = 2;
    for (int i=0;i<labels.length;i++) {
      labels[i] = DisplayPolicy.TEXT_SCALES[i] + "%";
      if (DisplayPolicy.TEXT_SCALES[i] == current) checked=i;
    }
    new AlertDialog.Builder(this).setTitle(UiText.get("앱 기본 화면 글자 크기", "Native interface text size"))
      .setSingleChoiceItems(labels,checked,(dialog,index)->selected[0]=DisplayPolicy.TEXT_SCALES[index])
      .setPositiveButton(UiText.get("적용 및 앱 다시 열기", "Apply and reload app"),(dialog,which)->{
        preferences.edit().putInt("native_text_scale",selected[0]).apply();
        recreate();
      }).setNegativeButton(UiText.get("닫기", "Close"),null).show();
  }
  @Override public void onCreate(Bundle saved) {
    super.onCreate(saved);
    preferences = getSharedPreferences("carrot-web", MODE_PRIVATE);
    initializeVoiceMode(preferences);
    if (!UpdatePolicy.cockpit(getPackageName())) speechSetup = new SpeechSetup(this);
    diagnostics = new AppDiagnostics(this, () -> currentAddress == null ? preferences.getString("last_address", "") : currentAddress,
      this::startSearch, this::manualAddress, () -> showSpeechSetup(""), this::openDeviceDiagnosis);
    updater = new AppUpdater(this, preferences, () -> showSpeechSetup(""), this::showTextSize, diagnostics::open, this::askParked);
    if (!UpdatePolicy.cockpit(getPackageName())) welcome = new VoiceWelcome(this);
    if (!UpdatePolicy.cockpit(getPackageName())) phoneVoice = new PhoneVoice(this, new PhoneVoice.Listener() {
      public void status(String text) { title.setText(text); if (!phoneVoice.listening()) phoneSession = false; }
      public void heard(LocalCommand command) { handlePhoneCommand(command); }
      public void missed(String heard, String reason) {
        directionCheck.clear(); cruiseCheck.clear();
        String text = heard == null ? "" : heard.trim();
        if (text.length() > 48) text = text.substring(0, 48) + "…";
        String prefix = text.isEmpty() ? "" : UiText.format("“%s”로 들었어요. ", "I heard “%s”. ", text);
        replyAndListen(phoneGeneration, prefix + reason);
      }
      public void heardSetting(SpokenSetting setting) { handleSpokenSetting(setting); }
      public void heardCruise(SpokenCruise cruise, boolean needsConfirmation) { handleSpokenCruise(cruise, needsConfirmation); }
      public void findSettings(String query) { startSettingAction("findSettings", JSONObject.quote(query)); }
      public void setupRequired(String reason) { showSpeechSetup(reason); }
    });
    if (UpdatePolicy.cockpit(getPackageName())) {
      md = new Md(this,(getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES);
      background=md.background;foreground=md.ink;accent=md.primary;
    }
    root = column(); root.setBackgroundColor(background);
    if (android.os.Build.VERSION.SDK_INT >= 30) root.setOnApplyWindowInsetsListener((v,insets) -> {
      android.graphics.Insets b = insets.getInsets((visionImmersive ? 0 : WindowInsets.Type.systemBars()) | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
      v.setPadding(b.left,b.top,b.right,b.bottom);
      // The native host already reserves these insets; WebView must not reserve them again.
      return WindowInsets.CONSUMED;
    });
    // API 26-29 use the legacy system-window inset accessors.
    if (android.os.Build.VERSION.SDK_INT < 30) root.setOnApplyWindowInsetsListener((v,insets) -> {
      if (visionImmersive) {
        android.view.DisplayCutout cutout = android.os.Build.VERSION.SDK_INT >= 28 ? insets.getDisplayCutout() : null;
        v.setPadding(cutout == null ? 0 : cutout.getSafeInsetLeft(), cutout == null ? 0 : cutout.getSafeInsetTop(),
          cutout == null ? 0 : cutout.getSafeInsetRight(), cutout == null ? 0 : cutout.getSafeInsetBottom());
      } else v.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());
      return insets.consumeSystemWindowInsets();
    });
    LinearLayout bar = new LinearLayout(this); bar.setGravity(Gravity.CENTER_VERTICAL);
    nativeBar = bar;
    Button search = button("⌕", v -> startSearch()); search.setContentDescription(UiText.get("당근 기기 찾기", "Find Carrot"));
    bar.addView(search,new LinearLayout.LayoutParams(dp(52),fontRowHeight(48)));
    title = text(UpdatePolicy.cockpit(getPackageName()) ? "Formosa 座艙" : "CarrotAssist",18); title.setSingleLine(true); title.setEllipsize(android.text.TextUtils.TruncateAt.END);
    title.setOnClickListener(v -> updater.info()); title.setContentDescription(UiText.get("기기 이름 · 앱 정보와 업데이트 확인", "Device name · App information and updates"));
    bar.addView(title,new LinearLayout.LayoutParams(0,fontRowHeight(48),1)); title.setGravity(Gravity.CENTER_VERTICAL);
    Button visionLayout = button("▣", v -> {
      if (web == null || !pageReady) { notice(UiText.get("기기 웹페이지를 먼저 열어 주세요.", "Open the device web page first.")); return; }
      web.evaluateJavascript(onDevicePage("(()=>{if(!window.CarrotHudOverlay?.togglePresentation)return false;void window.CarrotHudOverlay.togglePresentation().catch(()=>{});return true;})()"), result -> {
        if (!"true".equals(result)) notice(UiText.get("Vision 표시 전환을 위해 차량 소프트웨어를 업데이트해 주세요.", "Update the device software to switch Vision layouts."));
      });
    });
    visionLayout.setOnLongClickListener(v -> {
      if (web == null || !pageReady) { notice(UiText.get("기기 웹페이지를 먼저 열어 주세요.", "Open the device web page first.")); return true; }
      web.evaluateJavascript(onDevicePage("(()=>{if(typeof window.CarrotHudOverlay?.toggleLiveTools!=='function')return 'update';return window.CarrotHudOverlay.toggleLiveTools()?'ok':'open';})()"), result -> {
        if ("\"update\"".equals(result)) notice(UiText.get("Vision 표시 전환을 위해 차량 소프트웨어를 업데이트해 주세요.", "Update the device software to switch Vision layouts."));
        else if (!"\"ok\"".equals(result)) notice(UiText.get("Carrot Vision을 열고 Live View로 전환해 주세요.", "Open Carrot Vision and switch to Live View first."));
      });
      return true;
    });
    visionLayout.setContentDescription(UiText.get("Vision 표시 전환 · 길게 눌러 도구 표시/숨기기", "Switch Vision layout; long press to show or hide tools"));
    if (md == null) bar.addView(visionLayout,new LinearLayout.LayoutParams(dp(48),fontRowHeight(48)));
    else {
      bar.removeView(search); bar.setPadding(dp(16),dp(4),dp(4),0);
      bar.addView(md.key("update",UiText.get("다시 검색", "Search again"),v -> startSearch()),new LinearLayout.LayoutParams(dp(48),fontRowHeight(48)));
      bar.addView(md.key("tune",UiText.get("기기 이름 · 앱 정보와 업데이트 확인", "Device name · App information and updates"),v -> updater.info()),new LinearLayout.LayoutParams(dp(48),fontRowHeight(48)));
    }
    root.addView(bar);
    FrameLayout page = new FrameLayout(this); pageArea = page;
    root.addView(page, new LinearLayout.LayoutParams(-1, 0, 1));
    content = column();
    page.addView(content, new FrameLayout.LayoutParams(-1, -1));
    if (!UpdatePolicy.cockpit(getPackageName())) {
    FloatingVoiceButton assistant = new FloatingVoiceButton(this, preferences);
    voiceOverlay = assistant;
    assistant.setOnClickListener(v -> invokeAssistant());
    page.addView(assistant, new FrameLayout.LayoutParams(dp(68), dp(68)));
    page.addOnLayoutChangeListener((v,l,t,r,b,oldL,oldT,oldR,oldB) -> assistant.place());
    }
    setContentView(root);
    // Android started this screen again, for example after the car's own cameras: go on with the same device, without a search.
    String again = saved == null || !UpdatePolicy.cockpit(getPackageName()) ? null : saved.getString("cockpit_address");
    if (again != null && again.equals(preferences.getString("last_address",""))) openDevice(new Device(again,"Formosa 座艙"));
    else startSearch();
  }
  @Override protected void onSaveInstanceState(Bundle out) {
    super.onSaveInstanceState(out);
    if (currentAddress != null) out.putString("cockpit_address",currentAddress);
  }
  static void initializeVoiceMode(SharedPreferences preferences) {
    // Preserve the launch mode of an existing installation before discovery records its first address.
    if (!preferences.contains("voice_local_first")) {
      boolean alreadyUsed = preferences.contains("last_address") || preferences.contains("voice_auto_start");
      preferences.edit().putBoolean("voice_local_first", !alreadyUsed).apply();
    }
  }
  private int fontRowHeight(int value) { return Math.round(dp(value) * Math.max(1f, getResources().getConfiguration().fontScale)); }
  private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
  private LinearLayout column() { LinearLayout v = new LinearLayout(this); v.setOrientation(LinearLayout.VERTICAL); return v; }
  private TextView text(String value,int size) { TextView v = new TextView(this); v.setText(value); v.setTextSize(size); v.setTextColor(foreground); return v; }
  private Button button(String label,View.OnClickListener listener) { Button b = new Button(this); b.setText(label); b.setAllCaps(false); b.setTextColor(accent); b.setOnClickListener(listener); if (md != null) md.style(b,1); return b; }
  /** Android screens for everything the device, the cockpit page and this app can be set to. */
  private void openSettings(boolean night) {
    if (currentAddress == null || !pageReady || settingsHome != null) return;
    settingsHome = new SettingsHome(this,currentAddress,night,false,new SettingsHome.Host() {
      @Override public void page(String expression, ValueCallback<String> answer) {
        if (web == null || !pageReady) { answer.onReceiveValue(null); return; }
        web.evaluateJavascript(onDevicePage(expression),answer);
      }
      @Override public void app(String action) {
        switch (action) {
          case "find": startSearch(); break;
          case "address": manualAddress(); break;
          case "text": showTextSize(); break;
          case "diagnostics": diagnostics.open(); break;
          default: updater.check(true);
        }
      }
      @Override public void closed() { settingsHome = null; }
    });
    pageArea.addView(settingsHome,new FrameLayout.LayoutParams(-1,-1));
  }
  private void closeSettings() { if (settingsHome != null) { settingsHome.close(); settingsHome = null; } }
  private void stopSearch() {
    closeSettings();
    resumeDiscovery = false;
    cancelDeviceReconnect();
    resetVisionHost();
    stopPhoneVoice(); resumePhoneVoice = false;
    voiceVerifiedUntil = 0;
    if (welcome != null) welcome.reset();
    pageReady = false;
    ui.removeCallbacks(tryAutoVoice);
    cancelVoiceCheck();
    if (resumeProbe != null) { resumeProbe.close(); resumeProbe = null; }
    scanning = false; generation++; ui.removeCallbacks(tick);
    if (progress != null) progress.setVisibility(View.GONE);
    if (workers != null) { workers.shutdownNow(); workers = null; }
    for (DeviceProbe p : probes) p.close(); probes.clear();
  }
  private void hideVisionFullscreen() {
    if (visionFullscreen == null) return;
    FrameLayout fullscreen = visionFullscreen;
    WebChromeClient.CustomViewCallback callback = visionFullscreenCallback;
    visionFullscreen = null; visionFullscreenCallback = null;
    if (fullscreen.getParent() instanceof ViewGroup) ((ViewGroup)fullscreen.getParent()).removeView(fullscreen);
    fullscreen.removeAllViews();
    root.setVisibility(View.VISIBLE);
    getWindow().getDecorView().setSystemUiVisibility(visionImmersive ? immersiveFlags() : previousSystemUi);
    if (callback != null) callback.onCustomViewHidden();
  }
  private int immersiveFlags() {
    return View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY;
  }
  private void setVisionImmersive(boolean enabled) {
    if (visionImmersive == enabled) return;
    if (enabled) visionHostSystemUi = visionFullscreen != null ? previousSystemUi : getWindow().getDecorView().getSystemUiVisibility();
    visionImmersive = enabled;
    if (nativeBar != null) nativeBar.setVisibility(enabled ? View.GONE : View.VISIBLE);
    if (voiceOverlay != null) voiceOverlay.setVisibility(enabled ? View.GONE : View.VISIBLE);
    if (!enabled && visionFullscreen != null) previousSystemUi = visionHostSystemUi;
    getWindow().getDecorView().setSystemUiVisibility(enabled || visionFullscreen != null ? immersiveFlags() : visionHostSystemUi);
    if (UpdatePolicy.cockpit(getPackageName()) && android.os.Build.VERSION.SDK_INT >= 30) {
      android.view.WindowInsetsController controller = getWindow().getDecorView().getWindowInsetsController();
      if (controller != null) {
        controller.setSystemBarsBehavior(android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        if (enabled) controller.hide(WindowInsets.Type.systemBars());
        else controller.show(WindowInsets.Type.systemBars());
      }
    }
    root.requestApplyInsets();
  }
  private void resetVisionHost() {
    visionHostEpoch++; ui.removeCallbacks(pollVision); setVisionImmersive(false);
  }
  private void pollVisionHost() {
    ui.removeCallbacks(pollVision);
    if (!foregroundActivity || isFinishing() || web == null) return;
    if (!pageReady || web.getUrl() == null || !isCurrent(Uri.parse(web.getUrl())) || !hasWindowFocus()
        || (speechSetup != null && speechSetup.showing())) {
      setVisionImmersive(false); ui.postDelayed(pollVision,500); return;
    }
    final int epoch = visionHostEpoch;
    final String url = web.getUrl();
    // Cockpit owns its whole verified viewport. Do not depend on a page's
    // Vision preference, JS timing or a previous Back/exit dismissal.
    if (UpdatePolicy.cockpit(getPackageName()) && "/cockpit".equals(Uri.parse(url).getPath())) {
      setVisionImmersive(true);
      ui.postDelayed(pollVision,500);
      return;
    }
    web.evaluateJavascript(onDevicePage("!!window.CarrotAndroidVision?.sync(true)"), value -> {
      if (epoch != visionHostEpoch || !foregroundActivity || !pageReady || web == null || !url.equals(web.getUrl())) return;
      setVisionImmersive("true".equals(value) && hasWindowFocus() && (speechSetup == null || !speechSetup.showing()));
      ui.postDelayed(pollVision,500);
    });
  }
  private void leaveVisionView() {
    if (web != null && pageReady && web.getUrl() != null && isCurrent(Uri.parse(web.getUrl())))
      // A WebChromeClient custom view may hide the original WebView. Dismiss
      // its UI-only controller even then, while retaining the exact origin guard.
      web.evaluateJavascript("(location.origin===" + JSONObject.quote("http://" + currentAddress + ":7000")
        + " && window.CarrotAndroidVision?.exit())", null);
    resetVisionHost(); hideVisionFullscreen();
    if (foregroundActivity) ui.postDelayed(pollVision,500);
  }
  private void prepareSearchScreen() {
    hideVisionFullscreen();
    if (recovery != null) { recovery.cancel(); recovery = null; }
    recovering = false;
    stopSearch(); choosing = false; found.clear(); currentAddress = null; pageLoadFailed = false;
    if (web != null) { web.stopLoading(); web.loadUrl("about:blank"); }
    content.removeAllViews(); title.setText(UiText.get("당근 기기 찾기", "Find Carrot"));
    LinearLayout panel = column(); panel.setPadding(dp(22),dp(28),dp(22),dp(16));
    LinearLayout results = column();
    ScrollView list = new ScrollView(this);
    list.addView(results);
    panel.addView(list,new LinearLayout.LayoutParams(-1,0,1));
    results.addView(text(UiText.get("당근을 찾고 있어요", "Looking for Carrot"),26));
    TextView help = text(UiText.get("같은 Wi-Fi 또는 휴대폰 핫스팟에 연결해 주세요.\n5초 동안 한 대만 찾으면 자동으로 열립니다.", "Connect to the same Wi-Fi or phone hotspot.\nOne device found within five seconds opens automatically."),16); help.setPadding(0,dp(14),0,dp(16)); results.addView(help);
    status = text(UiText.get("검색 준비 중…", "Preparing search…"),16); results.addView(status);
    progress = new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal); progress.setIndeterminate(true); results.addView(progress);
    devices = column(); results.addView(devices);
    LinearLayout actions = new LinearLayout(this);
    actions.addView(button(UiText.get("다시 검색", "Search again"),v -> startSearch()),actionPlace());
    actions.addView(button(UiText.get("주소 직접 입력", "Enter IP address"),v -> manualAddress()),actionPlace()); panel.addView(actions);
    panel.addView(button(UiText.get("검색 중단", "Stop search"),v -> { stopSearch(); status.setText(UiText.get("검색을 중단했습니다. 발견된 기기를 선택할 수 있어요.", "Search stopped. You can select a device already found.")); progress.setVisibility(View.GONE); }));
    content.addView(panel,new LinearLayout.LayoutParams(-1,-1));
  }
  private LinearLayout.LayoutParams actionPlace() {
    LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0,fontRowHeight(52),1);
    if (md != null) p.setMargins(dp(4),dp(4),dp(4),dp(8));
    return p;
  }
  private void startSearch() {
    prepareSearchScreen();
    List<LocalDevices.Target> targets = targets();
    if (targets.isEmpty()) { resumeDiscovery = true; status.setText(UiText.get("검색할 Wi-Fi를 찾지 못했어요. 연결을 확인하거나 주소를 입력해 주세요.", "No Wi-Fi network found. Check the connection or enter an IP address.")); progress.setVisibility(View.GONE); return; }
    started = SystemClock.elapsedRealtime(); scanning = true; final int token = generation;
    workers = Executors.newFixedThreadPool(32); AtomicInteger cursor = new AtomicInteger();
    for (int w=0;w<32;w++) workers.execute(() -> {
      while (token == generation && SystemClock.elapsedRealtime()-started < DiscoveryPolicy.LIMIT_MS) {
        int index = cursor.getAndIncrement();
        if (index >= targets.size()) break;
        LocalDevices.Target target = targets.get(index);
        if (target.probe.verify(target.address)) {
          String name = UiText.get("당근파일럿", "CarrotPilot");
          try { JSONObject response = new JSONObject(target.probe.get(target.address,"/api/params_bulk?names=CarName",8192));
            String car = response.optJSONObject("values") == null ? "" : response.getJSONObject("values").optString("CarName","");
            if (!car.trim().isEmpty() && !car.equals("0")) name = car.trim().substring(0,Math.min(car.trim().length(),80));
          } catch (Exception ignored) {}
          final Device device = new Device(target.address,name);
          ui.post(() -> { if (token == generation && scanning) addDevice(device); });
        }
      }
    });
    ui.post(tick);
    // Repeat a finite sweep when nothing was found; newly booted devices can appear.
    scheduleRetry(token,targets,5000);
  }
  private void scheduleRetry(int token,List<LocalDevices.Target> targets,long delay) {
    ui.postDelayed(() -> {
      if (token != generation || !scanning || SystemClock.elapsedRealtime()-started >= DiscoveryPolicy.LIMIT_MS) return;
      if (workers instanceof java.util.concurrent.ThreadPoolExecutor && ((java.util.concurrent.ThreadPoolExecutor)workers).getActiveCount() == 0) {
        for (LocalDevices.Target target : targets) {
          if (found.containsKey(target.address)) continue;
          workers.execute(() -> {
            if (token != generation || SystemClock.elapsedRealtime()-started >= DiscoveryPolicy.LIMIT_MS) return;
            if (target.probe.verify(target.address)) ui.post(() -> { if (token == generation && scanning) addDevice(new Device(target.address,UiText.get("당근파일럿", "CarrotPilot"))); });
          });
        }
      }
      scheduleRetry(token,targets,5000);
    },delay);
  }
  private final Runnable tick = new Runnable() {
    @Override public void run() {
      if (!scanning) return;
      long elapsed = SystemClock.elapsedRealtime()-started;
      DiscoveryPolicy.Decision decision = DiscoveryPolicy.decide(elapsed,found.size());
      if (decision == DiscoveryPolicy.Decision.OPEN_ONLY && !choosing) { openDevice(found.values().iterator().next()); return; }
      if (elapsed >= DiscoveryPolicy.LIMIT_MS) {
        stopSearch(); resumeDiscovery = found.isEmpty(); status.setText(found.isEmpty() ? UiText.get("1분 동안 기기를 찾지 못했어요. 같은 Wi-Fi인지 확인한 뒤 다시 검색해 주세요.", "No device found within one minute. Check that you are on the same Wi-Fi and search again.") : UiText.get("검색을 마쳤어요. 연결할 기기를 선택해 주세요.", "Search complete. Select a device to connect.")); return;
      }
      if (found.size() > 1) { choosing = true; status.setText(found.size()+UiText.get("대를 찾았어요. 연결할 기기를 선택해 주세요. · ", " devices found. Select one. · ")+Math.max(0,(60-elapsed/1000))+UiText.get("초 남음", "s remaining")); }
      else if (elapsed < DiscoveryPolicy.QUICK_MS) status.setText(UiText.get("빠른 검색 · ", "Quick search · ")+Math.max(1,(5-elapsed/1000))+UiText.get("초 · 발견 ", "s · Found ")+found.size()+UiText.get("대", ""));
      else status.setText(UiText.get("계속 검색 중 · ", "Searching · ")+Math.max(0,(60-elapsed/1000))+UiText.get("초 남음", "s remaining"));
      ui.postDelayed(this,200);
    }
  };
  private void addDevice(Device device) {
    if (found.containsKey(device.address)) return;
    found.put(device.address,device);
    if (found.size()>1) choosing = true;
    Button row = button(device.name+"\n"+device.address+":7000",v -> openDevice(device));
    row.setGravity(Gravity.START | Gravity.CENTER_VERTICAL); row.setPadding(dp(14),dp(12),dp(14),dp(12));
    LinearLayout.LayoutParams place = new LinearLayout.LayoutParams(-1,fontRowHeight(82));
    if (md != null) { row.setBackground(md.touch(md.surface,20,20)); row.setTextColor(md.ink); row.setTextSize(17); row.setGravity(Gravity.START | Gravity.CENTER_VERTICAL); row.setPadding(dp(20),dp(12),dp(20),dp(12)); place.topMargin = dp(8); }
    devices.addView(row,place);
  }
  private List<LocalDevices.Target> targets() { return LocalDevices.targets(this,preferences.getString("last_address",""),probes); }
  private void manualAddress() {
    resumeDiscovery = false;
    boolean resumeScanOnCancel = scanning;
    if (scanning) stopSearch();
    EditText input = new EditText(this);
    input.setSingleLine(true);
    input.setInputType(android.text.InputType.TYPE_CLASS_PHONE);
    input.setHint("192.168.0.178");
    input.setText(preferences.getString("last_address",""));
    input.setSelectAllOnFocus(true);
    input.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_DONE);
    AlertDialog dialog = new AlertDialog.Builder(this)
      .setTitle(UiText.get("당근 기기 IP 주소", "Carrot device IP address"))
      .setView(input)
      .setNegativeButton(UiText.get("취소", "Cancel"), (d,which) -> d.cancel())
      .setPositiveButton(UiText.get("확인", "OK"), null)
      .setOnCancelListener(d -> { if (resumeScanOnCancel && foregroundActivity) startSearch(); })
      .create();
    dialog.show();
    Button confirm = dialog.getButton(AlertDialog.BUTTON_POSITIVE);
    confirm.setOnClickListener(v -> {
      String address = input.getText().toString().trim();
      if (!DiscoveryPolicy.local(address)) {
        input.setError(UiText.get("같은 네트워크의 IP 주소만 입력해 주세요. 포트는 7000번을 사용합니다.", "Enter an IP address on your local network. Carrot Web uses port 7000."));
        input.requestFocus();
        return;
      }
      dialog.dismiss();
      if (status == null || !status.isAttachedToWindow()) prepareSearchScreen();
      else stopSearch();
      progress.setVisibility(View.VISIBLE);
      status.setText(UiText.get("당근웹인지 확인 중…", "Checking for Carrot Web…")); final int token = generation;
      DeviceProbe probe = new DeviceProbe(url -> (HttpURLConnection)url.openConnection()); probes.add(probe);
      workers = Executors.newSingleThreadExecutor(); workers.execute(() -> {
        boolean valid = probe.verify(address);
        ui.post(() -> { if (token != generation) return; if (valid) openDevice(new Device(address,UiText.get("당근파일럿", "CarrotPilot"))); else { stopSearch(); progress.setVisibility(View.GONE); status.setText(UiText.get("해당 주소에서 당근웹을 확인하지 못했어요. IP와 Wi-Fi 연결을 확인해 주세요.", "Carrot Web was not found at that address. Check the IP address and Wi-Fi connection.")); } });
      });
    });
    input.setOnEditorActionListener((field,action,event) -> {
      if (action != android.view.inputmethod.EditorInfo.IME_ACTION_DONE) return false;
      confirm.performClick();
      return true;
    });
  }
  @android.annotation.SuppressLint("SetJavaScriptEnabled")
  private void openDevice(Device device) {
    String previous = "http://" + preferences.getString("last_address", "") + ":7000";
    ConnectionRecovery.remember(this,previous);
    ConnectionRecovery.remember(this,"http://"+device.address+":7000");
    if (recovery != null) recovery.cancel();
    stopSearch(); currentAddress = device.address; preferences.edit().putString("last_address",device.address).apply(); title.setText(device.name+" · "+device.address);
    content.removeAllViews();
    if (web == null) {
      web = new WebView(this); web.setBackgroundColor(background);
      WebSettings settings = web.getSettings(); settings.setJavaScriptEnabled(true); settings.setDomStorageEnabled(true);
      // Match the existing browser page's CSS sizing. WebView otherwise adds
      // Android font_scale (130% on the test phone) to the page's own typography.
      settings.setTextZoom(100);
      settings.setAllowFileAccess(false); settings.setAllowContentAccess(false); settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
      settings.setMediaPlaybackRequiresUserGesture(true); settings.setSupportMultipleWindows(false);
      settings.setUserAgentString(settings.getUserAgentString()+" CarrotWebAndroid/0.1 CarrotAssistPhone/1"+(UpdatePolicy.cockpit(getPackageName()) ? CockpitLayout.SETTINGS+NavVoice.SPEAKS+NavVoice.LISTENS+NowPlaying.TOKEN : ""));
      CookieManager.getInstance().setAcceptThirdPartyCookies(web,false);
      web.setWebChromeClient(new WebChromeClient() {
        @Override public boolean onShowFileChooser(WebView source, ValueCallback<Uri[]> callback, FileChooserParams params) {
          String[] accept = params.getAcceptTypes();
          if (!cockpitAudioPage(source) || !foregroundActivity || audioSelection != null || accept.length != 1
              || !"audio/*".equals(accept[0]) || params.getMode() != FileChooserParams.MODE_OPEN_MULTIPLE) return false;
          audioSelection = callback;
          audioPickerRequest = audioPickerRequest == 20000 ? 12000 : audioPickerRequest + 1;
          // FileChooserParams has no requesting-frame origin. Only the top-level
          // audio input records a trusted user activation for this picker.
          source.evaluateJavascript(onDevicePage("(()=>{const f=document.getElementById('cockpitAudioFiles');"
            + "if(!f || !f.dataset.pickAt)return false;const age=performance.now()-Number(f.dataset.pickAt);"
            + "delete f.dataset.pickAt;return age>=0 && age<1500;})()"), allowed -> {
            if (audioSelection != callback) return;
            if (!"true".equals(allowed) || !cockpitAudioPage(source) || !foregroundActivity) { finishAudioSelection(null); return; }
            Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
              .setType("audio/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
            try { startActivityForResult(intent, audioPickerRequest); }
            catch (android.content.ActivityNotFoundException | SecurityException e) {
              finishAudioSelection(null);
              android.widget.Toast.makeText(MainActivity.this, "這台裝置無法開啟音訊檔選擇器", android.widget.Toast.LENGTH_SHORT).show();
            }
          });
          return true;
        }
        @Override public void onShowCustomView(View view, CustomViewCallback callback) {
          if (visionFullscreen != null || !localPage()) { callback.onCustomViewHidden(); return; }
          previousSystemUi = getWindow().getDecorView().getSystemUiVisibility();
          visionFullscreenCallback = callback;
          visionFullscreen = new FrameLayout(MainActivity.this);
          visionFullscreen.setBackgroundColor(Color.BLACK);
          visionFullscreen.addView(view,new FrameLayout.LayoutParams(-1,-1));
          root.setVisibility(View.GONE);
          addContentView(visionFullscreen,new ViewGroup.LayoutParams(-1,-1));
          getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        }
        @Override public void onHideCustomView() { leaveVisionView(); }
      });
      final boolean cockpitAssets = UpdatePolicy.cockpit(getPackageName());
      web.setWebViewClient(new WebViewClient() {
        // WebView calls this on a background thread. Only immutable display meshes
        // at the verified device origin are local. Never intercept HTML, APIs or writes.
        @Override public android.webkit.WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
          if (!cockpitAssets || request.isForMainFrame() || !"GET".equals(request.getMethod())) return null;
          Uri uri = request.getUrl();
          if (!isCurrent(uri)) return null;
          return CockpitAssets.response(MainActivity.this,uri);
        }

        @Override public boolean shouldOverrideUrlLoading(WebView view,WebResourceRequest request) {
          Uri uri = request.getUrl();
          if ("carrotassist".equals(uri.getScheme())) {
            // Speaking comes from the route, not from a touch
            if (request.isForMainFrame() && view == web && pageReady && foregroundActivity && "app".equals(uri.getHost()) && "/say".equals(uri.getPath())
                && UpdatePolicy.cockpit(getPackageName()) && view.getUrl()!=null && isCurrent(Uri.parse(view.getUrl()))) {
              if (navVoice == null) navVoice = new NavVoice(MainActivity.this,() -> tellPage("unheard('voice')"));
              navVoice.say(uri); return true;
            }
            if (request.isForMainFrame() && view == web && pageReady && "app".equals(uri.getHost()) && "/music".equals(uri.getPath())
                && UpdatePolicy.cockpit(getPackageName()) && view.getUrl()!=null && isCurrent(Uri.parse(view.getUrl()))) {
              String what = uri.getQueryParameter("do");
              if (nowPlaying == null) nowPlaying = new NowPlaying(MainActivity.this,true,json -> tellPage("music(" + json + ")"));
              if ("access".equals(what)) {
                if (request.hasGesture()) try { startActivity(nowPlaying.permission()); }
                  catch (android.content.ActivityNotFoundException | SecurityException none) { notice("這台裝置沒有「通知存取權」設定。"); }
              } else if ("on".equals(what) || "off".equals(what) || request.hasGesture()) nowPlaying.ask(uri);
              return true;
            }
            if (request.isForMainFrame() && request.hasGesture() && view.getUrl()!=null && isCurrent(Uri.parse(view.getUrl()))
                && UpdatePolicy.cockpit(getPackageName()) && "app".equals(uri.getHost())) {
              if ("/settings".equals(uri.getPath())) openSettings("1".equals(uri.getQueryParameter("night")));
              else if ("/menu".equals(uri.getPath())) { leaveVisionView(); title.performClick(); }
              else if ("/voice".equals(uri.getPath())) invokeAssistant();
              else if ("/listen".equals(uri.getPath())) listenForPlace(uri.getQueryParameter("lang"));
              return true;
            }
            if (request.isForMainFrame() && view.getUrl() != null && isCurrent(Uri.parse(view.getUrl()))) openPhoneApp(uri, view);
            return true;
          }
          if (isCurrent(uri)) return false;
          if (!request.isForMainFrame() || !request.hasGesture()) return true;
          if ("https".equals(uri.getScheme()) || "http".equals(uri.getScheme())) {
            try { startActivity(new Intent(Intent.ACTION_VIEW,uri).addCategory(Intent.CATEGORY_BROWSABLE)); } catch (Exception e) { notice(UiText.get("이 링크를 열 수 있는 브라우저가 필요합니다.", "A browser is required to open this link.")); }
          }
          return true;
        }
        @Override public void onPageStarted(WebView view,String url,android.graphics.Bitmap icon) {
          finishAudioSelection(null); closeSettings();
          pageLoadFailed = false;
          resetVisionHost();
          hideVisionFullscreen();
          pageReady = false; stopPhoneVoice(); cancelVoiceCheck();
          if (nowPlaying != null) nowPlaying.close();
          super.onPageStarted(view,url,icon);
        }
        @Override public void onPageFinished(WebView view,String url) {
          if (!pageLoadFailed && view.getParent() == content && isCurrent(Uri.parse(url))) {
            pageReady = true;
            cancelDeviceReconnect();
            view.setKeepScreenOn(foregroundActivity && UpdatePolicy.cockpit(getPackageName()));
            if (UpdatePolicy.cockpit(getPackageName()))
              view.evaluateJavascript(onDevicePage(CockpitLayout.SCRIPT), null);
            if (UpdatePolicy.cockpit(getPackageName()) && "/cockpit".equals(Uri.parse(url).getPath())) {
              setVisionImmersive(true);
              view.evaluateJavascript(onDevicePage("window.CarrotCockpit?.layoutVersion >= 22"), value -> {
                if ("false".equals(value) && pageReady && foregroundActivity && url.equals(view.getUrl()))
                  android.widget.Toast.makeText(MainActivity.this,"車機仍提供舊座艙版面。請更新 carrot-wip 車機並重新啟動，才能使用新版操作介面。",android.widget.Toast.LENGTH_LONG).show();
              });
            }
            ui.removeCallbacks(pollVision); ui.post(pollVision);
            scheduleAutoVoice();
          }
        }
        @Override public void onReceivedError(WebView view,WebResourceRequest request,android.webkit.WebResourceError error) {
          if (request.isForMainFrame() && isCurrent(request.getUrl())) showDeviceConnectionFailure();
        }
        @Override public void onReceivedHttpError(WebView view,WebResourceRequest request,android.webkit.WebResourceResponse response) {
          if (request.isForMainFrame() && isCurrent(request.getUrl()) && (response.getStatusCode() >= 500
              || UpdatePolicy.cockpit(getPackageName()) && response.getStatusCode() == 404)) showDeviceConnectionFailure();
        }
        @Override public boolean onRenderProcessGone(WebView view,android.webkit.RenderProcessGoneDetail detail) {
          finishAudioSelection(null);
          if(view==web){web=null;showDeviceConnectionFailure();}
          if(view.getParent() instanceof ViewGroup)((ViewGroup)view.getParent()).removeView(view);
          view.destroy();
          return true; // Recovery creates a new verified WebView; storage is retained.
        }
      });
    }
    if (web.getParent()!=null) ((ViewGroup)web.getParent()).removeView(web);
    web.stopLoading(); web.loadUrl("about:blank");
    TextView connecting = text(UiText.get("당근 기기 연결 중…\n기존 ChatGPT 연결을 확인하고 있어요.", "Connecting to Carrot…\nChecking your saved ChatGPT connection."),18);
    connecting.setPadding(dp(22),dp(28),dp(22),dp(16)); content.addView(connecting);
    if (autoVoiceEnabled()) welcome.prepare(device.address);
    recovering = true; final int token = generation;
    recovery = new ConnectionRecovery(this);
    recovery.start("http://"+device.address+":7000",previous,message -> {
      if (token != generation || isFinishing()) return;
      recovering = false;
      content.removeAllViews(); content.addView(web,new LinearLayout.LayoutParams(-1,-1));
      web.loadUrl("http://"+device.address+":7000/"+(UpdatePolicy.cockpit(getPackageName()) ? "cockpit" : ""));
      if (!message.isEmpty() && !phoneMode()) {
        title.setText(UiText.get("ChatGPT 연결 확인 필요 · ", "Check ChatGPT connection · ")+device.address);
        if (foregroundActivity) notice(message);
      }
    });
  }
  /** The speech screen of Android listens. It has the microphone, this app never gets it. */
  private void listenForPlace(String language) {
    if (navVoice != null) navVoice.stop();
    Intent intent = new Intent(android.speech.RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
      .putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE_MODEL,android.speech.RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
      .putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE,NavVoice.language(language).toLanguageTag())
      .putExtra(android.speech.RecognizerIntent.EXTRA_MAX_RESULTS,1);
    try { startActivityForResult(intent,PLACE_SPEECH); }
    catch (android.content.ActivityNotFoundException | SecurityException none) { tellPage("unheard('listen')"); }
  }
  private void tellPage(String call) {
    if (web != null && pageReady && currentAddress != null)
      web.evaluateJavascript("(location.origin===" + JSONObject.quote("http://"+currentAddress+":7000") + "&&window.CarrotCockpit?." + call.replaceFirst("\\(","?.(") + ")",null);
  }
  private void openPhoneApp(Uri uri, WebView source) {
    if (!"phone".equals(uri.getHost()) || uri.getPathSegments().size() != 2 || !"naver_map".equals(uri.getPathSegments().get(0))) return;
    String id = uri.getPathSegments().get(1);
    if (!ConnectionPolicy.token(id)) return;
    long until;
    try { until = Long.parseLong(uri.getQueryParameter("expires")); } catch (RuntimeException e) { return; }
    long remaining = until - System.currentTimeMillis();
    if (remaining <= 0 || remaining > 30000 || !source.isShown() || source.getWindowVisibility() != View.VISIBLE) return;
    if (!id.equals(lastPhoneRequest)) {
      lastPhoneRequest = id; lastPhoneResult = "failed";
      Intent launch = getPackageManager().getLaunchIntentForPackage("com.nhn.android.nmap");
      if (launch == null) lastPhoneResult = "not_installed";
      else {
        try { startActivity(launch); lastPhoneResult = "requested"; }
        catch (android.content.ActivityNotFoundException | SecurityException ignored) {}
      }
    }
    source.evaluateJavascript("window.dispatchEvent(new CustomEvent('carrot-phone-result',{detail:{id:" + JSONObject.quote(id)
      + ",status:" + JSONObject.quote(lastPhoneResult) + "}}))", null);
  }
  private boolean isCurrent(Uri uri) {
    String address = currentAddress;
    return address != null && "http".equals(uri.getScheme()) && address.equals(uri.getHost())
        && uri.getPort()==7000 && uri.getUserInfo()==null;
  }
  private boolean cockpitAudioPage(WebView source) {
    if (source == null || web != source || !pageReady || source.getParent() != content || source.getUrl() == null
        || !UpdatePolicy.cockpit(getPackageName()) || isFinishing()) return false;
    Uri url = Uri.parse(source.getUrl());
    return isCurrent(url) && "/cockpit".equals(url.getPath());
  }
  private void finishAudioSelection(Uri[] selected) {
    ValueCallback<Uri[]> callback = audioSelection;
    audioSelection = null;
    if (callback != null) callback.onReceiveValue(selected);
  }
  private void addAudioDocument(List<Uri> files, Uri uri) {
    if (uri == null || !"content".equals(uri.getScheme()) || uri.getAuthority() == null ||
        uri.getAuthority().startsWith(getPackageName() + ".") || files.contains(uri)) return;
    try {
      String type = getContentResolver().getType(uri);
      if (type != null && type.startsWith("audio/")) files.add(uri);
    } catch (RuntimeException ignored) { /* The provider may have revoked its grant. */ }
  }
  @Override protected void onActivityResult(int request, int result, Intent data) {
    super.onActivityResult(request, result, data);
    if (request == PLACE_SPEECH) {
      ArrayList<String> said = result == RESULT_OK && data != null ? data.getStringArrayListExtra(android.speech.RecognizerIntent.EXTRA_RESULTS) : null;
      String text = said == null || said.isEmpty() ? "" : said.get(0);
      if (result == RESULT_OK) tellPage("heard(" + JSONObject.quote(text) + ")");
      return;
    }
    if (request != audioPickerRequest || audioSelection == null) return;
    List<Uri> files = new ArrayList<>();
    if (result == RESULT_OK && data != null && cockpitAudioPage(web)) {
      if (data.getClipData() == null) addAudioDocument(files, data.getData());
      else for (int i=0; i<Math.min(data.getClipData().getItemCount(), 32); i++)
        addAudioDocument(files, data.getClipData().getItemAt(i).getUri());
    }
    finishAudioSelection(files.isEmpty() ? null : files.toArray(new Uri[0]));
  }
  private void showDeviceConnectionFailure() {
    pageLoadFailed=true;pageReady=false;closeSettings();
    if(web!=null)web.setKeepScreenOn(false);resetVisionHost();hideVisionFullscreen();stopPhoneVoice();cancelVoiceCheck();
    if(web!=null)web.stopLoading();
    if(!foregroundActivity||isFinishing())return;
    content.removeAllViews();
    TextView error=text(UpdatePolicy.cockpit(getPackageName()) ? "座艙頁面無法載入。請先更新並重新啟動 carrot-wip 車機，再重新連線；也可執行連線診斷。" : "zh-tw".equals(UiText.languageCode())?"車機連線發生錯誤，可先執行唯讀診斷，或重新搜尋裝置。":"Device connection failed. Run read-only diagnosis or search again.",18);
    error.setPadding(dp(18),dp(18),dp(18),dp(18));content.addView(error);
    content.addView(button("zh-tw".equals(UiText.languageCode())?"連線自我診斷與修復":"Connection diagnosis and repair",v->diagnostics.open()));
    content.addView(button(UiText.get("다시 검색","Search again"),v->startSearch()));
    if (UpdatePolicy.cockpit(getPackageName()) && currentAddress != null) {
      content.addView(text("會保留目前裝置並自動重新連線；網路恢復後不必重新搜尋。",16));
      content.addView(button("立即重新連線",v->{ui.removeCallbacks(retryDevice);retryDeviceConnection();}));
      ui.removeCallbacks(retryDevice);ui.postDelayed(retryDevice,Math.min(30000L,1000L<<Math.min(connectionRetries,5)));
    }
  }
  private void cancelDeviceReconnect() {
    ui.removeCallbacks(retryDevice);connectionRetries=0;
    if(reconnectProbe!=null){reconnectProbe.close();reconnectProbe=null;}
  }
  private void retryDeviceConnection() {
    if(!UpdatePolicy.cockpit(getPackageName())||!foregroundActivity||isFinishing()||!pageLoadFailed
        ||currentAddress==null||recovering||reconnectProbe!=null)return;
    final String address=currentAddress;final int token=generation;
    final DeviceProbe probe=new DeviceProbe(url->(HttpURLConnection)url.openConnection());reconnectProbe=probe;
    connectionRetries++;
    new Thread(()->{
      boolean valid=probe.verify(address);probe.close();
      ui.post(()->{
        if(reconnectProbe!=probe)return;reconnectProbe=null;
        if(!foregroundActivity||token!=generation||!address.equals(currentAddress)||!pageLoadFailed)return;
        if(valid){
          if(web==null){openDevice(new Device(address,"Formosa 座艙"));return;}
          pageLoadFailed=false;content.removeAllViews();
          if(web.getParent() instanceof ViewGroup)((ViewGroup)web.getParent()).removeView(web);
          content.addView(web,new LinearLayout.LayoutParams(-1,-1));
          web.loadUrl("http://"+address+":7000/cockpit");
        }else ui.postDelayed(retryDevice,Math.min(30000L,1000L<<Math.min(connectionRetries,5)));
      });
    },"carrot-cockpit-reconnect").start();
  }
  private void openDeviceDiagnosis() {
    if(web==null||!pageReady||!foregroundActivity){notice("zh-tw".equals(UiText.languageCode())?"請先恢復車機連線；目前仍可使用 App 的連線及語音檢查。":"Reconnect to the device first; app connection and speech checks remain available.");return;}
    web.evaluateJavascript(onDevicePage("(()=>{if(typeof window.CarrotSelfDiagnostics?.open!=='function')return false;void window.CarrotSelfDiagnostics.open();return true;})()"),value->{
      if(!"true".equals(value))notice("zh-tw".equals(UiText.languageCode())?"請先更新並重新啟動車機，才能使用完整診斷中心。":"Update and restart the device to use full diagnosis.");
    });
  }
  private void invokeAssistant() {
    if (UpdatePolicy.cockpit(getPackageName())) return;
    if (!foregroundActivity) return;
    if (recovering) { notice(UiText.get("당근웹 연결 중이에요. 웹이 열리면 음성을 시작할 수 있어요.", "Connecting to Carrot Web. Voice is available when the page opens.")); return; }
    if (phoneSession) { stopPhoneVoice(); title.setText(currentAddress); return; }
    if (welcome.isGreeting()) { welcome.cancel(); launchVerifiedVoice(); return; }
    startVoice(false);
  }
  private void scheduleAutoVoice() {
    if (UpdatePolicy.cockpit(getPackageName())) return;
    ui.removeCallbacks(tryAutoVoice);
    if (foregroundActivity && pageReady) ui.postDelayed(tryAutoVoice, 450);
  }
  @Override public void onWindowFocusChanged(boolean focus) {
    super.onWindowFocusChanged(focus);
    if (focus && (visionImmersive || visionFullscreen != null)) getWindow().getDecorView().setSystemUiVisibility(immersiveFlags());
    if (!focus && phoneSession) stopPhoneVoice();
    if (focus && ui != null) scheduleAutoVoice();
  }
  private void maybeStartAutoVoice() {
    if (!foregroundActivity || !hasWindowFocus() || !pageReady || recovering || waitingForPermission || speechSetup != null && speechSetup.showing()) return;
    if (preferences.getBoolean("voice_setup_manual_restart", false)) return;
    if (resumePhoneVoice) {
      resumePhoneVoice = false;
      if (permissionDevice == generation && phoneMode()) startVoice(permissionGreeting);
      return;
    }
    if (autoVoiceGeneration != generation && autoVoiceEnabled()) startVoice(true);
  }
  private void startVoice(boolean automatic) {
    if (voiceStarting || !foregroundActivity || speechSetup != null && speechSetup.showing()) return;
    if (automatic && preferences.getBoolean("voice_setup_manual_restart", false)) return;
    autoVoiceGeneration = generation;
    voiceVerifiedUntil = 0;
    if (currentAddress == null) {
      if (!automatic) {
        if (phoneMode()) notice(UiText.get("당근웹에 먼저 연결해 주세요.", "Connect to Carrot Web first."));
        else openAssistant();
      }
      return;
    }
    String page = web == null ? null : web.getUrl();
    if (page == null || !isCurrent(Uri.parse(page))) {
      if (!automatic) voiceProblem(UiText.get("당근웹이 아직 열리지 않았어요.", "Carrot Web has not opened yet."));
      return;
    }
    if (!automatic) preferences.edit().putBoolean("voice_setup_manual_restart", false).apply();
    if (phoneMode()) { startPhoneVoice(automatic); return; }
    voiceStarting = true;
    voiceFromAuto = automatic;
    if (automatic) welcome.prepare(currentAddress);
    voiceAttempt = 0;
    titleBeforeVoiceCheck = title.getText();
    beginVoiceAttempt();
  }
  private boolean phoneMode() { return preferences.getBoolean("voice_local_first", true); }
  private boolean autoVoiceEnabled() { return !UpdatePolicy.cockpit(getPackageName()) && preferences.getBoolean("voice_auto_start", phoneMode()); }

  private void stopPhoneVoice() {
    phoneGeneration++; directionCheck.clear(); cruiseCheck.clear(); phoneSearchId = null;
    if (phoneVoice != null) phoneVoice.stop();
    if (phoneSession && welcome != null) welcome.cancel();
    phoneSession = false;
  }

  private boolean localPage() {
    return foregroundActivity && !isFinishing() && (speechSetup == null || !speechSetup.showing()) && hasWindowFocus() && pageReady && web != null && web.getUrl() != null
      && isCurrent(Uri.parse(web.getUrl())) && phoneMode();
  }
  private boolean currentSession(int token) { return phoneSession && token == phoneGeneration && localPage(); }
  private String onDevicePage(String expression) {
    return "(location.origin===" + JSONObject.quote("http://" + currentAddress + ":7000") +
      " && !document.hidden && (" + expression + "))";
  }
  private void askParked(android.webkit.ValueCallback<String> answer) {
    if (!foregroundActivity || recovering) { answer.onReceiveValue("wait"); return; }
    if (currentAddress == null || pageLoadFailed) { answer.onReceiveValue(scanning ? "wait" : "yes"); return; }
    if (web == null || !pageReady) { answer.onReceiveValue("wait"); return; }
    web.evaluateJavascript(onDevicePage("typeof window.CarrotCockpit?.updateAllowed!=='function'?'unknown':window.CarrotCockpit.updateAllowed()"),
      value -> answer.onReceiveValue(value == null ? "wait" : value.replace("\"", "")));
  }
  private void showSpeechSetup(String reason) {
    preferences.edit().putBoolean("voice_setup_manual_restart", true).apply();
    if (phoneVoice != null) phoneVoice.resetSupport();
    stopPhoneVoice(); resumePhoneVoice = false; waitingForPermission = false;
    autoVoiceGeneration = generation;
    ui.removeCallbacks(tryAutoVoice); cancelVoiceCheck();
    if (welcome != null) welcome.cancel();
    if (!isFinishing() && speechSetup != null) speechSetup.show(reason);
  }
  private void startPhoneVoice(boolean automatic) {
    if (!localPage() || phoneSession || waitingForPermission) return;
    final int token = ++phoneGeneration;
    directionCheck.clear(); cruiseCheck.clear(); phoneSearchId = null; phoneSession = true;
    web.evaluateJavascript(onDevicePage("typeof window.CarrotLocalVoice?.start === 'function'"), value -> {
      if (!currentSession(token)) return;
      if (!"true".equals(value)) {
        stopPhoneVoice();
        notice(UiText.get("정차 후 당근 기기를 GitPull하고 재시작해 주세요. 휴대폰 직접 음성 명령에는 새 당근웹이 필요해요.",
                          "Update and restart the parked Carrot device. Direct voice commands need the updated Carrot Web."));
        return;
      }
      if (checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
        phoneSession = false;
        waitingForPermission = true; permissionDevice = generation; permissionGreeting = automatic;
        requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO}, PHONE_MIC);
        return;
      }
      welcome.prepare(currentAddress);
      Runnable listen = () -> { if (currentSession(token)) phoneVoice.listen(); };
      if (automatic) welcome.greet(listen); else listen.run();
    });
  }

  @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] grants) {
    super.onRequestPermissionsResult(request, permissions, grants);
    if (request == SpeechSetup.PERMISSION_REQUEST) { if (speechSetup != null) speechSetup.permissionResult(); return; }
    if (request != PHONE_MIC) return;
    waitingForPermission = false;
    if (grants.length > 0 && grants[0] == android.content.pm.PackageManager.PERMISSION_GRANTED && permissionDevice == generation) {
      resumePhoneVoice = true; scheduleAutoVoice();
    } else {
      resumePhoneVoice = false;
      showSpeechSetup("尚未授予麥克風權限，不能聆聽指令。請在本頁授權，或開啟 App 權限設定。");
    }
  }

  private void handleSpokenSetting(SpokenSetting setting) {
    final int token = phoneGeneration;
    directionCheck.clear(); cruiseCheck.clear();
    if (!currentSession(token)) { stopPhoneVoice(); return; }
    if (setting == null) {
      replyAndListen(token, UiText.get("설정 이름과 숫자를 다시 말해 주세요.", "Please repeat the setting name and number."));
      return;
    }
    if (setting.position == 0) {
      startSettingAction("setValue", JSONObject.quote(setting.name) + "," + setting.value);
    } else if (phoneSearchId == null) {
      replyAndListen(token, UiText.get("먼저 설정을 찾아 달라고 말해 주세요.", "Search for settings first."));
    } else {
      startSettingAction("setResultValue", JSONObject.quote(phoneSearchId) + "," + setting.position + "," +
        setting.value + "," + JSONObject.quote(UiText.languageCode()));
    }
  }
  private void handleSpokenCruise(SpokenCruise cruise, boolean needsConfirmation) {
    final int token = phoneGeneration;
    directionCheck.clear();
    if (!currentSession(token)) { stopPhoneVoice(); return; }
    if (cruise == null) {
      cruiseCheck.clear();
      replyAndListen(token, UiText.get("속도 명령을 다시 말해 주세요.", "Please repeat the cruise command."));
      return;
    }
    if (cruise.confirmation) {
      if (!cruiseCheck.resolve(cruise, SystemClock.elapsedRealtime())) {
        replyAndListen(token, UiText.get("속도 확인이 일치하지 않거나 만료됐어요.", "Cruise confirmation did not match or expired."));
        return;
      }
    } else {
      cruiseCheck.clear();
      if (needsConfirmation) {
        String prompt = UiText.format("다음 문장을 말해 주세요: %s", "Please repeat: %s", cruise.confirmationPhrase());
        title.setText(prompt);
        welcome.say(prompt, () -> {
          if (currentSession(token)) { cruiseCheck.ask(cruise, SystemClock.elapsedRealtime()); phoneVoice.listen(); }
        });
        return;
      }
    }
    startSettingAction("cruise", JSONObject.quote(cruise.action) + "," + (cruise.value == null ? "null" : cruise.value));
  }
  private void startSettingAction(String method, String arguments) {
    final int token = phoneGeneration;
    directionCheck.clear(); cruiseCheck.clear();
    if (!currentSession(token)) { stopPhoneVoice(); return; }
    String id = ConnectionPolicy.nonce();
    long expires = System.currentTimeMillis() + 5000;
    if ("findSettings".equals(method)) phoneSearchId = null;
    String expression = "typeof window.CarrotLocalVoice?." + method + " !== 'function' ? 'update' : window.CarrotLocalVoice." + method + "(" +
      arguments + "," + JSONObject.quote(id) + "," + expires + ")";
    web.evaluateJavascript(onDevicePage(expression), raw -> {
      if (!currentSession(token)) return;
      if ("\"update\"".equals(raw)) {
        replyAndListen(token, UiText.get("정차 후 당근 기기를 깃풀하고 재시작해 주세요.", "Update and restart the parked Carrot device."));
      } else if ("true".equals(raw)) {
        checkPhoneResult(token, id, null, SystemClock.elapsedRealtime() + 12000);
      } else phoneResult(token, null, "unverified");
    });
  }
  private void handlePhoneCommand(LocalCommand command) {
    final int token = phoneGeneration;
    if (!currentSession(token)) { stopPhoneVoice(); return; }
    cruiseCheck.clear();
    dispatchPhoneCommand(token, directionCheck.resolve(command, SystemClock.elapsedRealtime()));
  }
  private void dispatchPhoneCommand(int token, LocalCommand command) {
    switch (command) {
      case CLARIFY_LEFT: case CLARIFY_RIGHT:
        boolean left = command == LocalCommand.CLARIFY_LEFT;
        String prompt = left ? UiText.get("왼쪽이면 왼쪽 확인이라고 말해 주세요.", "Say confirm left if you mean left.")
                             : UiText.get("오른쪽이면 오른쪽 확인이라고 말해 주세요.", "Say confirm right if you mean right.");
        title.setText(prompt);
        welcome.say(prompt, () -> {
          if (currentSession(token)) { directionCheck.ask(command, SystemClock.elapsedRealtime()); phoneVoice.listen(); }
        });
        break;
      case LEFT: case RIGHT: case BLINKER_SETTINGS:
        String action = command == LocalCommand.LEFT ? "lane_left" : command == LocalCommand.RIGHT ? "lane_right" : "blinker_settings";
        String id = ConnectionPolicy.nonce();
        long expires = System.currentTimeMillis() + 3500;
        long deadline = SystemClock.elapsedRealtime() + 4300;
        web.evaluateJavascript(onDevicePage("window.CarrotLocalVoice.start(" + JSONObject.quote(action) + "," +
          JSONObject.quote(id) + "," + expires + ")"), value -> {
          if (!currentSession(token)) return;
          if ("true".equals(value)) checkPhoneResult(token, id, command, deadline);
          else phoneResult(token, command, "unverified");
        });
        break;
      case QUESTION:
        String handoff = UiText.get("음성비서를 열게요. 질문을 다시 말해 주세요.", "Opening the assistant. Please repeat your question there.");
        title.setText(handoff);
        welcome.say(handoff, () -> { if (currentSession(token)) { stopPhoneVoice(); openAssistant(); } });
        break;
      case STOP: stopPhoneVoice(); title.setText(currentAddress); break;
      default:
        replyAndListen(token, command == LocalCommand.UNCERTAIN
          ? UiText.get("방향을 확실히 알아듣지 못했어요. 요청을 보내지 않았어요.", "Direction uncertain. No request sent.")
          : UiText.get("명령을 알아듣지 못했어요.", "Command not recognized."));
    }
  }
  private void checkPhoneResult(int token, String id, LocalCommand command, long deadline) {
    if (!currentSession(token)) return;
    if (SystemClock.elapsedRealtime() >= deadline) { phoneResult(token, command, "unverified"); return; }
    web.evaluateJavascript(onDevicePage("window.CarrotLocalVoice.result(" + JSONObject.quote(id) + ")"), raw -> {
      if (!currentSession(token)) return;
      if ("\"\"".equals(raw)) { ui.postDelayed(() -> checkPhoneResult(token,id,command,deadline),120); return; }
      String status;
      try { Object v = new org.json.JSONTokener(raw).nextValue(); status = v instanceof String ? (String)v : "unverified"; }
      catch (Exception e) { status = "unverified"; }
      if (command == null) {
        try {
          Object value = new org.json.JSONTokener(raw).nextValue();
          if (value instanceof JSONObject) {
            JSONObject result = (JSONObject)value;
            if ("cruise".equals(result.optString("kind"))) { cruiseResult(token, result); return; }
            String name = result.optString("label");
            switch (result.optString("status")) {
              case "found":
                int count = result.getInt("total");
                phoneSearchId = count > 0 ? id : null;
                replyAndListen(token, count == 0 ? UiText.get("관련 설정을 찾지 못했어요.", "No matching settings.")
                  : UiText.format("%s개 찾았어요. 첫 번째는 %s예요.", "Found %s. First is %s.", count, ("zh-tw".equals(UiText.languageCode()) ? result.optString("firstTw", result.optString("firstEn")) : UiText.get(result.optString("firstKo"), result.optString("firstEn")))));
                return;
              case "applied": replyAndListen(token, UiText.format("%s, %s으로 설정했어요.", "%s set to %s.", name, result.getInt("current"))); return;
              case "range": replyAndListen(token, UiText.format("허용 범위는 %s에서 %s까지예요.", "Allowed range is %s to %s.", result.getInt("min"), result.getInt("max"))); return;
              case "unchanged": replyAndListen(token, UiText.format("%s, 이미 %s이에요.", "%s is already %s.", name, result.getInt("current"))); return;
              case "permission": replyAndListen(token, UiText.get("정차 후 당근웹 도구에서 설정값 조회·변경을 허용해 주세요.", "While parked, allow setting reads and changes in Carrot Web Tools.")); return;
              case "no_result": replyAndListen(token, UiText.get("지금 검색 목록에 그 항목이 없어요.", "That item is not in the current search results.")); return;
              case "unknown": replyAndListen(token, UiText.get("설정 하나를 찾을 수 없어요. 설정 이름을 다시 말해 주세요.", "Please say the name of one setting.")); return;
            }
          }
        } catch (org.json.JSONException ignored) {}
      }
      phoneResult(token, command, status);
    });
  }
  private void cruiseResult(int token, JSONObject result) {
    String state = result.optString("status"), output;
    double speed = result.optDouble("current", Double.NaN);
    if ((state.equals("applied") || state.equals("unchanged")) && !Double.isNaN(speed) && !Double.isInfinite(speed) && speed >= 1 && speed <= 199) {
      String value = speed == Math.rint(speed) ? Long.toString((long)speed) : Double.toString(speed);
      output = UiText.format("설정 속도는 %s km/h입니다.", "Cruise target is %s km/h.", value);
    } else if (state.equals("waiting") || state.equals("running")) {
      output = UiText.get("속도 요청을 접수했지만 적용은 아직 확인되지 않았어요.", "Cruise request received; application is not yet verified.");
    } else if (state.equals("permission")) {
      output = UiText.get("정차 후 당근웹 도구에서 운전 명령을 허용해 주세요.", "While parked, allow driving commands in Carrot Web Tools.");
    } else if (state.equals("duplicate")) {
      output = UiText.get("직전 요청이 있어 다시 보내지 않았어요.", "Recent request. No repeat sent.");
    } else if (state.equals("rejected") || state.equals("cancelled") || state.equals("expired") || state.equals("interrupted")) {
      output = UiText.get("속도 요청이 실행되지 않았어요. 활성화 상태와 차량 조건을 확인하세요.", "Cruise request was not applied. Check active assistance and vehicle conditions.");
    } else output = UiText.get("결과를 확인하지 못했어요.", "Result unavailable.");
    replyAndListen(token, output);
  }
  private void phoneResult(int token, LocalCommand command, String status) {
    String output;
    switch (status) {
      case "opened": output = UiText.get("깜박이 설정을 열었어요.", "Opened the turn signal setting."); break;
      case "waiting": output = command == LocalCommand.LEFT
        ? UiText.get("왼쪽 요청을 접수했어요.", "Left request received.")
        : UiText.get("오른쪽 요청을 접수했어요.", "Right request received."); break;
      case "running": output = UiText.get("차로 변경 중이에요.", "Lane change in progress."); break;
      case "completed": output = UiText.get("차로 변경을 완료했어요.", "Lane change completed."); break;
      case "permission": output = UiText.get("정차 후 당근웹 도구에서 운전 명령을 허용해 주세요.", "While parked, allow driving commands in Carrot Web Tools."); break;
      case "duplicate": output = UiText.get("직전 요청이 있어 다시 보내지 않았어요.", "Recent request. No repeat sent."); break;
      case "rejected": case "expired": case "interrupted": case "cancelled":
        output = UiText.get("차로변경 요청이 종료됐어요.", "The lane change request ended."); break;
      case "unavailable": output = UiText.get("이 기기에서 설정을 찾지 못했어요.", "Setting unavailable on this device."); break;
      default: output = UiText.get("결과를 확인하지 못했어요.", "Result unavailable.");
    }
    replyAndListen(token, output);
  }
  private void replyAndListen(int token, String message) {
    if (!currentSession(token)) return;
    title.setText(message);
    welcome.say(message, () -> { if (currentSession(token)) phoneVoice.listen(); });
  }
  private void beginVoiceAttempt() {
    if (!voiceStarting || !foregroundActivity) return;
    voiceAttempt++;
    ConnectionRecovery check = new ConnectionRecovery(this);
    voiceCheck = check;
    title.setText(UiText.get("당근웹 연결 확인 중", "Checking Carrot Web") + " (" + voiceAttempt + "/3)");
    ui.postDelayed(voiceTimeout, 4000);
    check.checkForVoice(web, "http://" + currentAddress + ":7000", message -> {
      if (voiceCheck == check) finishVoiceCheck(message);
    });
  }
  private void stopVoiceAttempt() {
    ui.removeCallbacks(voiceTimeout);
    if (voiceCheck != null) { voiceCheck.cancel(); voiceCheck = null; }
  }
  private void cancelVoiceCheck() {
    ui.removeCallbacks(retryVoice);
    stopVoiceAttempt();
    if (voiceStarting) title.setText(titleBeforeVoiceCheck);
    voiceStarting = false;
    titleBeforeVoiceCheck = null;
  }
  private void finishVoiceCheck(String message) {
    if (!voiceStarting || voiceCheck == null) return;
    stopVoiceAttempt();
    if (!foregroundActivity || isFinishing()) { cancelVoiceCheck(); return; }
    if (ConnectionRecovery.temporaryVoiceFailure(message) && voiceAttempt < 3) {
      ui.postDelayed(retryVoice, voiceAttempt == 1 ? 600 : 1500);
      return;
    }
    boolean automatic = voiceFromAuto;
    cancelVoiceCheck();
    if (message.isEmpty()) {
      if (automatic) welcome.greet(this::launchVerifiedVoice);
      else launchVerifiedVoice();
    } else if (automatic) {
      android.widget.Toast.makeText(this,message,android.widget.Toast.LENGTH_SHORT).show();
    } else voiceProblem(message);
  }
  private void launchVerifiedVoice() {
    if (!foregroundActivity || isFinishing()) return;
    voiceVerifiedUntil = SystemClock.elapsedRealtime() + 5000;
    openAssistant();
  }
  @Override public void onProvideAssistContent(AssistContent content) {
    super.onProvideAssistContent(content);
    if (SystemClock.elapsedRealtime() >= voiceVerifiedUntil) return;
    // Optional Android assistant context. Share neither credentials nor vehicle or account identifiers.
    content.setStructuredData("{\"@context\":\"https://schema.org\",\"@type\":\"WebPage\","
      + "\"name\":\"CarrotAssist\",\"description\":\"Carrot Web was online and account-linked at voice startup.\"}");
  }
  private void voiceProblem(String message) {
    new AlertDialog.Builder(this).setMessage(message)
      .setNegativeButton(UiText.get("닫기", "Close"), null)
      .setNeutralButton(UiText.get("다시 확인", "Check again"), (d,w) -> invokeAssistant())
      .setPositiveButton(UiText.get("음성비서만 열기", "Open assistant only"), (d,w) -> openAssistant()).show();
  }
  private void openAssistant() {
    if (!foregroundActivity) return;
    try { if (showAssist(new Bundle())) return; } catch (RuntimeException ignored) {}
    new AlertDialog.Builder(this).setTitle(UiText.get("기본 음성비서 설정", "Default voice assistant")).setMessage(UiText.get("Android 기본 디지털 어시스턴트를 선택해 주세요. ChatGPT 또는 Gemini 등 선택한 앱을 호출합니다. 당근 설정 검색·화면 열기는 현재 ChatGPT 연결로 시험했으며, 음성창의 모양은 선택한 앱에 따라 달라집니다.", "Choose your default Android digital assistant. The microphone opens your selected app, such as ChatGPT or Gemini. Carrot setting search and screen navigation have been tested with ChatGPT. The voice window depends on the assistant app."))
      .setNegativeButton(UiText.get("닫기", "Close"),null).setPositiveButton(UiText.get("설정 열기", "Open settings"),(d,w) -> { try { startActivity(new Intent(Settings.ACTION_VOICE_INPUT_SETTINGS)); } catch (Exception e) { notice(UiText.get("휴대폰 설정에서 기본 디지털 어시스턴트를 선택해 주세요.", "Choose the default digital assistant in your phone settings.")); } }).show();
  }
  private void notice(String message) { new AlertDialog.Builder(this).setMessage(message).setPositiveButton(UiText.get("확인", "OK"),null).show(); }
  @Override public boolean dispatchTouchEvent(android.view.MotionEvent event) {
    if (event.getActionMasked() == android.view.MotionEvent.ACTION_DOWN && pageReady && web != null
        && UpdatePolicy.cockpit(getPackageName())) {
      web.requestUnbufferedDispatch(event);
    }
    return super.dispatchTouchEvent(event);
  }
  @Override protected void onResume() {
    super.onResume(); foregroundActivity = true; if (diagnostics!=null) diagnostics.resume(); if (speechSetup!=null) speechSetup.resume(); if (web!=null) web.onResume(); if (updater!=null) updater.resume();
    // A reused projection task can return after Android stopped its discovery.
    // Only restart an interrupted or empty search, never a manual stop or a selection.
    if (checkAfterBackground && resumeDiscovery && !scanning && !choosing && currentAddress == null
        && found.isEmpty() && UpdatePolicy.cockpit(getPackageName())) startSearch();
    cockpitLifecycle("resume"); if (nowPlaying != null) nowPlaying.resume();
    if(web!=null)web.setKeepScreenOn(pageReady && UpdatePolicy.cockpit(getPackageName()));
    if(pageLoadFailed)showDeviceConnectionFailure();
    if (checkAfterBackground && currentAddress!=null && !recovering && !UpdatePolicy.cockpit(getPackageName())) {
      final String address=currentAddress; final int token=generation;
      final DeviceProbe probe=new DeviceProbe(url -> (HttpURLConnection)url.openConnection()); resumeProbe=probe;
      new Thread(() -> {
        boolean valid=probe.verify(address); probe.close();
        ui.post(() -> { boolean current=resumeProbe==probe; if (current) resumeProbe=null;
          if (current && !valid && foregroundActivity && token==generation && address.equals(currentAddress)) startSearch(); });
      },"carrot-resume-probe").start();
    }
    checkAfterBackground=false;
    scheduleAutoVoice();
    ui.removeCallbacks(pollVision); ui.post(pollVision);
  }
  private void cockpitLifecycle(String action) {
    if (UpdatePolicy.cockpit(getPackageName()) && web!=null && currentAddress!=null)
      web.evaluateJavascript(onDevicePage("window.CarrotCockpit?."+action+"()"),null);
  }
  @Override protected void onPause() { if (updater!=null) updater.pause(); cancelDeviceReconnect(); if(web!=null)web.setKeepScreenOn(false); cockpitLifecycle("pause"); foregroundActivity = false; if (diagnostics!=null) diagnostics.pause(); resetVisionHost(); if (phoneVoice!=null) phoneVoice.resetSupport(); if (speechSetup!=null) speechSetup.pause(); stopPhoneVoice(); if(welcome!=null)welcome.cancel(); ui.removeCallbacks(tryAutoVoice); cancelVoiceCheck(); super.onPause(); }
  // A visible secondary display can accept a Live View tap after onPause.
  // Suspend again when it actually leaves the screen.
  @Override protected void onStop() { cockpitLifecycle("pause"); if (nowPlaying != null) nowPlaying.pause(); checkAfterBackground=true; if (scanning) { stopSearch(); resumeDiscovery = found.isEmpty() && !choosing; if (status!=null) status.setText(UiText.get("검색이 중단됐어요. 다시 검색을 눌러 주세요.", "Search paused. Tap Search again.")); } super.onStop(); }
  @Override public void onBackPressed() {
    if (settingsHome != null && settingsHome.back()) return;
    if (visionFullscreen != null) { leaveVisionView(); return; }
    if (UpdatePolicy.cockpit(getPackageName()) && pageReady && web != null && web.getUrl() != null
        && isCurrent(Uri.parse(web.getUrl())) && "/cockpit".equals(Uri.parse(web.getUrl()).getPath())) {
      final WebView currentWeb=web; final String currentUrl=web.getUrl();
      web.evaluateJavascript(onDevicePage("!!window.CarrotCockpit?.back?.()"), handled -> {
        if(web!=currentWeb||!foregroundActivity||!pageReady||!currentUrl.equals(web.getUrl()))return;
        if(!"true".equals(handled))title.performClick();
      });
      return; // Device menu remains available when the cockpit has nothing to close.
    }
    if (visionImmersive) { leaveVisionView(); return; }
    if(pageLoadFailed){startSearch();return;}
    if (web!=null && currentAddress!=null && web.canGoBack()) web.goBack(); else if (currentAddress!=null) startSearch(); else super.onBackPressed();
  }
  @Override protected void onDestroy() { if (navVoice != null) { navVoice.close(); navVoice = null; } if (nowPlaying != null) { nowPlaying.close(); nowPlaying = null; } closeSettings(); finishAudioSelection(null); if (diagnostics!=null) diagnostics.close(); if (speechSetup!=null) speechSetup.close(); if (recovery!=null) recovery.cancel(); stopSearch(); ui.removeCallbacksAndMessages(null); if (updater!=null) updater.close(); if (web!=null) { web.destroy(); web=null; } super.onDestroy(); }
}
