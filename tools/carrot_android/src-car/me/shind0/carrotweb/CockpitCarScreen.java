package me.shind0.carrotweb;

import android.graphics.Rect;
import androidx.car.app.AppManager;
import androidx.car.app.CarContext;
import androidx.car.app.Screen;
import androidx.car.app.SurfaceCallback;
import androidx.car.app.SurfaceContainer;
import androidx.car.app.model.Action;
import androidx.car.app.model.ActionStrip;
import androidx.car.app.model.Template;
import androidx.car.app.navigation.model.NavigationTemplate;
import androidx.lifecycle.DefaultLifecycleObserver;
import androidx.lifecycle.LifecycleOwner;

/** Gives the drawing area and the touches of the car's screen to the cockpit. */
final class CockpitCarScreen extends Screen implements DefaultLifecycleObserver {
  private CockpitCarView view;
  private Rect visible;
  private final SurfaceCallback surface = new SurfaceCallback() {
    @Override public void onSurfaceAvailable(SurfaceContainer container) {
      closeView();
      if (container.getSurface() == null || container.getWidth() <= 0 || container.getHeight() <= 0) return;
      view = new CockpitCarView(getCarContext(), container.getSurface(), container.getWidth(), container.getHeight(), container.getDpi());
      view.beside(visible);
    }
    @Override public void onVisibleAreaChanged(Rect area) { visible = new Rect(area); if (view != null) view.beside(visible); }
    @Override public void onSurfaceDestroyed(SurfaceContainer container) { closeView(); }
    @Override public void onClick(float x, float y) { if (view != null) view.tap(x,y); }
    @Override public void onScroll(float distanceX, float distanceY) { if (view != null) view.scroll(distanceX,distanceY); }
    @Override public void onFling(float velocityX, float velocityY) { if (view != null) view.fling(velocityY); }
    @Override public void onScale(float focusX, float focusY, float factor) { if (view != null) view.pinch(focusX,focusY,factor); }
  };
  CockpitCarScreen(CarContext context) { super(context); getLifecycle().addObserver(this); }
  @Override public void onCreate(LifecycleOwner owner) { getCarContext().getCarService(AppManager.class).setSurfaceCallback(surface); }
  @Override public void onDestroy(LifecycleOwner owner) { closeView(); }
  private void closeView() { if (view != null) { view.close(); view = null; } }
  @Override public Template onGetTemplate() {
    // A navigation screen fills everything beside the car's own bar. It needs one button, which hides by itself.
    // The page lies under it and does not make room, so that the button never moves the page.
    // The pan action has no button on a touch screen, but without it the car sends no touches.
    return new NavigationTemplate.Builder()
      .setActionStrip(new ActionStrip.Builder()
        .addAction(new Action.Builder().setTitle("返回").setOnClickListener(() -> { if (view != null) view.back(); }).build())
        .build())
      .setMapActionStrip(new ActionStrip.Builder().addAction(Action.PAN).build())
      .build();
  }
}
