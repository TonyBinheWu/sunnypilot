// The native UI supplies complete, timestamped images. Keep one request and one decode in flight.
(() => {
  const surface = document.getElementById("nativeDrivingFrame");
  const status = document.getElementById("nativeDrivingStatus");
  const tr = (key, fallback) => window.getUIText?.(key, fallback) || fallback;
  const waiting = () => tr("native_screen_wait", "等待車機顯示駕駛畫面");
  let session, timer, expiry, objectUrl, frameId = "";

  function clearFrame(message) {
    clearTimeout(expiry);
    surface.replaceChildren();
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
    frameId = "";
    status.textContent = message;
  }
  async function poll(active) {
    const controller = new AbortController();
    active.controller = controller;
    const deadline = setTimeout(() => controller.abort(), 2500);
    const started = performance.now();
    let nextUrl;
    let delay = 400;
    try {
      const response = await fetch("/api/driving-screen/frame", {cache:"no-store", signal:controller.signal,
        headers:{"X-Carrot-View":"driving", "X-Last-Frame":frameId}});
      if (session !== active) return;
      if (response.status === 304) return;
      if (response.status !== 200) {
        delay = response.status === 403 ? 2500 : 1000;
        clearFrame(response.status === 403 ? tr("native_screen_enable", "請先開啟車機的 Carrot Vision") : waiting());
        if (response.status === 403 || response.status === 404)
          window.dispatchEvent(new CustomEvent("carrot:devicescreenunavailable", {detail:response.status}));
        return;
      }
      const id = response.headers.get("X-Frame-Id");
      const maxAge = Math.min(1500, Number(response.headers.get("X-Frame-Remaining-Ms")));
      if (!id || !(maxAge > 0)) throw new Error("Expired frame");
      nextUrl = URL.createObjectURL(await response.blob());
      const image = new Image();
      image.alt = tr("manager_vision", "車機駕駛畫面");
      image.src = nextUrl;
      await image.decode();
      if (session !== active) return;
      const remaining = maxAge - (performance.now() - started);
      if (remaining <= 0 || controller.signal.aborted) throw new Error("Expired frame");
      clearFrame("");
      surface.replaceChildren(image);
      objectUrl = nextUrl;
      nextUrl = null;
      frameId = id;
      expiry = setTimeout(() => clearFrame(waiting()), remaining);
    } catch {
      if (session === active) { clearFrame(waiting()); delay = 1000; }
    } finally {
      clearTimeout(deadline);
      if (nextUrl) URL.revokeObjectURL(nextUrl);
      if (session === active) timer = setTimeout(() => poll(active), delay);
    }
  }
  function stop() {
    session?.controller?.abort();
    session = null;
    clearTimeout(timer);
    clearFrame(waiting());
  }
  function sync() {
    if (document.hidden || document.documentElement.dataset.page !== "deviceVision") { stop(); return; }
    if (!session) { session = {}; void poll(session); }
  }
  window.addEventListener("carrot:pagechange", sync);
  document.addEventListener("visibilitychange", sync);
  window.addEventListener("pagehide", stop);
  window.addEventListener("pageshow", sync);
  sync();
})();
