"""Serial command acknowledgement and explicit, offline-only simulator."""
from __future__ import annotations

import json
import math
import queue
import threading
import time
import uuid

from .core import compact, validate_command


class SerialBridge:
    def __init__(self, config, state, stop):
        self.config, self.state, self.stop = config, state, stop
        self.write_lock = threading.RLock()
        self.pending_lock = threading.RLock()
        self.pending = {}
        self.port = None

    def send(self, value):
        with self.write_lock:
            if not self.port or not self.port.is_open:
                raise ConnectionError('serial_disconnected')
            self.port.write((compact(value)+'\n').encode())

    def command(self, method, params=None):
        validate_command(method, params)
        ident = uuid.uuid4().hex[:12]
        waiter = queue.Queue(maxsize=1)
        start = time.monotonic()
        with self.pending_lock:
            self.pending[ident] = waiter
        try:
            self.send({'id': ident, 'method': method, 'params': params})
            try:
                reply = waiter.get(timeout=4)
            except queue.Empty:
                # A timeout means UNKNOWN outcome. Never claim actuator success.
                return {'ok': False, 'error': 'ack_timeout_outcome_unknown', 'id': ident}
            reply['rtt_ms'] = round((time.monotonic()-start)*1000, 2)
            return reply
        finally:
            with self.pending_lock:
                self.pending.pop(ident, None)

    def run(self):
        import serial
        while not self.stop.is_set():
            try:
                with serial.Serial(self.config['port'], self.config.get('baudrate', 115200),
                                   timeout=.15, write_timeout=1) as connection:
                    with self.write_lock:
                        self.port = connection
                    self.state.serial_online = True
                    last_beat = 0
                    buffer = bytearray()
                    while not self.stop.is_set():
                        if time.monotonic()-last_beat >= 2:
                            self.send({'method': 'heartbeat', 'unix_time': int(time.time())})
                            last_beat = time.monotonic()
                        chunk = connection.read(512)
                        buffer.extend(chunk)
                        if len(buffer) > 16384:
                            buffer.clear()
                            continue
                        while b'\n' in buffer:
                            raw, _, remainder = buffer.partition(b'\n')
                            buffer = bytearray(remainder)
                            try:
                                message = json.loads(raw)
                                if not isinstance(message, dict):
                                    continue
                                if message.get('type') == 'ack':
                                    with self.pending_lock:
                                        waiter = self.pending.get(message.get('id'))
                                    if waiter:
                                        try: waiter.put_nowait(message)
                                        except queue.Full: pass
                                else:
                                    self.state.receive(message)
                            except (ValueError, UnicodeError, TypeError):
                                continue
            except (serial.SerialException, OSError):
                self.state.store.event('serial', {'status': 'disconnected'})
            finally:
                self.state.serial_online = False
                with self.write_lock:
                    self.port = None
            self.stop.wait(2)


class DemoBridge:
    def __init__(self, config, state, stop):
        self.state, self.stop = state, stop
        self.lock = threading.RLock()
        self.pump = self.fan = False
        self.pump_start = 0
        self.paused = False
        self.seq = 0

    def report(self):
        self.state.receive({'type': 'state', 'pump': self.pump, 'fan': self.fan,
                            'sensor_online': not self.paused, 'maintenance': False,
                            'current_fw_title': 'greenhouse-node2', 'current_fw_version': 'SIMULATION',
                            'ota_ready': False, 'ip': '', 'reason': 'simulated'})

    def command(self, method, params=None):
        validate_command(method, params)
        with self.lock:
            if method == 'checkOta':
                return {'ok': False, 'error': 'ota_disabled_in_simulation'}
            if method in ('setPump', 'setFan'):
                if params and not self.state.snapshot()['sensor_online']:
                    return {'ok': False, 'error': 'sensor_or_gateway_stale'}
                if method == 'setPump':
                    if params and not self.pump: self.pump_start = time.monotonic()
                    self.pump = params
                else: self.fan = params
            elif method == 'allOff': self.pump = self.fan = False
            self.report()
            return {'ok': True, 'pump': self.pump, 'fan': self.fan, 'rtt_ms': 0, 'simulated': True}

    def run(self):
        self.state.serial_online = True
        start = time.monotonic()
        while not self.stop.is_set():
            with self.lock:
                t = time.monotonic()-start
                if not self.paused:
                    self.seq += 1
                    self.state.receive({'type': 'telemetry', 'temperature': round(28+3*math.sin(t/18), 1),
                                        'humidity': round(65+8*math.sin(t/23), 1),
                                        'soil_moisture': round(40+15*math.sin(t/30), 1), 'seq': self.seq})
                if self.paused: self.pump = self.fan = False
                if self.pump and time.monotonic()-self.pump_start >= 30: self.pump = False
                self.report()
            self.stop.wait(1)
        self.state.serial_online = False
