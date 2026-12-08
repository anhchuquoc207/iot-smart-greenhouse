"""Validated protocol, persistent telemetry outbox, and OTA transport."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler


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
    elif method not in ('allOff', 'getState'):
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
            elif kind in ('warning', 'fatal', 'ota'):
                self.store.event(kind, message)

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

    def ota(self, status, error=''):
        with self.lock:
            self.ota_state, self.ota_error = status, error
        self.store.append({'fw_state': status, **({'fw_error': error} if error else {})})


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('HTTP redirects disabled for firmware/credentials')


def http_read(url, *, data=None, headers=None, limit=2*1024*1024, timeout=60):
    # Never send credentials through a proxy or follow a redirect to another host.
    from urllib.request import ProxyHandler
    request = Request(url, data=data, headers=headers or {})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout) as response:
        result = response.read(limit+1)
        if len(result) > limit:
            raise ValueError('HTTP response exceeds size limit')
        return result


def verify_firmware(data, metadata, title):
    if metadata.get('fw_title') != title:
        raise ValueError('wrong firmware target title')
    if str(metadata.get('fw_checksum_algorithm', '')).replace('-', '').upper() != 'SHA256':
        raise ValueError('select SHA256 for the CoreIOT OTA package')
    size = metadata.get('fw_size')
    if isinstance(size, bool) or not isinstance(size, int) or size != len(data):
        raise ValueError('firmware size mismatch')
    if not 32 <= len(data) <= 0x1E0000 or data[0] != 0xE9:
        raise ValueError('not an ESP32 application .bin or too large')
    expected = str(metadata.get('fw_checksum', '')).lower()
    if len(expected) != 64 or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('firmware SHA256 mismatch')


def upload_firmware(data, node_config, metadata):
    verify_firmware(data, metadata, node_config['firmware_title'])
    base = node_config['base_url'].rstrip('/')
    url = urlsplit(base)
    if url.scheme != 'http' or not url.hostname or url.path or url.username or url.query or url.fragment:
        raise ValueError('node2.base_url must be http://LAN-IP[:port]')
    password = node_config['ota_password']
    if len(password) < 16:
        raise ValueError('node2 OTA password must contain at least 16 characters')
    auth = base64.b64encode(f"{node_config.get('ota_username', 'admin')}:{password}".encode()).decode()
    boundary = 'Greenhouse'+uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="firmware"; '
            'filename="firmware.bin"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
    body += data+f'\r\n--{boundary}--\r\n'.encode()
    headers = {'Authorization': 'Basic '+auth, 'Content-Type': 'multipart/form-data; boundary='+boundary,
               'X-SHA256': metadata['fw_checksum'], 'X-Firmware-Size': str(len(data)),
               'X-Firmware-Title': metadata['fw_title']}
    result = json.loads(http_read(base+'/update', data=body, headers=headers, limit=4096))
    if result.get('accepted') is not True:
        raise ValueError('device did not accept OTA')
    return result
