package me.shind0.carrotweb;

import android.os.Handler;
import android.os.Looper;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

/** The device's own settings interface on the local network. Answers arrive on the main thread. */
final class DeviceApi {
  interface Answer { void ready(JSONObject value, String problem); }
  private static final int LIMIT = 4*1024*1024;
  private final Handler ui = new Handler(Looper.getMainLooper());
  private final ExecutorService workers = Executors.newFixedThreadPool(3);
  private final Set<HttpURLConnection> active = ConcurrentHashMap.newKeySet();
  private final String address;
  private volatile boolean closed;
  DeviceApi(String address) { this.address = address; }

  void get(String path, Answer answer) { send("GET",path,null,answer); }
  void post(String path, JSONObject body, Answer answer) { send("POST",path,body == null ? new JSONObject() : body,answer); }
  void delete(String path, Answer answer) { send("DELETE",path,null,answer); }

  private void send(String method, String path, JSONObject body, Answer answer) {
    if (closed) return;
    workers.execute(() -> {
      JSONObject value = null; String problem = null;
      try { value = transfer(method,path,body); }
      catch (Refused refused) { value = refused.value; problem = refused.getMessage(); }
      catch (Exception lost) { problem = "無法連線到車機"; }
      final JSONObject result = value; final String message = problem;
      ui.post(() -> { if (!closed) answer.ready(result,message); });
    });
  }
  private static final class Refused extends Exception {
    final JSONObject value;
    Refused(String message, JSONObject value) { super(message); this.value = value; }
  }
  private JSONObject transfer(String method, String path, JSONObject body) throws Exception {
    if (closed || !DiscoveryPolicy.local(address)) throw new IllegalStateException("Invalid address");
    HttpURLConnection c = (HttpURLConnection)new URL("http://"+address+":7000"+path).openConnection();
    active.add(c);
    try {
      c.setInstanceFollowRedirects(false); c.setConnectTimeout(3000); c.setReadTimeout(30000); c.setUseCaches(false);
      c.setRequestMethod(method); c.setRequestProperty("Accept","application/json"); c.setRequestProperty("User-Agent","CarrotWebAndroid/0.1");
      if (body != null) {
        byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
        c.setDoOutput(true); c.setRequestProperty("Content-Type","application/json"); c.setFixedLengthStreamingMode(bytes.length);
        try (java.io.OutputStream out = c.getOutputStream()) { out.write(bytes); }
      }
      int status = c.getResponseCode();
      String text;
      try (InputStream in = status >= 400 ? c.getErrorStream() : c.getInputStream()) { text = read(in); }
      JSONObject value;
      try { value = new JSONObject(text); } catch (org.json.JSONException notJson) { throw new Refused(status == 404 ? "請先更新車機" : "車機回應錯誤（"+status+"）",null); }
      if (status >= 400 || value.has("ok") && !value.optBoolean("ok")) throw new Refused(value.optString("error","車機沒有接受（"+status+"）"),value);
      return value;
    } finally { active.remove(c); c.disconnect(); }
  }
  private String read(InputStream in) throws Exception {
    if (in == null) return "";
    ByteArrayOutputStream out = new ByteArrayOutputStream(); byte[] buffer = new byte[16384]; int n;
    while ((n = in.read(buffer)) > 0) {
      if (closed || out.size()+n > LIMIT) throw new IllegalStateException("Too large");
      out.write(buffer,0,n);
    }
    return new String(out.toByteArray(),StandardCharsets.UTF_8);
  }
  void close() {
    closed = true; ui.removeCallbacksAndMessages(null); workers.shutdownNow();
    // Closing a socket is network work and not allowed on the main thread
    new Thread(() -> { for (HttpURLConnection c : active) c.disconnect(); },"cockpit-api-close").start();
  }
}
