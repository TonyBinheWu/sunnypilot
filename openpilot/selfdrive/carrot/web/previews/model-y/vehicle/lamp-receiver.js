import "../../../js/realtime/raw_capnp.js";

const FRESH_MS = 500;

export function createLampReceiver(targetURL, {onSample, onStatus}) {
  const url = new URL(targetURL);
  if (!["ws:", "wss:"].includes(url.protocol) || url.username || url.password || url.search || url.hash ||
      url.pathname !== "/ws/raw/carState") throw new TypeError("Expected a Carrot carState WebSocket URL");

  let socket = null, retry = 0, watchdog = 0, expiry = 0, stopped = false;
  let delay = 1000, lastSource = null, baseline = null, firstArrival = null, deadline = 0;
  let current = false, state = "";
  const now = () => performance.now();
  function status(value) {
    if (state !== value) { state = value; onStatus(value); }
  }
  function clear(value) {
    clearTimeout(expiry);
    expiry = 0;
    if (current) { current = false; onSample(null, now()); }
    status(value);
  }
  function expire() {
    expiry = 0;
    const left = deadline - now();
    if (left > 0) expiry = setTimeout(expire, Math.ceil(left));
    else clear("stale");
  }
  function disconnected(client) {
    if (socket !== client || stopped) return;
    clearTimeout(watchdog);
    socket = null;
    clear("disconnected");
    if (client) { client.onmessage = client.onclose = client.onerror = null; client.close(); }
    if (!stopped) {
      retry = setTimeout(connect, delay);
      delay = Math.min(15000, delay * 2);
    }
  }
  function connect() {
    if (stopped) return;
    firstArrival = lastSource = baseline = null;
    status("connecting");
    let client;
    try { client = new WebSocket(url.href); }
    catch { disconnected(null); return; }
    client.binaryType = "arraybuffer";
    socket = client;
    let hello = false;
    watchdog = setTimeout(() => disconnected(client), 8000);
    client.onerror = client.onclose = () => disconnected(client);
    client.onmessage = ({data}) => {
      if (client !== socket || stopped) return;
      if (!hello) {
        let msg;
        try { msg = typeof data === "string" && data.length < 1024 && JSON.parse(data); } catch {}
        if (msg?.type !== "hello" || msg.service !== "carState" || msg.wireFormat !== "cereal-event-capnp" ||
            msg.mode !== "raw-capnp-relay" || msg.protocolVersion !== 1) { disconnected(client); return; }
        hello = true;
        clearTimeout(watchdog);
        delay = 1000;
        status("waiting");
        return;
      }
      let event;
      try { if (data instanceof ArrayBuffer) event = globalThis.CarrotRawCapnp.decodeCarLampEvent(data); } catch {}
      if (!event || !Number.isFinite(event.logMonoTime) || event.logMonoTime <= 0) { clear("invalid"); return; }
      const arrival = now(), source = event.logMonoTime / 1e6;
      if (lastSource !== null && source <= lastSource) return;
      lastSource = source;
      const offset = arrival - source;
      if (baseline !== null && offset < baseline - FRESH_MS) {
        // A discontinuous sender or local clock needs a new alignment window.
        baseline = firstArrival = null;
        clear("waiting");
      }
      // Clock origins differ across devices. The raw relay is conflated. Use
      // the least observed transit delay so a queued frame cannot renew TTL.
      baseline = Math.min(baseline ?? offset, offset);
      firstArrival ??= arrival;
      const stamp = Math.min(arrival, source + baseline);
      if (!event.valid || event.decoded.canValid !== true || event.decoded.canTimeout !== false) { clear("invalid"); return; }
      if (arrival - stamp >= FRESH_MS) { clear("stale"); return; }
      if (arrival - firstArrival < 30) return;
      current = true;
      deadline = stamp + FRESH_MS;
      if (!expiry) expiry = setTimeout(expire, Math.ceil(deadline - arrival));
      status("live");
      onSample(event.decoded, stamp);
    };
  }
  connect();
  return {
    close() {
      if (stopped) return;
      stopped = true;
      clearTimeout(retry);
      clearTimeout(watchdog);
      if (socket) { socket.onmessage = socket.onclose = socket.onerror = null; socket.close(); socket = null; }
      clear("disconnected");
    },
  };
}
