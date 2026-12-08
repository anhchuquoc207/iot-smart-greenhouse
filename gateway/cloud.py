"""CoreIOT device MQTT API adapter and shared-attribute OTA coordinator.

One logical CoreIOT device represents node 2 and its attached sensor stream.
This implements T08, not the optional T15 gateway synchronization API.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
from urllib.parse import quote, urlencode, urlsplit

from .core import compact, http_read, upload_firmware, verify_firmware

FW_KEYS = 'fw_title,fw_version,fw_size,fw_checksum,fw_checksum_algorithm'


class Cloud:
    def __init__(self, config, state, bridge, stop):
        self.config, self.state, self.bridge, self.stop = config, state, bridge, stop
        self.settings = config['coreiot']
        self.token = os.environ.get('COREIOT_TOKEN') or self.settings.get('token', '')
        self.client = None
        self.targets = {}
        self.target_lock = threading.Lock()
        self.commands = queue.Queue(maxsize=100)
        self.rpc_results = {}
        self.last_attempt = ('', 0.0)

    def start(self):
        if self.state.demo or not self.settings.get('enabled'):
            return
        if not self.token or 'YOUR_' in self.settings['host']:
            raise ValueError('configure CoreIOT host and COREIOT_TOKEN before enabling cloud')
        import paho.mqtt.client as mqtt
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id='greenhouse-pc-'+os.urandom(4).hex())
        self.client.username_pw_set(self.token)
        if self.settings.get('tls', True):
            self.client.tls_set(ca_certs=self.settings.get('ca_file') or None)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.max_queued_messages_set(100)
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_message = self.on_message
        self.client.connect_async(self.settings['host'], self.settings.get('port', 8883), 30)
        self.client.loop_start()
        for target in (self.publish_worker, self.command_worker, self.ota_worker):
            threading.Thread(target=target, daemon=True).start()

    def publish(self, topic, value):
        if self.client:
            return self.client.publish(topic, compact(value), qos=1)

    def on_connect(self, client, userdata, flags, reason, properties):
        self.state.cloud_online = reason == 0
        if reason != 0:
            return
        client.subscribe([('v1/devices/me/rpc/request/+', 1),
                          ('v1/devices/me/attributes', 1),
                          ('v1/devices/me/attributes/response/+', 1)])
        self.publish('v1/devices/me/attributes/request/1', {'sharedKeys': FW_KEYS})
        self.publish('v1/devices/me/attributes', {'gateway_software': 'member2-python-1.0',
                                                'firmware_target': 'greenhouse-node2'})

    def on_disconnect(self, client, userdata, flags, reason, properties):
        self.state.cloud_online = False

    def on_message(self, client, userdata, message):
        try:
            value = json.loads(message.payload)
            if not isinstance(value, dict):
                raise ValueError('JSON object required')
            if message.topic.startswith('v1/devices/me/rpc/request/'):
                request_id = message.topic.rsplit('/', 1)[1]
                try:
                    if message.retain:
                        self.publish('v1/devices/me/rpc/response/'+request_id, {'ok': False, 'error': 'retained_rpc_rejected'})
                        return
                    self.commands.put_nowait((request_id, value, time.monotonic()))
                except queue.Full:
                    self.publish('v1/devices/me/rpc/response/'+request_id, {'ok': False, 'error': 'gateway_busy'})
            elif message.topic.startswith('v1/devices/me/attributes'):
                shared = value.get('shared', value)
                if isinstance(shared, dict):
                    with self.target_lock:
                        self.targets.update({k: v for k, v in shared.items() if k in FW_KEYS.split(',')})
        except (ValueError, UnicodeError, TypeError):
            self.state.store.event('cloud', {'error': 'invalid_message'})

    def command_worker(self):
        # Never block the MQTT network thread waiting for USB acknowledgement.
        while not self.stop.is_set():
            try: request_id, command, enqueued = self.commands.get(timeout=.5)
            except queue.Empty: continue
            # Don't execute commands retained during a disconnected cloud session.
            if not self.state.cloud_online:
                continue
            if request_id in self.rpc_results:
                result = self.rpc_results[request_id]
            elif time.monotonic()-enqueued > 5:
                result = {'ok': False, 'error': 'rpc_expired_in_gateway_queue'}
            else:
                result = execute_command(self.state, self.bridge, command.get('method'), command.get('params'))
                self.rpc_results[request_id] = result
                if len(self.rpc_results) > 256:
                    self.rpc_results.pop(next(iter(self.rpc_results)))
            self.publish('v1/devices/me/rpc/response/'+request_id, result)

    def publish_worker(self):
        last_state = 0
        while not self.stop.is_set():
            if self.state.cloud_online:
                if time.monotonic()-last_state >= 5:
                    snapshot = self.state.snapshot()
                    node = snapshot['node']
                    self.state.store.append({'pump': node.get('pump', False), 'fan': node.get('fan', False),
                                             'sensor_online': snapshot['sensor_online'],
                                             'node_online': snapshot['node_online'],
                                             'actuator_state_known': snapshot['node_online'],
                                             'current_fw_title': node.get('current_fw_title', ''),
                                             'current_fw_version': node.get('current_fw_version', '')})
                    last_state = time.monotonic()
                row = self.state.store.pending()
                if row:
                    try:
                        info = self.client.publish('v1/devices/me/telemetry', row[1], qos=1)
                        info.wait_for_publish(timeout=5)
                        if info.is_published():
                            self.state.store.delivered(row[0])
                            continue
                    except (RuntimeError, ValueError):
                        pass
            self.stop.wait(.25)

    def ota_worker(self):
        while not self.stop.wait(3):
            if not self.config['node2'].get('ota_enabled') or not self.state.cloud_online:
                continue
            with self.target_lock:
                target = self.targets.copy()
            if not all(k in target for k in FW_KEYS.split(',')):
                continue
            snapshot = self.state.snapshot()
            current = snapshot['node']
            if target.get('fw_title') != self.config['node2']['firmware_title']:
                continue
            if (current.get('current_fw_title'), current.get('current_fw_version')) == (target['fw_title'], target['fw_version']):
                continue
            if not snapshot['node_online'] or not current.get('ota_ready'):
                continue
            signature = compact(target)
            if self.last_attempt[0] == signature and time.monotonic()-self.last_attempt[1] < 60:
                continue
            self.last_attempt = signature, time.monotonic()
            self.perform_ota(target)

    def perform_ota(self, target):
        try:
            base = self.settings['http_base_url'].rstrip('/')
            parsed = urlsplit(base)
            if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.query or parsed.fragment or parsed.path:
                raise ValueError('CoreIOT firmware download requires HTTPS base URL')
            self.state.ota('DOWNLOADING')
            url = base+'/api/v1/'+quote(self.token, safe='')+'/firmware?'+urlencode(
                {'title': target['fw_title'], 'version': target['fw_version']})
            data = http_read(url, limit=0x1E0000)
            verify_firmware(data, target, self.config['node2']['firmware_title'])
            self.state.ota('DOWNLOADED')
            self.state.ota('VERIFIED')
            # Radio transfer starts only after the complete cloud package is verified.
            self.state.ota('UPDATING')
            upload_firmware(data, self.config['node2'], target)
            deadline = time.monotonic()+60
            while time.monotonic() < deadline and not self.stop.wait(.5):
                snapshot = self.state.snapshot()
                node = snapshot['node']
                if (snapshot['node_online'] and node.get('current_fw_title') == target['fw_title']
                        and node.get('current_fw_version') == target['fw_version']):
                    self.state.ota('UPDATED')
                    self.publish('v1/devices/me/attributes', {
                        'current_fw_title': target['fw_title'], 'current_fw_version': target['fw_version']})
                    return
            raise ValueError('reboot_version_not_confirmed_within_60s')
        except Exception as exc:
            # urllib error strings may include the access token URL. Record only safe codes.
            safe_error = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            self.state.ota('FAILED', safe_error)

    def close(self):
        if self.client:
            self.client.disconnect()
            self.client.loop_stop()


def execute_command(state, bridge, method, params=None):
    try:
        if method == 'getState':
            return {'ok': True, **state.snapshot()}
        snapshot = state.snapshot()
        if snapshot['ota_state'] in ('UPDATING',) and method != 'allOff':
            raise ValueError('ota_in_progress')
        if method in ('setPump', 'setFan') and params is True and not snapshot['sensor_online']:
            raise ValueError('sensor_or_gateway_stale')
        result = bridge.command(method, params)
    except (ValueError, ConnectionError, OSError) as exc:
        result = {'ok': False, 'error': str(exc)}
    state.store.event('command', {'method': method, 'params': params, **result})
    return result
