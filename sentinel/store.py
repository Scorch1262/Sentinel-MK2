"""Datenbank (SQLite) fuer Ereignisse (Bewegung, Videos), Alarmregeln und ausgeloeste Alarme."""
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, ts_end REAL, stream_id TEXT, stream_name TEXT,
  kind TEXT, label TEXT, area REAL, x1 REAL, y1 REAL, x2 REAL, y2 REAL, img TEXT,
  clip TEXT, clip_dur REAL, clip_size INTEGER, rec INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS evt_ts ON events(ts);
CREATE INDEX IF NOT EXISTS evt_stream ON events(stream_id, ts);
CREATE TABLE IF NOT EXISTS alarms(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, enabled INTEGER DEFAULT 1,
  stream TEXT DEFAULT '', min_area REAL DEFAULT 0, min_count INTEGER DEFAULT 1, window_min REAL DEFAULT 10,
  min_streams INTEGER DEFAULT 1, cooldown_min REAL DEFAULT 10, time_from TEXT DEFAULT '', time_to TEXT DEFAULT '',
  mqtt INTEGER DEFAULT 1, webhook TEXT DEFAULT '', sound INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS alarm_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, alarm_id INTEGER, alarm_name TEXT, stream_id TEXT,
  stream_name TEXT, event_id INTEGER, count INTEGER, streams TEXT, img TEXT, ack INTEGER DEFAULT 0, text TEXT);
CREATE INDEX IF NOT EXISTS aev_ts ON alarm_events(ts);
"""


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.DatabaseError:
            pass
        self.db.executescript(SCHEMA)
        self.db.commit()

    def q(self, sql, args=(), one=False):
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        rows = [dict(r) for r in rows]
        return (rows[0] if rows else None) if one else rows

    def x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.lastrowid

    def meta(self, k, default=None):
        r = self.q("SELECT v FROM meta WHERE k=?", (k,), one=True)
        return r["v"] if r else default

    def set_meta(self, k, v):
        self.x("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)", (k, str(v)))

    def close(self):
        with self.lock:
            try:
                self.db.commit()
                self.db.close()
            except Exception:
                pass
