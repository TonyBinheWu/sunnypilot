package me.shind0.carrotweb;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.ValueCallback;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;
import java.text.DateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * All settings as Android screens over the cockpit page. The same view serves the phone, the tablet, the Android box
 * and the screen of Android Auto, so it opens no window and no dialog of its own.
 */
final class SettingsHome extends FrameLayout {
  interface Host {
    /** Runs an expression in the cockpit page of the device. null when there is no page. */
    void page(String expression, ValueCallback<String> answer);
    /** One of find, address, text, diagnostics, update. Only without Android Auto. */
    void app(String action);
    void closed();
  }
  private abstract class Pane {
    final String title; int scroll; ScrollView view;
    Pane(String title) { this.title = title; }
    abstract void build(Rows rows);
    /** Data that changes while the pane is shown. */
    void live() {}
  }
  private static final int WIDE_DP = 720, TEXT_DP = 760, CAR_HEIGHT_DP = 450;
  private static final String[] CURVES = {"SunnyVisionCurve","SunnyMapCurve"};
  private final Handler ui = new Handler(Looper.getMainLooper());
  private final Host host; private final Md md; private final DeviceApi api; private final String address; private final boolean car;
  private final List<Pane> stack = new ArrayList<>();
  private final LinearLayout columns; private final FrameLayout left, right; private final FrameLayout cover;
  private final Map<String,JSONObject> items = new LinkedHashMap<>();
  private JSONObject values = new JSONObject(), catalog;
  private final Set<String> favorites = new HashSet<>();
  private String problem, query = "";
  private boolean loading, closed, wide;
  private TextView snack;

