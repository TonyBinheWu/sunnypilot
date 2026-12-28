package me.shind0.carrotweb;

import android.content.Intent;
import androidx.car.app.CarAppService;
import androidx.car.app.Screen;
import androidx.car.app.Session;
import androidx.car.app.validation.HostValidator;

/** The cockpit on the screen of a car with Android Auto. The app on the phone or box works without it. */
public final class CockpitCarService extends CarAppService {
  @Override public HostValidator createHostValidator() {
    return new HostValidator.Builder(getApplicationContext())
      .addAllowedHosts(androidx.car.app.R.array.hosts_allowlist_sample).build();
  }
  @Override public Session onCreateSession() {
    return new Session() {
      @Override public Screen onCreateScreen(Intent intent) { return new CockpitCarScreen(getCarContext()); }
    };
  }
}
