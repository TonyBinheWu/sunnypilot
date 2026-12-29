package me.shind0.carrotweb;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.TextView;

/** Material 3 colours, shapes and small controls, drawn with the platform only. */
final class Md {
  final Context context;
  final boolean night;
  final int background, surface, high, ink, soft, primary, onPrimary, tonal, onTonal, outline, error, inverse, onInverse;
  private final float density;
  Md(Context context, boolean night) {
    this.context = context; this.night = night; density = context.getResources().getDisplayMetrics().density;
    background = night ? 0xFF111318 : 0xFFF3F3FA; surface = night ? 0xFF1E2025 : 0xFFFFFFFF; high = night ? 0xFF33353A : 0xFFE2E2E9;
    ink = night ? 0xFFE2E2E9 : 0xFF191C20; soft = night ? 0xFFC4C6D0 : 0xFF44474E;
    primary = night ? 0xFFAAC7FF : 0xFF2459B8; onPrimary = night ? 0xFF0A305F : 0xFFFFFFFF;
    tonal = night ? 0xFF284777 : 0xFFD6E3FF; onTonal = night ? 0xFFD6E3FF : 0xFF0B2B5C;
    outline = night ? 0xFF8E9099 : 0xFF74777F; error = night ? 0xFFFFB4AB : 0xFFBA1A1A;
    inverse = night ? 0xFFE2E2E9 : 0xFF2E3036; onInverse = night ? 0xFF2E3036 : 0xFFF0F0F7;
  }
  int dp(float value) { return Math.round(value*density); }
  static int fade(int color, float part) { return Color.argb(Math.round(255*part),Color.red(color),Color.green(color),Color.blue(color)); }
  GradientDrawable shape(int color, float topDp, float bottomDp) {
    GradientDrawable d = new GradientDrawable(); d.setColor(color);
    float t = topDp*density, b = bottomDp*density; d.setCornerRadii(new float[]{t,t,t,t,b,b,b,b});
    return d;
  }
  Drawable touch(int color, float topDp, float bottomDp) {
    return new RippleDrawable(ColorStateList.valueOf(fade(ink,.14f)),shape(color,topDp,bottomDp),shape(Color.WHITE,topDp,bottomDp));
  }
  TextView text(String value, float size, int color) {
    TextView v = new TextView(context); v.setText(value); v.setTextSize(size); v.setTextColor(color);
    return v;
  }
  TextView strong(String value, float size, int color) { TextView v = text(value,size,color); v.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL)); return v; }
  Drawable icon(String name, int color) {
    int id = context.getResources().getIdentifier("md_"+name,"drawable",context.getPackageName());
    if (id == 0) return null;
    Drawable d = context.getDrawable(id).mutate(); d.setTint(color); return d;
  }
  ImageView image(String name, int color, int sizeDp) {
    ImageView v = new ImageView(context); v.setImageDrawable(icon(name,color)); int gap = dp((sizeDp-24)/2f); v.setPadding(gap,gap,gap,gap);
    v.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
    return v;
  }
  ImageView key(String name, String label, View.OnClickListener run) {
    ImageView v = image(name,ink,48); v.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
    v.setBackground(touch(Color.TRANSPARENT,24,24)); v.setContentDescription(label); v.setOnClickListener(run); v.setFocusable(true);
    return v;
  }
  /** strength 2: filled, 1: tonal, 0: text only. */
  Button button(String label, int strength, View.OnClickListener run) { Button b = new Button(context); b.setText(label); b.setOnClickListener(run); style(b,strength); return b; }
  void style(Button b, int strength) {
    int back = strength == 2 ? primary : strength == 1 ? tonal : Color.TRANSPARENT, front = strength == 2 ? onPrimary : strength == 1 ? onTonal : primary;
    b.setAllCaps(false); b.setTextSize(15); b.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL)); b.setStateListAnimator(null);
    b.setTextColor(new ColorStateList(new int[][]{{-android.R.attr.state_enabled},{}},new int[]{fade(ink,.38f),front}));
    b.setBackground(touch(back,24,24)); b.setPadding(dp(20),dp(8),dp(20),dp(8)); b.setMinHeight(dp(48)); b.setMinimumHeight(dp(48)); b.setMinWidth(dp(48)); b.setMinimumWidth(dp(48));
    b.setGravity(Gravity.CENTER);
  }
  /** The switch or the round mark of a row. The row itself takes the touch and speaks to accessibility services. */
  static final class Mark extends View {
    private final Md md; private final boolean round; private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private boolean on, usable = true;
    Mark(Md md, boolean round, boolean on) { super(md.context); this.md = md; this.round = round; this.on = on; setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO); }
    boolean on() { return on; }
    void set(boolean value) { on = value; invalidate(); }
    void usable(boolean value) { usable = value; invalidate(); }
    @Override protected void onMeasure(int w, int h) { setMeasuredDimension(md.dp(round ? 24 : 52),md.dp(round ? 24 : 32)); }
    @Override protected void onDraw(Canvas c) {
      float w = getWidth(), h = getHeight(), line = md.dp(2);
      setAlpha(usable ? 1 : .4f);
      if (round) {
        paint.setStyle(Paint.Style.STROKE); paint.setStrokeWidth(line); paint.setColor(on ? md.primary : md.outline); c.drawCircle(w/2,h/2,md.dp(9),paint);
        if (on) { paint.setStyle(Paint.Style.FILL); c.drawCircle(w/2,h/2,md.dp(5),paint); }
        return;
      }
      paint.setStyle(Paint.Style.FILL); paint.setColor(on ? md.primary : md.high); c.drawRoundRect(0,0,w,h,h/2,h/2,paint);
      if (!on) { paint.setStyle(Paint.Style.STROKE); paint.setStrokeWidth(line); paint.setColor(md.outline); c.drawRoundRect(line/2,line/2,w-line/2,h-line/2,h/2,h/2,paint); }
      paint.setStyle(Paint.Style.FILL); paint.setColor(on ? md.onPrimary : md.outline); c.drawCircle(on ? w-h/2 : h/2,h/2,md.dp(on ? 12 : 8),paint);
    }
  }
}