  SettingsHome(Context context, String address, boolean night, boolean car, Host host) {
    super(car ? readable(context) : context); context = getContext(); this.host = host; this.address = address; this.car = car; md = new Md(context,night); api = new DeviceApi(address);
    setBackgroundColor(md.background); setClickable(true);
    columns = new LinearLayout(context); left = new FrameLayout(context); right = new FrameLayout(context); cover = new FrameLayout(context);
    columns.addView(left,new LinearLayout.LayoutParams(0,-1,2)); columns.addView(right,new LinearLayout.LayoutParams(0,-1,3));
    addView(columns,new LayoutParams(-1,-1)); addView(cover,new LayoutParams(-1,-1)); cover.setVisibility(GONE);
    stack.add(new Root()); load();
  }
  /** Cars report a density for the arm's length of a phone. About seven rows on the whole height can be read from the seat. */
  private static Context readable(Context context) {
    android.util.DisplayMetrics screen = context.getResources().getDisplayMetrics();
    int dpi = Math.max(screen.densityDpi,Math.min(screen.widthPixels,screen.heightPixels)*160/CAR_HEIGHT_DP);
    android.content.res.Configuration larger = new android.content.res.Configuration(); larger.densityDpi = dpi;
    Context scaled = context.createConfigurationContext(larger); scaled.setTheme(android.R.style.Theme_Material_NoActionBar);
    return scaled;
  }
  @Override protected void onSizeChanged(int w, int h, int oldW, int oldH) {
    super.onSizeChanged(w,h,oldW,oldH);
    boolean two = !car && w >= md.dp(WIDE_DP);
    if (two != wide || oldW == 0) { wide = two; ui.post(this::arrange); }
  }
  // ---- navigation
  private Pane top() { return stack.get(stack.size()-1); }
  private boolean shown(Pane pane) { return !closed && (top() == pane || wide && stack.get(0) == pane); }
  private void open(Pane pane) { hideKeys(); keep(top()); stack.add(pane); arrange(); }
  private void openFromRoot(Pane pane) { while (stack.size() > 1) stack.remove(stack.size()-1); open(pane); }
  /** true while there was something to close here. */
  boolean back() {
    if (closed) return false;
    if (cover.getVisibility() == VISIBLE) { cover.setVisibility(GONE); cover.removeAllViews(); return true; }
    if (stack.size() > 1) { hideKeys(); stack.remove(stack.size()-1); arrange(); return true; }
    if (!query.isEmpty()) { query = ""; hideKeys(); arrange(); return true; }
    leave(); return true;
  }
  private void leave() { if (closed) return; close(); host.closed(); }
  void close() {
    if (closed) return;
    hideKeys(); closed = true; ui.removeCallbacksAndMessages(null); api.close();
    if (getParent() instanceof ViewGroup) ((ViewGroup)getParent()).removeView(this);
  }
  /** Android Auto reports distances in small and late pieces, too small for a touch to become a drag. So the list moves by itself. */
  void scrollList(float distance) { ScrollView list = top().view; if (list != null && cover.getVisibility() != VISIBLE) list.scrollBy(0,Math.round(distance)); }
  void fling(float velocity) { ScrollView list = top().view; if (list != null && cover.getVisibility() != VISIBLE) list.fling(-Math.round(velocity)); }
  private void keep(Pane pane) { if (pane.view != null) pane.scroll = pane.view.getScrollY(); }
  private void arrange() {
    if (closed || getWidth() == 0) return;
    left.setVisibility(wide ? VISIBLE : GONE);
    if (wide) { put(left,stack.get(0),false); put(right,stack.size() > 1 ? top() : new Hint(),stack.size() > 2); }
    else { left.removeAllViews(); put(right,top(),true); }
  }
  /** Draws a pane again in its place, after its data changed. */
  private void redraw(Pane pane) {
    if (!shown(pane)) return;
    boolean root = wide && pane == stack.get(0);
    put(root ? left : right,pane,root ? false : !wide || stack.size() > 2);
  }
  private void redraw() { if (wide) redraw(stack.get(0)); redraw(top()); }
  private void put(FrameLayout place, Pane pane, boolean backKey) {
    if (pane.view != null && pane.view.getParent() != null) keep(pane);
    place.removeAllViews();
    LinearLayout column = new LinearLayout(getContext()); column.setOrientation(LinearLayout.VERTICAL);
    LinearLayout bar = new LinearLayout(getContext()); bar.setGravity(Gravity.CENTER_VERTICAL); bar.setMinimumHeight(md.dp(72)); bar.setPadding(md.dp(4),md.dp(8),md.dp(16),md.dp(8));
    // The way out sits where Android has it. Android Auto lays its own back button over the upper right corner.
    boolean root = pane == stack.get(0);
    if (backKey || root) bar.addView(md.key(root ? "close" : "back",root ? "關閉設定" : "返回",v -> { if (root) leave(); else back(); }),new LinearLayout.LayoutParams(md.dp(56),md.dp(56)));
    TextView title = md.text(pane.title,24,md.ink); title.setPadding(md.dp(backKey || root ? 4 : 20),0,0,0); title.setMaxLines(2);
    if (android.os.Build.VERSION.SDK_INT >= 28) title.setAccessibilityHeading(true);
    bar.addView(title,new LinearLayout.LayoutParams(0,-2,1));
    column.addView(bar,new LinearLayout.LayoutParams(-1,-2));
    ScrollView scroll = new ScrollView(getContext()); scroll.setFillViewport(true); scroll.setClipToPadding(false);
    LinearLayout list = new Narrow(getContext()); list.setOrientation(LinearLayout.VERTICAL); list.setPadding(md.dp(16),0,md.dp(16),md.dp(32));
    FrameLayout holder = new FrameLayout(getContext()); holder.addView(list,new LayoutParams(-1,-2,Gravity.CENTER_HORIZONTAL));
    scroll.addView(holder,new ViewGroup.LayoutParams(-1,-2)); column.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
    pane.view = scroll;
    Rows rows = new Rows(list); pane.build(rows); rows.finish();
    place.addView(column,new LayoutParams(-1,-1));
    final int y = pane.scroll; if (y > 0) scroll.post(() -> scroll.scrollTo(0,y));
  }
  /** Lines stay readable on a wide screen. */
  private final class Narrow extends LinearLayout {
    Narrow(Context context) { super(context); }
    @Override protected void onMeasure(int w, int h) {
      int most = md.dp(TEXT_DP);
      super.onMeasure(MeasureSpec.getSize(w) > most ? MeasureSpec.makeMeasureSpec(most,MeasureSpec.EXACTLY) : w,h);
    }
  }
  // ---- rows
  private final class Rows {
    final LinearLayout list; final List<View> group = new ArrayList<>();
    Rows(LinearLayout list) { this.list = list; }
    void head(String text) {
      finish(); TextView v = md.strong(text,14,md.primary); v.setPadding(md.dp(16),md.dp(20),md.dp(16),md.dp(8));
      if (android.os.Build.VERSION.SDK_INT >= 28) v.setAccessibilityHeading(true);
      list.addView(v);
    }
    void note(String text) { finish(); TextView v = md.text(text,14,md.soft); v.setLineSpacing(0,1.15f); v.setPadding(md.dp(16),md.dp(10),md.dp(16),md.dp(6)); list.addView(v); }
    void view(View v) { v.setLayoutParams(new LinearLayout.LayoutParams(-1,-2)); group.add(v); list.addView(v); }
    /** Rounds the outer corners of one group of rows. */
    void finish() {
      if (group.isEmpty()) return;
      for (int i=0;i<group.size();i++) {
        View v = group.get(i); float first = i == 0 ? 20 : 4, last = i == group.size()-1 ? 20 : 4;
        boolean chosen = Boolean.TRUE.equals(v.getTag());
        v.setBackground(v.isClickable() ? md.touch(chosen ? md.tonal : md.surface,first,last) : md.shape(md.surface,first,last));
        LinearLayout.LayoutParams p = (LinearLayout.LayoutParams)v.getLayoutParams(); p.topMargin = i == 0 ? md.dp(list.getChildCount() == group.size() ? 4 : 0) : md.dp(2); p.bottomMargin = i == group.size()-1 ? md.dp(8) : 0;
      }
      group.clear();
    }
    LinearLayout row(String icon, String title, String detail, View end, Runnable run) {
      LinearLayout row = new LinearLayout(getContext()); row.setGravity(Gravity.CENTER_VERTICAL); row.setMinimumHeight(md.dp(64)); row.setPadding(md.dp(16),md.dp(12),md.dp(16),md.dp(12));
      if (icon != null) {
        View picture = md.image(icon,md.onTonal,40); picture.setBackground(md.shape(md.tonal,20,20));
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(md.dp(40),md.dp(40)); p.rightMargin = md.dp(16); row.addView(picture,p);
      }
      LinearLayout words = new LinearLayout(getContext()); words.setOrientation(LinearLayout.VERTICAL);
      words.addView(md.text(title,17,md.ink));
      if (detail != null && !detail.isEmpty()) { TextView v = md.text(detail,14,md.soft); v.setMaxLines(3); v.setEllipsize(android.text.TextUtils.TruncateAt.END); v.setPadding(0,md.dp(2),0,0); words.addView(v); }
      row.addView(words,new LinearLayout.LayoutParams(0,-2,1));
      if (end != null) { LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-2,-2); p.leftMargin = md.dp(16); row.addView(end,p); }
      if (run != null) { row.setFocusable(true); row.setOnClickListener(v -> run.run()); }
      view(row); return row;
    }
    LinearLayout link(String icon, String title, String detail, Runnable run) { return row(icon,title,detail,icon == null ? md.image("next",md.soft,24) : null,run); }
    /** change gets the wanted state. It shows the new state itself, or the old one again. */
    void toggle(String title, String detail, boolean on, boolean usable, java.util.function.Consumer<Md.Mark> change) {
      Md.Mark mark = new Md.Mark(md,false,on); mark.usable(usable);
      LinearLayout row = row(null,title,detail,mark,() -> change.accept(mark)); speak(row,mark,"android.widget.Switch"); row.setEnabled(usable);
    }
    void option(String title, String detail, boolean on, boolean usable, Runnable run) {
      Md.Mark mark = new Md.Mark(md,true,on); mark.usable(usable);
      LinearLayout row = row(null,title,detail,mark,run); speak(row,mark,"android.widget.RadioButton"); row.setEnabled(usable);
    }
    private void speak(View row, Md.Mark mark, String kind) {
      row.setAccessibilityDelegate(new AccessibilityDelegate() {
        @Override public void onInitializeAccessibilityNodeInfo(View v, AccessibilityNodeInfo node) {
          super.onInitializeAccessibilityNodeInfo(v,node); node.setClassName(kind); node.setCheckable(true); node.setChecked(mark.on());
        }
      });
    }
    void keys(Button... buttons) {
      finish(); LinearLayout row = new LinearLayout(getContext()); row.setPadding(0,md.dp(8),0,md.dp(8));
      for (Button b : buttons) { LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-2,-2); p.rightMargin = md.dp(8); row.addView(b,p); }
      list.addView(row);
    }
  }
  // ---- messages over the panes
  private void say(String text) {
    if (closed) return;
    if (snack != null) removeView(snack);
    snack = md.text(text,15,md.onInverse); snack.setBackground(md.shape(md.inverse,8,8)); snack.setPadding(md.dp(20),md.dp(14),md.dp(20),md.dp(14));
    snack.setAccessibilityLiveRegion(ACCESSIBILITY_LIVE_REGION_POLITE); snack.setMaxWidth(md.dp(560));
    LayoutParams p = new LayoutParams(-2,-2,Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL); p.setMargins(md.dp(16),0,md.dp(16),md.dp(20)); addView(snack,p);
    final TextView mine = snack; ui.postDelayed(() -> { if (snack == mine) { removeView(mine); snack = null; } },4000);
  }
  private void ask(String title, String text, String yes, Runnable run) {
    hideKeys(); cover.removeAllViews(); cover.setBackgroundColor(0x99000000); cover.setOnClickListener(v -> back());
    LinearLayout card = new LinearLayout(getContext()); card.setOrientation(LinearLayout.VERTICAL); card.setBackground(md.shape(md.surface,28,28)); card.setPadding(md.dp(24),md.dp(24),md.dp(16),md.dp(16)); card.setClickable(true);
    card.addView(md.text(title,22,md.ink));
    TextView words = md.text(text,15,md.soft); words.setLineSpacing(0,1.15f); words.setPadding(0,md.dp(14),md.dp(8),md.dp(20)); card.addView(words);
    LinearLayout keys = new LinearLayout(getContext()); keys.setGravity(Gravity.END);
    keys.addView(md.button("取消",0,v -> back())); keys.addView(md.button(yes,0,v -> { back(); run.run(); })); card.addView(keys);
    int width = Math.min(md.dp(420),getWidth()-md.dp(48));
    cover.addView(card,new LayoutParams(width,-2,Gravity.CENTER)); cover.setVisibility(VISIBLE);
  }
  /** Only while the car stands in P. The device refuses some of these by itself, but not all. */
  private void parked(Runnable run) {
    host.page("window.CarrotCockpit?.updateAllowed?.()",answer -> {
      if (closed) return;
      if ("\"yes\"".equals(answer)) run.run(); else say("請先停妥並排入 P 檔");
    });
  }
  private void hideKeys() {
    if (closed) return;
    View focus = findFocus(); InputMethodManager keys = (InputMethodManager)getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
    if (focus instanceof EditText && keys != null) { keys.hideSoftInputFromWindow(focus.getWindowToken(),0); focus.clearFocus(); }
  }
  // ---- the device's settings
  private void load() {
    if (loading) return;
    loading = true; problem = null;
    api.get("/api/settings/snapshot",(value,failure) -> {
      loading = false; problem = failure;
      if (failure == null) try {
        catalog = value.getJSONObject("settings"); values = value.getJSONObject("values"); items.clear(); favorites.clear();
        JSONObject groups = catalog.getJSONObject("items_by_group");
        for (java.util.Iterator<String> names = groups.keys(); names.hasNext();) for (JSONObject item : objects(groups.optJSONArray(names.next()))) items.put(item.optString("name"),item);
        JSONArray stars = value.optJSONArray("favorites"); if (stars != null) for (int i=0;i<stars.length();i++) favorites.add(stars.optString(i));
      } catch (JSONException damaged) { problem = "車機設定無法讀取，請更新車機"; }
      redraw();
    });
  }
  private static List<JSONObject> objects(JSONArray array) {
    List<JSONObject> list = new ArrayList<>();
    if (array != null) for (int i=0;i<array.length();i++) { JSONObject v = array.optJSONObject(i); if (v != null) list.add(v); }
    return list;
  }
  private static String words(JSONObject v, String t, String c, String e, String k) { return SettingRules.words(v.optString(t),v.optString(c),v.optString(e),v.optString(k)); }
  private static String label(JSONObject v) { return words(v,"zh-tw","zh","en","ko"); }
  private static String title(JSONObject item) { return SettingRules.title(words(item,"ttitle","ctitle","etitle","title")); }
  private static String about(JSONObject item) { return words(item,"tdescr","cdescr","edescr","descr"); }
  private static JSONArray options(JSONObject item) {
    JSONObject all = item.optJSONObject("options"); if (all == null) return null;
    for (String language : new String[]{"zh-tw","zh","en","ko"}) if (all.optJSONArray(language) != null) return all.optJSONArray(language);
    return null;
  }
  private static SettingRules.Kind kind(JSONObject item) {
    JSONArray options = options(item);
    return SettingRules.kind(item.optString("control"),options == null ? 0 : options.length(),item.optDouble("min"),item.optDouble("max"));
  }
  private double value(JSONObject item) { return values.optDouble(item.optString("name"),item.optDouble("default",0)); }
  private String shown(JSONObject item, double value) {
    if (value == 0 && item.optJSONObject("zero_label") != null) return label(item.optJSONObject("zero_label"));
    JSONArray options = options(item); int at = (int)Math.round(value-item.optDouble("min",0));
    if (options != null && at >= 0 && at < options.length()) return options.optString(at);
    if (kind(item) == SettingRules.Kind.SWITCH) return value != 0 ? "開啟" : "關閉";
    return SettingRules.number(value)+SettingRules.unit(item.optString("display_unit",null));
  }
  private interface Saved { void done(boolean ok); }
  /** Writes one value and reads it back. Only what the device reports is shown. */
  private void write(String name, Object value, Saved saved) {
    JSONObject body = new JSONObject();
    try { body.put("name",name).put("value",value).put("source","cockpit"); } catch (JSONException impossible) { return; }
    api.post("/api/param_set",body,(answer,failure) -> api.get("/api/params_bulk?names="+name,(read,lost) -> {
      Object now = read == null || read.optJSONObject("values") == null ? null : read.optJSONObject("values").opt(name);
      if (now != null) try { values.put(name,now); } catch (JSONException ignored) { /* a plain value */ }
      boolean ok = failure == null && now != null && (value instanceof Number ? Math.abs(values.optDouble(name,Double.NaN)-((Number)value).doubleValue()) < 1e-6 : value.equals(String.valueOf(now)));
      if (!ok) say(lost != null ? lost : "車機沒有確認，請重試");
      saved.done(ok);
    }));
  }
  private static Object plain(double value) { return value == Math.rint(value) ? (Object)(long)value : (Object)value; }
  private void flip(JSONObject item, Md.Mark mark) {
    String name = item.optString("name"); boolean wanted = !mark.on(); mark.set(wanted); mark.usable(false);
    write(name,wanted ? 1 : 0,ok -> { mark.usable(true); mark.set(values.optDouble(name,0) != 0); });
  }
  private static String brief(String text) { String line = text.trim().split("\n",2)[0]; return line.length() > 110 ? line.substring(0,110)+"…" : line; }
  private void setting(Rows rows, JSONObject item) {
    String risk = "high".equals(item.optString("risk")) ? "注意　" : "";
    boolean nested = false; for (JSONObject other : items.values()) if (item.optString("name").equals(other.optString("detail_parent"))) nested = true;
    if (kind(item) == SettingRules.Kind.SWITCH && !nested && about(item).length() <= 60)
      rows.toggle(title(item),risk+brief(about(item)),value(item) != 0,true,mark -> flip(item,mark));
    else rows.link(null,title(item),risk+("SoundLanguageSetting".equals(item.optString("name")) ? language(values.optString("SoundLanguageSetting")) : shown(item,value(item))),() -> open(new Detail(item)));
  }
  private static final String[][] LANGUAGES = {{"auto","自動"},{"en","English"},{"ko","한국어"},{"zh-CHS","中文"}};
  private static String language(String code) { for (String[] row : LANGUAGES) if (row[0].equalsIgnoreCase(code)) return row[1]; return code; }

  private void state(Rows rows) {
    if (loading) rows.note("正在讀取車機設定…");
    else if (problem != null) { rows.note(problem); rows.keys(md.button("重試",1,v -> { load(); redraw(); })); }
  }
  private final class Hint extends Pane {
    Hint() { super(""); }
    @Override void build(Rows rows) { TextView v = md.text("從左邊選擇設定",16,md.soft); v.setGravity(Gravity.CENTER); v.setPadding(0,md.dp(120),0,0); rows.list.addView(v); }
  }
  // ---- the first screen
  private final class Root extends Pane {
    private EditText field; private LinearLayout found;
    Root() { super("設定"); }
    @Override void build(Rows rows) {
      if (!car) search(rows);
      found = new LinearLayout(getContext()); found.setOrientation(LinearLayout.VERTICAL); rows.list.addView(found); fill();
    }
    private void search(Rows rows) {
      LinearLayout box = new LinearLayout(getContext()); box.setGravity(Gravity.CENTER_VERTICAL); box.setBackground(md.shape(md.surface,28,28)); box.setPadding(md.dp(8),0,md.dp(4),0);
      box.addView(md.image("search",md.soft,40));
      field = new EditText(getContext()); field.setSingleLine(true); field.setHint("搜尋設定"); field.setTextSize(16); field.setTextColor(md.ink); field.setHintTextColor(md.soft); field.setBackground(null);
      field.setInputType(InputType.TYPE_CLASS_TEXT); field.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_SEARCH|android.view.inputmethod.EditorInfo.IME_FLAG_NO_EXTRACT_UI); field.setText(query);
      field.addTextChangedListener(new TextWatcher() {
        @Override public void beforeTextChanged(CharSequence s, int a, int b, int c) {}
        @Override public void onTextChanged(CharSequence s, int a, int b, int c) {}
        @Override public void afterTextChanged(Editable s) { query = s.toString().trim(); box.getChildAt(2).setVisibility(query.isEmpty() ? INVISIBLE : VISIBLE); fill(); }
      });
      field.setOnEditorActionListener((v,action,event) -> { hideKeys(); return true; });
      box.addView(field,new LinearLayout.LayoutParams(0,md.dp(56),1));
      View clear = md.key("close","清除搜尋",v -> field.setText("")); clear.setVisibility(query.isEmpty() ? INVISIBLE : VISIBLE); box.addView(clear);
      LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1,-2); p.bottomMargin = md.dp(12); rows.list.addView(box,p);
    }
    private void fill() {
      found.removeAllViews(); Rows rows = new Rows(found);
      if (!query.isEmpty()) { results(rows); rows.finish(); return; }
      rows.link("map","離線地圖與彎道減速","SCC-V、SCC-M、地圖與導航資料",() -> openFromRoot(new Maps()));
      rows.link("cards","座艙畫面","版面、首頁卡片、語音、實況與單位",() -> openFromRoot(new Cockpit()));
      rows.link("screen","車機螢幕","駕駛畫面與日夜配色",() -> openFromRoot(new Screen()));
      rows.link("model","駕駛模型","小模型、大模型與優先順序",() -> openFromRoot(new Models()));
      rows.finish(); state(rows);
      if (catalog != null) {
        rows.head("駕駛與車輛");
        if (!favorites.isEmpty()) rows.link("star","最愛",favorites.size()+" 項設定",() -> openFromRoot(new Favorites()));
        JSONArray categories = catalog.optJSONArray("categories");
        for (JSONObject category : objects(categories)) {
          StringBuilder inside = new StringBuilder();
          for (JSONObject group : objects(category.optJSONArray("groups"))) inside.append(inside.length() == 0 ? "" : "、").append(label(group));
          String id = category.optString("id");
          rows.link("DRIVING".equals(id) ? "drive" : "VEHICLE".equals(id) ? "car" : "DISPLAY".equals(id) ? "eye" : "SYSTEM".equals(id) ? "system" : "tune",label(category),inside.toString(),() -> openFromRoot(new Category(category)));
        }
      }
      rows.head("裝置");
      rows.link("update","車機維護","軟體更新、重新啟動與校正",() -> openFromRoot(new Device()));
      if (!car) rows.link("tune","App 與連線","選擇車機、文字大小、診斷與 App 更新",() -> openFromRoot(new App()));
      rows.finish();
    }
    private void results(Rows rows) {
      String wanted = query.toLowerCase(Locale.ROOT); int count = 0;
      for (JSONObject item : items.values()) {
        String all = (item.optString("name")+" "+about(item)+" "+item.optString("ttitle")+" "+item.optString("etitle")+" "+item.optString("title")).toLowerCase(Locale.ROOT);
        if (!all.contains(wanted)) continue;
        if (++count > 40) break;
        setting(rows,item);
      }
      if (count == 0) rows.note(catalog == null ? "車機設定還沒讀到" : "找不到符合的設定");
    }
  }
  private final class Favorites extends Pane {
    Favorites() { super("最愛"); }
    @Override void build(Rows rows) { for (String name : favorites) if (items.get(name) != null) setting(rows,items.get(name)); }
  }
  private final class Category extends Pane {
    private final JSONObject category;
    Category(JSONObject category) { super(label(category)); this.category = category; }
    @Override void build(Rows rows) {
      for (JSONObject group : objects(category.optJSONArray("groups"))) if (group.optInt("count") > 0) rows.link(null,label(group),group.optInt("count")+" 項設定",() -> open(new Group(group)));
    }
  }
  private final class Group extends Pane {
    private final JSONObject group;
    Group(JSONObject group) { super(label(group)); this.group = group; }
    @Override void build(Rows rows) {
      for (JSONObject section : objects(group.optJSONArray("sections"))) {
        boolean headed = false; JSONArray names = section.optJSONArray("items");
        for (int i=0;names != null && i<names.length();i++) {
          JSONObject item = items.get(names.optString(i));
          if (item == null || item.optBoolean("search_only") || !item.optString("detail_parent").isEmpty()) continue;
          if (!headed && !label(section).isEmpty()) rows.head(label(section)); headed = true;
          setting(rows,item);
        }
      }
    }
  }
  /** One setting with its explanation, all its choices and the settings that belong to it. */
  private final class Detail extends Pane {
    private final JSONObject item; private final String name; private boolean busy;
    Detail(JSONObject item) { super(title(item)); this.item = item; name = item.optString("name"); }
    @Override void build(Rows rows) {
      double now = value(item), min = item.optDouble("min",0), max = item.optDouble("max",0); JSONArray options = options(item);
      if ("SoundLanguageSetting".equals(name)) {
        for (String[] row : LANGUAGES) rows.option(row[1],null,row[0].equalsIgnoreCase(values.optString(name)),!busy,() -> save(row[0]));
      } else if (kind(item) == SettingRules.Kind.SWITCH) rows.toggle(now != 0 ? "開啟" : "關閉",null,now != 0,!busy,mark -> save(mark.on() ? 0 : 1));
      else if (options != null) for (int i=0;i<=(int)Math.round(max-min);i++) {
        double value = min+i; rows.option(i < options.length() ? options.optString(i) : SettingRules.number(value),value == item.optDouble("default") ? "預設" : null,value == now,!busy,() -> save(plain(value)));
      } else number(rows,now,min,max);
      if ("high".equals(item.optString("risk"))) rows.note("注意：這項設定會直接影響駕駛行為，請先看完說明，停車後再調整。");
      if (!about(item).isEmpty()) rows.note(about(item));
      boolean first = true;
      for (JSONObject other : items.values()) if (name.equals(other.optString("detail_parent"))) { if (first) rows.head("相關設定"); first = false; setting(rows,other); }
      rows.finish(); TextView id = md.text(name,12,md.soft); id.setPadding(md.dp(16),md.dp(16),md.dp(16),0); id.setTextIsSelectable(!car); rows.list.addView(id);
    }
    private void number(Rows rows, double now, double min, double max) {
      double unit = item.optDouble("unit",1); if (!(unit > 0)) unit = 1; double large = SettingRules.largeStep(min,max,unit), step = unit;
      LinearLayout card = new LinearLayout(getContext()); card.setOrientation(LinearLayout.VERTICAL); card.setPadding(md.dp(16),md.dp(20),md.dp(16),md.dp(16));
      TextView big = md.text(shown(item,now),40,md.ink); big.setGravity(Gravity.CENTER); big.setAccessibilityLiveRegion(ACCESSIBILITY_LIVE_REGION_POLITE); card.addView(big,new LinearLayout.LayoutParams(-1,-2));
      SeekBar slider = new SeekBar(getContext()); int steps = (int)Math.max(1,Math.min(100000,Math.round((max-min)/step)));
      slider.setMax(steps); slider.setProgress((int)Math.round((now-min)/step)); slider.setProgressTintList(android.content.res.ColorStateList.valueOf(md.primary)); slider.setThumbTintList(android.content.res.ColorStateList.valueOf(md.primary));
      slider.setContentDescription(title); slider.setMinimumHeight(md.dp(48)); slider.setEnabled(!busy);
      slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
        double wanted = now;
        @Override public void onProgressChanged(SeekBar bar, int progress, boolean mine) {
          if (!mine) return;
          wanted = SettingRules.normalize(min+progress*step,now,min,max,item.optDouble("nonzero_min",0)); big.setText(shown(item,wanted));
        }
        @Override public void onStartTrackingTouch(SeekBar bar) { bar.getParent().requestDisallowInterceptTouchEvent(true); }
        // Written once, when the finger is lifted
        @Override public void onStopTrackingTouch(SeekBar bar) { if (wanted != now) save(plain(wanted)); }
      });
      card.addView(slider,new LinearLayout.LayoutParams(-1,md.dp(56)));
      LinearLayout keys = new LinearLayout(getContext()); keys.setGravity(Gravity.CENTER);
      double[] all = large > 0 ? new double[]{-large,-step,step,large} : new double[]{-step,step};
      for (double part : all) {
        double next = SettingRules.normalize(now+part,now,min,max,item.optDouble("nonzero_min",0));
        Button b = md.button((part > 0 ? "＋" : "−")+SettingRules.number(Math.abs(part)),1,v -> save(plain(next))); b.setEnabled(!busy && next != now); b.setPadding(0,0,0,0);
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(0,md.dp(56),1); p.setMargins(md.dp(4),0,md.dp(4),0); keys.addView(b,p);
      }
      card.addView(keys,new LinearLayout.LayoutParams(-1,-2)); rows.view(card);
      double normal = item.optDouble("default",now);
      rows.row(null,"恢復預設值","預設 "+shown(item,normal)+"　範圍 "+shown(item,min)+" 至 "+shown(item,max),null,normal == now || busy ? null : () -> save(plain(normal)));
    }
    private void save(Object value) { if (busy) return; busy = true; write(name,value,ok -> { busy = false; redraw(this); if (wide) redraw(stack.get(0)); }); }
  }
  // ---- offline map, and the curves only the small model needs
  private final class Maps extends Pane {
    private JSONObject map, data, curves; private String lost;
    private final Runnable again = this::live;
    Maps() { super("離線地圖與彎道減速"); read(); }
    private void read() {
      api.get("/api/params_bulk?names="+CURVES[0]+","+CURVES[1],(value,failure) -> { lost = failure; if (failure == null) curves = value.optJSONObject("values"); redraw(this); });
      live();
    }
    @Override void live() {
      ui.removeCallbacks(again);
      api.get("/api/navigation/offline",(value,failure) -> { if (value != null) map = value;
        api.get("/api/navigation/data",(other,otherFailure) -> { if (other != null) data = other; redraw(this); if (busy(map) || busy(data)) ui.postDelayed(again,1500); }); });
    }
    private boolean busy(JSONObject v) { return v != null && ("downloading".equals(v.optString("stage")) || "verifying".equals(v.optString("stage"))); }
    private void curve(Rows rows, String name, String title, String text) {
      rows.toggle(title,text,curves != null && curves.optDouble(name,0) != 0,curves != null,mark -> {
        boolean wanted = !mark.on(); mark.set(wanted); mark.usable(false);
        write(name,wanted ? 1 : 0,ok -> { try { curves.put(name,values.opt(name)); } catch (JSONException ignored) { /* a plain value */ } mark.usable(true); mark.set(curves.optDouble(name,0) != 0); });
      });
    }
    private String size(long bytes) { return String.format(Locale.ROOT,"%.0f MB",bytes/1048576d); }
    private String stage(JSONObject v, String ready) {
      if (v == null) return "正在讀取…";
      switch (v.optString("stage")) {
        case "downloading": return "下載中 "+size(v.optLong("received"))+(v.optLong("total") > 0 ? " / "+size(v.optLong("total")) : "");
        case "verifying": return "正在檢查檔案…";
        case "invalid": return "檔案損壞，請重新下載";
        case "unavailable": return "地圖伺服器暫時不提供下載，稍後會自動再試";
        case "space": return "車機儲存空間不足";
        case "failed": return "下載失敗，請重試";
        default: return ready;
      }
    }
    @Override void build(Rows rows) {
      if (lost != null) { rows.note(lost); rows.keys(md.button("重試",1,v -> read())); }
      rows.head("小模型彎道減速");
      curve(rows,CURVES[0],"SCC-V 視覺彎道減速","依車機小模型看到的彎道提前減速");
      curve(rows,CURVES[1],"SCC-M 地圖彎道減速","依導航路線或離線地圖的彎道提前減速，沒有路線也能用");
      rows.note("只在車機內建的小模型駕駛時作用，外接 GPU 的大模型不使用。下次行程生效。");
      rows.head("離線地圖");
      JSONObject installed = map == null ? null : map.optJSONObject("installed");
      String date = ""; if (installed != null && installed.optLong("installedAt") > 0) date = "　"+DateFormat.getDateInstance().format(new Date(installed.optLong("installedAt")));
      rows.row(null,"目前的地圖",stage(map,installed == null ? "尚未下載" : country(installed.optString("country","taiwan"))+"　"+size(installed.optLong("bytes"))+date),null,null);
      if (busy(map)) rows.row(null,"取消下載",null,null,() -> api.delete("/api/navigation/offline/download",(v,f) -> live()));
      else rows.link(null,"下載或更換地圖","選擇國家，下載到車機",() -> open(new Countries(map)));
      rows.head("導航資料");
      String built = data == null ? "" : data.optString("built",""); if ("null".equals(built)) built = "";
      rows.row(null,"臺灣道路與地址",stage(data,data != null && data.optBoolean("ready") ? "已就緒　"+size(data.optLong("bytes"))+(built.isEmpty() ? "" : "　"+built.split("T")[0]) : "尚未下載，約 200 MB"),null,null);
      if (busy(data)) rows.row(null,"取消下載",null,null,() -> api.delete("/api/navigation/data",(v,f) -> live()));
      else rows.row(null,data != null && data.optBoolean("ready") ? "更新導航資料" : "下載導航資料","搜尋與規劃路線不需要網路",null,data == null ? null : () -> api.post("/api/navigation/data",null,(v,f) -> { if (f != null) say(f); live(); }));
      rows.note("停車並連上 Wi-Fi 時，車機也會自動下載與更新。");
    }
  }
  private static String country(String id) {
    switch (id) { case "taiwan": return "臺灣"; case "south-korea": return "韓國"; case "andorra": return "安道爾"; case "luxembourg": return "盧森堡"; default: return id; }
  }
  private final class Countries extends Pane {
    private final JSONObject map;
    Countries(JSONObject map) { super("選擇地圖"); this.map = map; }
    @Override void build(Rows rows) {
      JSONArray all = map == null ? null : map.optJSONArray("countries"); JSONObject installed = map == null ? null : map.optJSONObject("installed");
      if (all == null) { rows.note("還沒讀到車機的地圖清單"); return; }
      for (int i=0;i<all.length();i++) {
        String id = all.optString(i);
        rows.option(country(id),null,installed != null && id.equals(installed.optString("country")),true,() -> {
          JSONObject body = new JSONObject(); try { body.put("country",id); } catch (JSONException impossible) { return; }
          api.post("/api/navigation/offline",body,(v,f) -> { if (f != null) { say(f); return; } if (top() == this) back(); if (top() instanceof Maps) top().live(); });
        });
      }
      rows.note("點選後開始下載，已下載過的地圖會直接切換。");
    }
  }
  // ---- the cockpit page keeps these choices, for this screen or for the driver
  private final class Cockpit extends Pane {
    private JSONArray rowsOfPage; private boolean asked;
    Cockpit() { super("座艙畫面"); read(); }
    void read() {
      host.page("JSON.stringify(window.CarrotCockpit?.choices?.()??null)",answer -> {
        if (closed) return;
        asked = true;
        try { Object text = answer == null ? null : new org.json.JSONTokener(answer).nextValue(); rowsOfPage = text instanceof String ? new JSONArray((String)text) : null; } catch (JSONException old) { rowsOfPage = null; }
        redraw(this); if (top() instanceof PageChoice) redraw(top());
      });
    }
    JSONObject find(String id) { for (JSONObject row : objects(rowsOfPage)) if (id.equals(row.optString("id"))) return row; return null; }
    void press(String id, String value) {
      host.page("window.CarrotCockpit.choose("+JSONObject.quote(id)+","+JSONObject.quote(value)+")",answer -> { if (closed) return; if (!"true".equals(answer)) say("座艙頁面沒有回應"); read(); ui.postDelayed(this::read,1200); });
    }
    private void page(String view) { host.page("window.CarrotCockpit.show("+JSONObject.quote(view)+")",answer -> { if ("true".equals(answer)) leave(); else if (!closed) say("現在無法開啟，請停妥後再試"); }); }
    @Override void build(Rows rows) {
      if (rowsOfPage == null) { rows.note(asked ? "請先更新並重新啟動車機，再從這裡調整座艙畫面。" : "正在讀取…"); return; }
      for (JSONObject row : objects(rowsOfPage)) {
        String id = row.optString("id"); List<JSONObject> all = objects(row.optJSONArray("options")); StringBuilder chosen = new StringBuilder(); String on = null;
        for (JSONObject o : all) if (o.optBoolean("on")) { chosen.append(chosen.length() == 0 ? "" : "、").append(o.optString("label").replaceFirst("^\\d\u3000","")); on = o.optString("value"); }
        if (!row.optString("head").isEmpty()) rows.head(row.optString("head"));
        if (all.size() == 2 && "on".equals(all.get(0).optString("value")) && "off".equals(all.get(1).optString("value"))) {
          rows.toggle(row.optString("title"),row.optString("note"),"on".equals(on),true,mark -> { boolean wanted = !mark.on(); mark.set(wanted); press(id,wanted ? "on" : "off"); });
        } else rows.link(null,row.optString("title"),chosen.length() == 0 ? row.optString("note") : chosen.toString(),() -> open(new PageChoice(this,id,row.optString("title"))));
      }
      rows.head("在畫面上操作");
      rows.link(null,"編輯卡片位置","停妥後，在地圖上拖曳卡片",() -> page("edit"));
      rows.link(null,"駕駛與版面","每位駕駛有自己的版面",() -> page("cab"));
      rows.link(null,"車輛設定檔","換車時套用另一組設定",() -> page("vehicles"));
      rows.link(null,"車況","油量或電量、胎壓、電瓶與里程",() -> page("car"));
      rows.link(null,"舊版座艙","Live View、車燈環視與駐車模型",() -> page("classic"));
    }
  }
  private final class PageChoice extends Pane {
    private final Cockpit from; private final String id;
    PageChoice(Cockpit from, String id, String title) { super(title); this.from = from; this.id = id; }
    @Override void build(Rows rows) {
      JSONObject row = from.find(id); if (row == null) return;
      boolean many = row.optBoolean("many");
      for (JSONObject o : objects(row.optJSONArray("options"))) {
        Runnable press = () -> from.press(id,o.optString("value"));
        if (many) rows.toggle(o.optString("label"),null,o.optBoolean("on"),!o.optBoolean("disabled"),mark -> press.run());
        else rows.option(o.optString("label"),null,o.optBoolean("on"),!o.optBoolean("disabled"),press);
      }
      if (!row.optString("note").isEmpty()) rows.note(row.optString("note"));
      if ("dockChoice".equals(id)) rows.note("方向燈按鈕只支援部分現代／起亞。按下去等同撥方向燈，可能開始變道。");
    }
  }
  // ---- what the device itself shows
  private final class Screen extends Pane {
    private final String[] names = {"DrivingSceneView","DeviceSceneLight"}; private JSONObject now; private String lost;
    Screen() { super("車機螢幕"); read(); }
    private void read() { api.get("/api/params_bulk?names="+names[0]+","+names[1],(value,failure) -> { lost = failure; if (failure == null) now = value.optJSONObject("values"); redraw(this); }); }
    private void choices(Rows rows, String name, String... labels) {
      for (int i=0;i<labels.length;i++) { int value = i; rows.option(labels[i],null,now != null && now.optInt(name,-9) == value,now != null,() -> write(name,value,ok -> { try { now.put(name,values.opt(name)); } catch (JSONException ignored) { /* a plain value */ } redraw(this); })); }
    }
    @Override void build(Rows rows) {
      if (lost != null) { rows.note(lost); rows.keys(md.button("重試",1,v -> read())); }
      rows.head("駕駛畫面"); choices(rows,names[0],"動態 3D","攝影機","模型感知","實景 3D");
      rows.head("日夜配色"); choices(rows,names[1],"自動","白天","夜晚");
      rows.note("車機會在幾秒內更新。自動會依車外亮度切換。");
      rows.link(null,"即時畫面與圖示大小","在座艙畫面上查看車機螢幕",() -> host.page("window.CarrotCockpit?.show?.('device')",answer -> { if ("true".equals(answer)) leave(); else if (!closed) say("請先更新車機"); }));
    }
  }
  // ---- driving models
  private final class Models extends Pane {
    private JSONObject state; private List<JSONObject> models = new ArrayList<>(); private String lost; private final Runnable again = this::live;
    Models() { super("駕駛模型"); api.get("/api/driving-models/catalog",(value,failure) -> { if (failure != null) lost = failure; else models = objects(value.optJSONArray("models")); live(); }); }
    @Override void live() {
      ui.removeCallbacks(again);
      api.get("/api/egpu/model",(value,failure) -> {
        JSONObject library = value == null ? null : value.optJSONObject("library");
        if (library != null) { state = library.optJSONObject("selector"); lost = null; } else lost = failure == null ? "請先更新車機" : failure;
        redraw(this); if (top() instanceof ModelList) redraw(top()); if (preparing()) ui.postDelayed(again,2000);
      });
    }
    private JSONObject job() { return state == null ? null : state.optJSONObject("job"); }
    boolean preparing() { return job() != null && "preparing".equals(job().optString("state")); }
    boolean usable() { return state != null && state.optBoolean("offroad") && !preparing(); }
    private String name(String id) { for (JSONObject m : models) if (id.equals(m.optString("id"))) return m.optString("name"); return id == null || id.isEmpty() || "null".equals(id) ? "未選擇" : id; }
    private String next(String field) { JSONObject v = state == null ? null : state.optJSONObject("next"); return v == null ? "" : v.optString(field); }
    void choose(String field, String id) {
      JSONObject body = new JSONObject(); try { body.put("field",field).put("value",id); } catch (JSONException impossible) { return; }
      api.post("/api/driving-models/selection",body,(value,failure) -> { if (failure != null) say(value != null && value.has("park_block") ? "請停妥熄火，並確認大模型裝置已連接" : "車機沒有接受："+failure); live(); });
    }
    @Override void build(Rows rows) {
      if (state == null) { rows.note(lost == null ? "正在讀取…" : lost); if (lost != null) rows.keys(md.button("重試",1,v -> live())); return; }
      if (!state.optBoolean("offroad")) rows.note("熄火後才能更換模型。");
      JSONObject job = job();
      if (preparing()) { JSONObject p = job.optJSONObject("progress"); long all = p == null ? 0 : p.optLong("total"); rows.row(null,"正在準備 "+name(job.optString("model")),all > 0 ? Math.min(100,p.optLong("received")*100/all)+"%" : "請保持車機開機",null,null); }
      else if (job != null && "failed".equals(job.optString("state"))) rows.row(null,name(job.optString("model"))+" 準備失敗",job.optString("detail","請重試"),null,null);
      rows.finish();
      rows.link(null,"小模型（車機內建）",name(next("small")),() -> open(new ModelList(this,"small","小模型")));
      rows.link(null,"大模型（外接 GPU）",name(next("large")),() -> open(new ModelList(this,"large","大模型")));
      rows.head("優先使用");
      rows.option("自動","有外接 GPU 時使用大模型","auto".equals(next("primary")),usable(),() -> choose("primary","auto"));
      rows.option("車機內建",null,"internal".equals(next("primary")),usable(),() -> choose("primary","internal"));
      JSONObject boot = state.optJSONObject("boot");
      if (boot != null) rows.note("這次開機使用："+("internal".equals(boot.optString("primary")) ? "" : "大模型 "+name(boot.optString("large"))+"，")+"小模型 "+name(boot.optString("small"))+"。更換後重新啟動車機生效。");
    }
  }
  private final class ModelList extends Pane {
    private final Models from; private final String field;
    ModelList(Models from, String field, String title) { super(title); this.from = from; this.field = field; }
    @Override void build(Rows rows) {
      if (!from.usable()) rows.note(from.preparing() ? "正在準備模型，完成後可以再更換。" : "熄火後才能更換模型。");
      String chosen = from.next(field);
      for (String source : new String[]{"carrot-wip","sunnypilot","comma.ai"}) {
        boolean first = true;
        for (JSONObject m : from.models) if (field.equals(m.optString("size")) && source.equals(m.optString("source"))) {
          if (first) rows.head(source); first = false; String id = m.optString("id");
          rows.option(m.optString("name"),null,id.equals(chosen),from.usable(),() -> { from.choose(field,id); if (top() == this) back(); });
        }
      }
    }
  }
  // ---- looking after the device
  private final class Device extends Pane {
    private JSONObject git; private String work, lost; private int misses;
    Device() { super("車機維護"); status(false); }
    private void status(boolean force) { api.get("/api/tools/git_status"+(force ? "?force=1" : ""),(value,failure) -> { git = value; lost = failure; if (force) say(failure != null ? failure : value.optInt("behind") > 0 ? "有新版本可以安裝" : "已是最新版本"); redraw(this); }); }
    private void follow(String id) {
      api.get("/api/tools/job?id="+id,(value,failure) -> {
        boolean done = value != null && value.optBoolean("done");
        if (!done && failure != null && ++misses > 20) { work = null; say(failure); redraw(this); return; }
        if (!done) { if (value != null) { misses = 0; int part = (int)Math.round(value.optDouble("progress",0)); work = "正在更新"+(part > 0 ? " "+Math.min(100,part)+"%" : "…"); redraw(this); } ui.postDelayed(() -> follow(id),1000); return; }
        work = null; JSONObject result = value.optJSONObject("result"); boolean ok = !"failed".equals(value.optString("status")) && (result == null || result.optBoolean("ok",true));
        status(false); redraw(this);
        if (ok) ask("更新完成","重新啟動車機後使用新版本。","重新啟動",() -> parked(() -> run("/api/reboot","車機正在重新啟動"))); else say("更新失敗，請稍後再試");
      });
    }
    private void update() {
      JSONObject body = new JSONObject(); try { body.put("action","git_pull"); } catch (JSONException impossible) { return; }
      work = "正在更新…"; misses = 0; redraw(this);
      api.post("/api/tools/start",body,(value,failure) -> { if (failure != null) { work = null; say(failure); redraw(this); } else follow(value.optString("job_id")); });
    }
    private void run(String path, String done) { api.post(path,null,(value,failure) -> say(failure == null ? done : "Disengage first".equals(failure) ? "請先解除輔助駕駛" : failure)); }
    @Override void build(Rows rows) {
      rows.head("軟體");
      int behind = git == null ? 0 : git.optInt("behind"); String head = git == null ? "" : git.optString("head"); if (head.length() > 9) head = head.substring(0,9);
      rows.row(null,"目前版本",git == null ? lost == null ? "正在讀取…" : lost : git.optString("branch")+"　"+head,null,null);
      if (work != null) rows.row(null,work,"請保持車機開機與連網",null,null);
      else if (behind > 0) rows.row(null,"安裝更新",behind+" 個新的變更",null,() -> parked(() -> ask("安裝車機更新？","約需幾分鐘，完成後要重新啟動。期間請勿發動行駛。","安裝",this::update)));
      else rows.row(null,"檢查更新",git == null ? null : git.optBoolean("available") ? "已是最新版本" : "目前無法連上更新來源",null,() -> status(true));
      rows.head("電源");
      rows.row(null,"重新啟動車機",null,null,() -> parked(() -> ask("重新啟動車機？","約需一分鐘，期間沒有輔助駕駛。","重新啟動",() -> run("/api/reboot","車機正在重新啟動"))));
      rows.row(null,"關閉車機",null,null,() -> parked(() -> ask("關閉車機？","要再使用時，請重新發動車輛或接上電源。","關機",() -> run("/api/poweroff","車機正在關機"))));
      rows.head("重設");
      rows.row(null,"重新校正鏡頭","移動車機的安裝位置後使用",null,() -> parked(() -> ask("重新校正鏡頭？","會清除校正與學習到的轉向參數，並重新啟動。之後要在標線清楚的路上行駛一段時間。","重新校正",() -> run("/api/recalibrate","已清除校正，車機正在重新啟動"))));
      rows.row(null,"所有設定恢復預設值","車款、語言與網路不受影響",null,() -> parked(() -> ask("恢復預設值？","你調整過的駕駛、車輛與顯示設定都會變回預設值，無法復原。","恢復預設值",() -> api.post("/api/set_default",null,(v,f) -> { say(f == null ? "已恢復預設值" : f); load(); }))));
      rows.note("以上功能只在停妥並排入 P 檔時可用。");
    }
  }
  private final class App extends Pane {
    App() { super("App 與連線"); }
    @Override void build(Rows rows) {
      rows.row(null,"已連線的車機",address,null,null);
      rows.link(null,"搜尋其他車機",null,() -> app("find")); rows.link(null,"輸入車機 IP 位址",null,() -> app("address")); rows.link(null,"連線診斷與修復",null,() -> app("diagnostics"));
      rows.head("App"); rows.link(null,"文字大小","設定與連線畫面的文字",() -> app("text")); rows.link(null,"檢查 App 更新",version(),() -> app("update"));
      rows.note("同一個 App 可在手機、平板、Android 車用盒子與 Android Auto 使用。手機接上支援 Android Auto 的車輛後，從車上螢幕開啟「Formosa 座艙」。");
    }
    private String version() { try { return "目前版本 "+getContext().getPackageManager().getPackageInfo(getContext().getPackageName(),0).versionName; } catch (android.content.pm.PackageManager.NameNotFoundException gone) { return ""; } }
    private void app(String action) { if ("find".equals(action) || "address".equals(action) || "diagnostics".equals(action)) leave(); host.app(action); }
  }
}
