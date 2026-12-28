package me.shind0.carrotweb;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** Finds the vehicle again without any question on the car's screen: the last one, or the only one there is. */
final class CarLink {
  interface Listener { void found(String address); void waiting(String text); }
  private final Handler ui = new Handler(Looper.getMainLooper());
  private final Context context;
  private final Listener listener;
  private final List<DeviceProbe> probes = new ArrayList<>();
  private ExecutorService workers;
  private volatile boolean closed;
  private int rounds;
  CarLink(Context context, Listener listener) { this.context = context; this.listener = listener; }
  void start() { round(); }
  private void round() {
    if (closed) return;
    clear();
    final String last = context.getSharedPreferences("carrot-web",Context.MODE_PRIVATE).getString("last_address","");
    final List<LocalDevices.Target> targets = LocalDevices.targets(context,last,probes);
    if (targets.isEmpty()) { again("請讓手機與車機使用同一個 Wi-Fi 或熱點"); return; }
    final ExecutorService pool = Executors.newFixedThreadPool(32); workers = pool;
    new Thread(() -> {
      String known = null; final List<String> found = new ArrayList<>();
      for (LocalDevices.Target target : targets) if (target.address.equals(last) && target.probe.verify(last)) known = last;
      if (known == null) {
        for (LocalDevices.Target target : targets) pool.execute(() -> {
          if (!closed && target.probe.verify(target.address)) synchronized (found) { found.add(target.address); }
        });
        pool.shutdown();
        try { pool.awaitTermination(40,TimeUnit.SECONDS); } catch (InterruptedException stopped) { return; }
      } else pool.shutdown();
      final String address = known;
      ui.post(() -> {
        if (closed || workers != pool) return;
        List<String> all; synchronized (found) { all = new ArrayList<>(found); }
        if (address != null || all.size() == 1) { String chosen = address != null ? address : all.get(0); close(); listener.found(chosen); }
        else again(all.isEmpty() ? "找不到車機，請確認車機已開機並連到同一個網路" : "找到多台車機，請停車後在手機的座艙 APP 選擇一台");
      });
    },"cockpit-car-link").start();
  }
  private void again(String text) {
    listener.waiting(text+"\n會自動再試，也可以點一下畫面");
    ui.postDelayed(this::round,Math.min(30000L,3000L<<Math.min(rounds++,4)));
  }
  private void clear() {
    if (workers != null) { workers.shutdownNow(); workers = null; }
    for (DeviceProbe probe : probes) probe.close();
    probes.clear();
  }
  void close() { closed = true; ui.removeCallbacksAndMessages(null); clear(); }
}
