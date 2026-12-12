"""Rolling window for the signed read-only health channel, independent of control and settings receipts."""
from contextlib import closing
import hashlib
import logging
import math
from pathlib import Path
import sqlite3

WINDOW_SECONDS = 300
MAX_POINTS = 32


def _watts(value, ceiling):
  return value if type(value) in (int, float) and 0 <= value <= ceiling else None


class PowerHistory:
  def __init__(self, directory, identity):
    self.path = Path(directory) / 'bridge-history.sqlite3'
    self.active = self.path.is_file()
    self.scope = hashlib.sha256((identity['origin'] + '\0' + identity['device_id']).encode()).hexdigest()

  def append(self, snapshot):
    info = snapshot['info']
    power, mv = info.get('egpu_bridge_w'), info.get('egpu_bridge_mv')
    valid = (info.get('health_valid') is True and info.get('driving_source') == 'usbGpu'
             and type(power) in (int, float) and 0 < power < 105 and type(mv) is int and 11900 <= mv <= 16000)
    if not valid and not self.active:
      return
    now = snapshot['sampled_at']
    if not math.isfinite(now):
      return
    try:
      with closing(sqlite3.connect(self.path, timeout=.05)) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('CREATE TABLE IF NOT EXISTS bridge (scope TEXT, stamp REAL PRIMARY KEY, watts REAL, mv INTEGER)')
        # Keep the four-column legacy table readable by older agents. A missing
        # upstream or SMU sample is an explicit gap, never a copy of bridge power.
        db.execute('CREATE TABLE IF NOT EXISTS readings (stamp REAL PRIMARY KEY REFERENCES bridge(stamp) ON DELETE CASCADE, ' +
                   'scope TEXT NOT NULL, smu REAL, socket REAL)')
        db.execute('DELETE FROM readings WHERE scope != ? OR stamp NOT IN (SELECT stamp FROM bridge)', (self.scope,))
        db.execute('DELETE FROM bridge WHERE scope != ? OR stamp < ? OR stamp > ?', (self.scope, now-WINDOW_SECONDS, now))
        if valid:
          db.execute('INSERT OR REPLACE INTO bridge VALUES(?,?,?,?)', (self.scope, now, power, mv))
          db.execute('INSERT OR REPLACE INTO readings VALUES(?,?,?,?)',
                     (now, self.scope, _watts(info.get('egpu_smu_w'), 90), _watts(info.get('socket_input_w'), 126)))
        db.execute('DELETE FROM bridge WHERE stamp NOT IN (SELECT stamp FROM bridge ORDER BY stamp DESC LIMIT ?)', (MAX_POINTS,))
        points = db.execute('SELECT stamp, watts, mv, smu, socket FROM bridge LEFT JOIN readings USING(scope, stamp) ' +
                            'WHERE scope=? ORDER BY stamp', (self.scope,)).fetchall()
      self.active = bool(points)
      if points and all(type(w) in (int, float) and 0 < w < 105 and type(v) is int and 11900 <= v <= 16000
                        and type(t) in (int, float) and 0 <= now - t <= WINDOW_SECONDS for t, w, v, _, _ in points):
        # Resend a timestamped window. The server replaces its per-device snapshot,
        # so retries never append duplicates or replace a live metric with history.
        info.update(bridge_history_at=[p[0] for p in points], bridge_history_w=[p[1] for p in points],
                    bridge_history_mv=[p[2] for p in points])
        for field, column, limit in [('smu_history_w', 3, 90), ('socket_history_w', 4, 126)]:
          samples = [_watts(p[column], limit) for p in points]
          if any(value is not None for value in samples):
            info[field] = samples
    except (OSError, sqlite3.Error, ValueError, TypeError, OverflowError):
      logging.getLogger("formosalink").debug("Bridge history unavailable")
