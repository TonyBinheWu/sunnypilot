"""Read-only classification from the published driving action, never USB presence."""


def source(sm, now):
  stamp = sm.logMonoTime.get('modelV2', 0)
  if not (stamp > 0 and 0 <= round(now * 1e9) - stamp < 150_000_000 and sm.valid.get('modelV2')):
    return None
  value = str(sm['modelV2'].actionModelSource)
  return value if value in ('internal', 'usbGpu', 'jetlink') else None


class ModelTransition:
  def __init__(self):
    self.current = None
    self.usb_at = None
    self.until = 0.

  def update(self, started, sm, now):
    self.current = current = source(sm, now) if started else None
    if current == 'usbGpu':
      self.usb_at = sm.logMonoTime['modelV2']
      self.until = 0.
    elif current == 'internal':
      if self.usb_at is not None and 0 < sm.logMonoTime['modelV2'] - self.usb_at <= 500_000_000:
        self.until = now + 3.
      self.usb_at = None
    else:
      self.until = 0.
      if not started or current == 'jetlink' or (self.usb_at is not None and now - self.usb_at * 1e-9 > .5):
        self.usb_at = None
    return current == 'internal' and now < self.until


def worker_metrics(now, *, path=None, alive=None):
  """One bounded read shared by the UI and the health projection. Exclude model IDs and paths."""
  import json
  from pathlib import Path
  if alive is None:
    import psutil
    alive = psutil.pid_exists
  try:
    with (path or Path("/dev/shm/carrot-gpu-work-primary.json")).open("rb") as stream:
      row = json.loads(stream.read(2049))
    if (type(row["pid"]) is not int or not 0 < row["pid"] < 2**31 or not alive(row["pid"])
        or type(row["at"]) not in (int, float) or not 0 <= now - row["at"] < 2. or row["arch"] != "gfx1200"):
      return
    def metric(key, low, high):
      v = row[key]
      if type(v) not in (int, float) or not low <= v <= high:
        raise ValueError("invalid GPU metric")
      return v
    data = {"egpu_bridge_w": metric("bridge_w", 0, 105), "egpu_bridge_mv": metric("bridge_mv", 11900, 16000),
            "egpu_ppt_w": metric("ppt_w", 1, 90), "egpu_worker_percent": metric("worker_busy", 0, 100)}
    if 'hotspot_c' in row:
      data.update(egpu_hotspot_c=metric('hotspot_c', 1, 89), egpu_memory_temp_c=metric('memory_c', 1, 89),
                  egpu_smu_w=metric('smu_avg_w', 0, 90))
    if 'socket_uw' in row:
      rating = row['socket_rating_w']
      if type(rating) is not int or rating not in (150, 180):
        return
      power = metric('socket_uw', 1, rating * 700_000 - 1)
      data.update(socket_input_w=round(power / 1e6, 2), socket_reserve_pct=int((rating * 1_000_000 - power) // (rating * 10000)))
    if row.get("total_bytes") is not None and row.get("free_bytes") is not None:
      total = metric("total_bytes", 1, 2**40)
      data["egpu_used_mib"] = round((total - metric("free_bytes", 0, total)) / 2**20)
    return row["at"], data
  except (OSError, KeyError, ValueError, TypeError, OverflowError):
    return


def compact_label(snapshot, now):
  if not snapshot or not 0 <= now - snapshot[0] < 2.:
    return None
  data = snapshot[1]
  allocated = data.get('egpu_used_mib')
  memory = f" {allocated/1024:.1f}G" if allocated is not None else ""
  if 'egpu_smu_w' in data:
    reserve = f" R{data['socket_reserve_pct']}%" if 'socket_reserve_pct' in data else ""
    return f"eGPU {data['egpu_worker_percent']:.0f}%{memory} {data['egpu_smu_w']}W{reserve}"
  return f"eGPU {data['egpu_worker_percent']:.0f}%{memory} IN {data['egpu_bridge_w']:.0f}W"
