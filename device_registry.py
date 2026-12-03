"""Local registry and bounded history for thermometer devices."""
import json
import sqlite3
from pathlib import Path
import uuid
from contextlib import contextmanager

from device_control import now


class DeviceRegistry:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY,
                    alias TEXT NOT NULL,
                    address TEXT NOT NULL UNIQUE,
                    name TEXT,
                    model TEXT,
                    hardware TEXT,
                    firmware TEXT,
                    manufacturer TEXT,
                    device_kind TEXT NOT NULL DEFAULT 'unknown',
                    ai_status TEXT NOT NULL DEFAULT 'unknown',
                    ai_model_tag TEXT,
                    ai_checked_at TEXT,
                    capabilities_json TEXT NOT NULL DEFAULT '[]',
                    first_seen TEXT NOT NULL,
                    last_seen TEXT,
                    last_connected TEXT,
                    last_read TEXT,
                    connection_count INTEGER NOT NULL DEFAULT 0,
                    active INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS connections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    outcome TEXT NOT NULL,
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
                    at TEXT NOT NULL,
                    temperature_c REAL,
                    humidity_percent REAL,
                    battery_percent REAL,
                    battery_mv INTEGER,
                    rssi INTEGER,
                    source TEXT NOT NULL DEFAULT 'gatt'
                );
                CREATE INDEX IF NOT EXISTS readings_device_time ON readings(device_id, at DESC);
                CREATE INDEX IF NOT EXISTS connections_device_time ON connections(device_id, started_at DESC);
            """)
            self._ensure_columns(db)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _ensure_columns(db):
        # Keep local registries created by earlier development runs readable.
        columns = {r['name'] for r in db.execute('PRAGMA table_info(devices)')}
        additions = {
            'battery_mv': 'INTEGER',
            'last_rssi': 'INTEGER',
        }
        for name, declaration in additions.items():
            if name not in columns:
                db.execute(f'ALTER TABLE devices ADD COLUMN {name} {declaration}')

    def list_devices(self):
        with self._connect() as db:
            rows = db.execute('SELECT * FROM devices WHERE active=1 ORDER BY alias COLLATE NOCASE, first_seen').fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item['capabilities'] = json.loads(item.pop('capabilities_json') or '[]')
                item['recent_readings'] = [dict(x) for x in db.execute(
                    'SELECT at, temperature_c, humidity_percent, battery_percent, battery_mv, rssi FROM readings WHERE device_id=? ORDER BY at DESC LIMIT 60',
                    (item['id'],)).fetchall()]
                latest=item['recent_readings'][0] if item['recent_readings'] else {}
                item.update({key:latest.get(key) for key in ('temperature_c','humidity_percent','battery_percent','battery_mv','rssi')})
                item['recent_connections'] = [dict(x) for x in db.execute(
                    'SELECT started_at, ended_at, outcome, error FROM connections WHERE device_id=? ORDER BY id DESC LIMIT 12',
                    (item['id'],)).fetchall()]
                result.append(item)
            return result

    def most_recently_connected(self):
        """Return the most recently used saved device, or newest saved entry as a fallback."""
        with self._connect() as db:
            row=db.execute("""
                SELECT * FROM devices WHERE active=1
                ORDER BY (last_connected IS NULL), last_connected DESC, first_seen DESC, alias COLLATE NOCASE ASC
                LIMIT 1
            """).fetchone()
            return dict(row) if row else None

    def get(self, device_id):
        with self._connect() as db:
            row = db.execute('SELECT * FROM devices WHERE id=? AND active=1', (device_id,)).fetchone()
            return dict(row) if row else None

    def by_address(self, address):
        with self._connect() as db:
            row = db.execute('SELECT * FROM devices WHERE address=? AND active=1', (address.upper(),)).fetchone()
            return dict(row) if row else None

    def save(self, alias, address, details=None, device_kind='unknown', ai_status='unknown',
             ai_model_tag=None, capabilities=None, rssi=None):
        details = details or {}
        at = now()
        with self._connect() as db:
            existing = db.execute('SELECT id FROM devices WHERE address=?', (address.upper(),)).fetchone()
            device_id = existing['id'] if existing else str(uuid.uuid4())
            db.execute("""
                INSERT INTO devices(id,alias,address,name,model,hardware,firmware,manufacturer,
                    device_kind,ai_status,ai_model_tag,ai_checked_at,capabilities_json,first_seen,
                    last_seen,last_connected,last_read,battery_mv,last_rssi,active)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)
                ON CONFLICT(address) DO UPDATE SET
                    alias=excluded.alias, name=COALESCE(excluded.name,devices.name),
                    model=COALESCE(excluded.model,devices.model), hardware=COALESCE(excluded.hardware,devices.hardware),
                    firmware=COALESCE(excluded.firmware,devices.firmware), manufacturer=COALESCE(excluded.manufacturer,devices.manufacturer),
                    device_kind=excluded.device_kind, ai_status=excluded.ai_status,
                    ai_model_tag=excluded.ai_model_tag, ai_checked_at=excluded.ai_checked_at,
                    capabilities_json=excluded.capabilities_json, last_seen=excluded.last_seen,
                    last_read=COALESCE(excluded.last_read,devices.last_read),
                    battery_mv=COALESCE(excluded.battery_mv,devices.battery_mv),
                    last_rssi=COALESCE(excluded.last_rssi,devices.last_rssi), active=1
            """, (device_id, alias.strip(), address.upper(), details.get('name'), details.get('model'),
                  details.get('hardware'), details.get('firmware'), details.get('manufacturer'),
                  device_kind, ai_status, ai_model_tag, at if ai_status != 'unknown' else None,
                  json.dumps(capabilities or [], ensure_ascii=False), at, at, None,
                  details.get('updated_at'), details.get('battery_mv'), rssi))
            row = db.execute('SELECT id FROM devices WHERE address=?', (address.upper(),)).fetchone()
            return row['id']

    def update_identity(self, device_id, address, details, device_kind, ai_status,
                        ai_model_tag=None, capabilities=None, rssi=None):
        at = details.get('updated_at') or now()
        with self._connect() as db:
            db.execute("""
                UPDATE devices SET name=?,model=?,hardware=?,firmware=?,manufacturer=?,
                    device_kind=?,ai_status=?,ai_model_tag=?,ai_checked_at=?,capabilities_json=?,
                    last_seen=?,last_read=?,battery_mv=?,last_rssi=? WHERE id=? AND address=?
            """, (details.get('name'), details.get('model'), details.get('hardware'),
                  details.get('firmware'), details.get('manufacturer'), device_kind, ai_status,
                  ai_model_tag, at if ai_status != 'unknown' else None,
                  json.dumps(capabilities or [], ensure_ascii=False), at, details.get('updated_at'),
                  details.get('battery_mv'), rssi, device_id, address.upper()))

    def clear_all(self):
        """Delete every saved device and its associated local history atomically."""
        with self._connect() as db:
            db.execute('DELETE FROM readings')
            db.execute('DELETE FROM connections')
            db.execute('DELETE FROM devices')

    def forget(self, device_id):
        with self._connect() as db:
            cur = db.execute('UPDATE devices SET active=0 WHERE id=? AND active=1', (device_id,))
            return cur.rowcount == 1

    def connection_started(self, device_id):
        at = now()
        with self._connect() as db:
            cur = db.execute('INSERT INTO connections(device_id,started_at,outcome) VALUES(?,?,?)',
                             (device_id, at, 'connecting'))
            db.execute('UPDATE devices SET last_connected=?,connection_count=connection_count+1 WHERE id=?',
                       (at, device_id))
            return cur.lastrowid, at

    def connection_finished(self, connection_id, outcome, error=None):
        with self._connect() as db:
            db.execute('UPDATE connections SET ended_at=?,outcome=?,error=? WHERE id=?',
                       (now(), outcome, error[:240] if error else None, connection_id))

    def record_reading(self, device_id, details, rssi=None, source='gatt'):
        at = details.get('updated_at') or now()
        with self._connect() as db:
            db.execute('INSERT INTO readings(device_id,at,temperature_c,humidity_percent,battery_percent,battery_mv,rssi,source) VALUES(?,?,?,?,?,?,?,?)',
                       (device_id, at, details.get('temperature_c'), details.get('humidity_percent'),
                        details.get('battery_percent'), details.get('battery_mv'), rssi, source))
            db.execute('UPDATE devices SET last_seen=?,last_read=?,battery_mv=COALESCE(?,battery_mv),last_rssi=COALESCE(?,last_rssi) WHERE id=?',
                       (at, at, details.get('battery_mv'), rssi, device_id))
            # Bound the local database while retaining a useful per-device timeline.
            db.execute('DELETE FROM readings WHERE device_id=? AND id NOT IN (SELECT id FROM readings WHERE device_id=? ORDER BY id DESC LIMIT 5000)',
                       (device_id, device_id))
