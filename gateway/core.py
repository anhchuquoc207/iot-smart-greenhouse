"""Validated USB protocol, persistent telemetry outbox and board-reported OTA state."""
from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
OTA_STATES = {'IDLE', 'DOWNLOADING', 'DOWNLOADED', 'VERIFIED', 'UPDATING', 'UPDATED', 'FAILED'}
OTA_ACTIVE = {'DOWNLOADING', 'DOWNLOADED', 'VERIFIED', 'UPDATING'}


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def validate_telemetry(value):
    result = {}
    for key, low, high in [('temperature', -40, 85), ('humidity', 0, 100),
                           ('soil_moisture', 0, 100)]:
        number = value.get(key)
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            raise ValueError(f'{key}: number required')
        if not math.isfinite(number) or not low <= number <= high:
            raise ValueError(f'{key}: out of range')
        result[key] = number
    for key in ('sensor_mac', 'seq', 'node_uptime_ms'):
        if key in value:
            result[key] = value[key]
    return result


def validate_command(method, params):
    if method in ('setPump', 'setFan'):
        if type(params) is not bool:
            raise ValueError('params must be JSON true or false')
    elif method not in ('allOff', 'getState', 'checkOta'):
        raise ValueError('unknown_method')


class Store:
    """Single SQLite lock; separate history/outbox, QoS 1 at-least-once delivery."""
    def __init__(self, path, limit=10000):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, payload TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, payload TEXT)')
        self.limit = limit
        self.dropped = 0

    def append(self, values, ts=None):
        ts = ts if ts is not None else int(time.time()*1000)
        payload = compact({'ts': ts, 'values': values})
        with self.lock, self.db:
            self.db.execute('INSERT INTO outbox(payload) VALUES(?)', (payload,))
            count = self.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0]
            overflow = max(0, count-self.limit)
            if overflow:
                self.db.execute('DELETE FROM outbox WHERE id IN (SELECT id FROM outbox ORDER BY id LIMIT ?)', (overflow,))
                self.dropped += overflow
        self.event('telemetry', values, ts)

    def event(self, kind, value, ts=None):
        with self.lock, self.db:
            self.db.execute('INSERT INTO history(ts,kind,payload) VALUES(?,?,?)',
                            (ts or int(time.time()*1000), kind, compact(value)))
            self.db.execute('DELETE FROM history WHERE id <= (SELECT COALESCE(MAX(id),0)-5000 FROM history)')

    def pending(self):
        with self.lock:
            return self.db.execute('SELECT id,payload FROM outbox ORDER BY id LIMIT 1').fetchone()

    def delivered(self, ident):
        with self.lock, self.db:
            self.db.execute('DELETE FROM outbox WHERE id=?', (ident,))

    def count(self):
        with self.lock:
            return self.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0]

    def history(self, limit=120):
        with self.lock:
            rows = self.db.execute('SELECT ts,kind,payload FROM history ORDER BY id DESC LIMIT ?',
                                   (min(max(limit, 1), 5000),)).fetchall()
        return [{'ts': ts, 'kind': kind, **json.loads(payload)} for ts, kind, payload in reversed(rows)]

    def close(self):
        with self.lock:
            self.db.close()


class State:
    def __init__(self, store, demo=False):
        self.lock = threading.RLock()
        self.store = store
        self.demo = demo
        self.telemetry = {}
        self.node = {}
        self.node_seen = self.sensor_seen = 0.0
        self.serial_online = self.cloud_online = False
        self.ota_state = 'IDLE'
        self.ota_error = ''

    def receive(self, message):
        kind = message.get('type')
        with self.lock:
            if kind == 'telemetry':
                self.telemetry = validate_telemetry(message)
                self.sensor_seen = time.monotonic()
                self.store.append({**self.telemetry, 'data_source': 'simulation' if self.demo else 'espnow'})
            elif kind == 'state':
                self.node = message.copy()
                self.node_seen = time.monotonic()
                if message.get('fw_state') in OTA_STATES:
                    self.ota_state = message['fw_state']
                    self.ota_error = message.get('fw_error', '')
            elif kind in ('warning', 'fatal', 'ota'):
                self.store.event(kind, message)
                if kind == 'ota' and message.get('state') in OTA_STATES:
                    self.ota_state = message['state']
                    self.ota_error = message.get('error', '')

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            age = now-self.sensor_seen if self.sensor_seen else None
            node_online = self.serial_online and bool(self.node_seen) and now-self.node_seen < 4
            return {'demo': self.demo, 'telemetry': self.telemetry.copy(), 'node': self.node.copy(),
                    'serial_online': self.serial_online, 'node_online': node_online,
                    'sensor_online': bool(node_online and age is not None and age < 15 and self.node.get('sensor_online')),
                    'sensor_age_s': round(age, 1) if age is not None else None,
                    'cloud_online': self.cloud_online, 'outbox_count': self.store.count(),
                    'outbox_dropped': self.store.dropped,
                    'ota_state': self.ota_state, 'ota_error': self.ota_error}


def validate_coreiot_origin(value):
    """HTTPS origin only; firmware constructs paths itself and never follows redirects."""
    if not isinstance(value, str):
        raise ValueError('CoreIOT URL must be a string')
    value = value.rstrip('/')
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError('invalid CoreIOT port') from exc
    if (len(value)>200 or parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment
            or any(c.isspace() for c in value) or ':' in parsed.hostname
            or not all(c.isascii() and (c.isalnum() or c in '.-') for c in parsed.hostname)
            or not parsed.hostname[0].isalnum() or not parsed.hostname[-1].isalnum()
            or '..' in parsed.hostname or port == 0):
        raise ValueError('use an HTTPS origin, e.g. https://app.coreiot.io')
    return value
