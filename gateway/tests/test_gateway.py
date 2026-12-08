import base64
import hashlib
import json
import queue
import re
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gateway.core import Store, State, validate_telemetry, validate_command, verify_firmware, upload_firmware
from gateway.bridge import DemoBridge, SerialBridge
from gateway.cloud import Cloud, execute_command
from gateway.main import make_server

SAMPLE = {'type': 'telemetry', 'temperature': 28.2, 'humidity': 70.0, 'soil_moisture': 25}


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'test.sqlite3')
        self.state = State(self.store)
        self.stop = threading.Event()

    def tearDown(self):
        self.stop.set()
        self.store.close()
        self.tmp.cleanup()

    def ready(self):
        self.state.serial_online = True
        self.state.receive(SAMPLE)
        self.state.receive({'type': 'state', 'sensor_online': True, 'pump': False, 'fan': False})

    def test_telemetry_rejects_nan_bool_and_out_of_range(self):
        for key, bad in [('temperature', float('nan')), ('humidity', True),
                         ('soil_moisture', 101), ('temperature', -41), ('humidity', '50')]:
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                validate_telemetry({**SAMPLE, key: bad})

    def test_only_boolean_actuator_commands(self):
        for value in ('true', 1, None, {'enabled': True}):
            with self.assertRaises(ValueError): validate_command('setPump', value)
        with self.assertRaises(ValueError): validate_command('reboot', None)

    def test_outbox_survives_restart_and_does_not_delete_before_ack(self):
        path = Path(self.tmp.name)/'durable.sqlite3'
        a = Store(path); a.append({'temperature': 28}, ts=123); row = a.pending(); a.close()
        b = Store(path)
        self.assertEqual(row, b.pending())
        b.delivered(row[0]); self.assertIsNone(b.pending()); b.close()

    def test_bounded_outbox_records_overflow(self):
        store = Store(Path(self.tmp.name)/'bounded.sqlite3', limit=2)
        for n in range(4): store.append({'n': n})
        self.assertEqual(store.count(), 2); self.assertEqual(store.dropped, 2)
        self.assertEqual(json.loads(store.pending()[1])['values']['n'], 2); store.close()

    def test_stale_sensor_blocks_on_but_allows_off(self):
        self.ready()
        bridge = DemoBridge({}, self.state, self.stop)
        self.assertTrue(execute_command(self.state, bridge, 'setPump', True)['ok'])
        self.state.sensor_seen -= 16
        self.assertFalse(execute_command(self.state, bridge, 'setPump', True)['ok'])
        self.assertTrue(execute_command(self.state, bridge, 'allOff')['ok'])

    def test_disconnected_node_never_reports_sensor_online(self):
        self.ready(); self.state.node_seen -= 5
        self.assertFalse(self.state.snapshot()['sensor_online'])

    def test_ota_verify_rejects_corruption_size_algorithm_and_target(self):
        data = b'\xe9'+bytes(range(255))*8
        metadata = {'fw_title': 'greenhouse-node2', 'fw_version': '1.0.1', 'fw_size': len(data),
                    'fw_checksum_algorithm': 'SHA256', 'fw_checksum': hashlib.sha256(data).hexdigest()}
        verify_firmware(data, metadata, 'greenhouse-node2')
        for change in [{'fw_size': len(data)+1}, {'fw_checksum': '0'*64},
                       {'fw_checksum_algorithm': 'MD5'}, {'fw_title': 'node1'}]:
            with self.assertRaises(ValueError): verify_firmware(data, {**metadata, **change}, 'greenhouse-node2')
        with self.assertRaises(ValueError): verify_firmware(b'x'+data[1:], metadata, 'greenhouse-node2')

    def test_ota_wire_format_has_auth_hash_exact_application_binary(self):
        captured = {}
        class Device(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                captured.update(headers=dict(self.headers), body=self.rfile.read(int(self.headers['Content-Length'])))
                self.send_response(200); self.end_headers(); self.wfile.write(b'{"accepted":true}')
        server = ThreadingHTTPServer(('127.0.0.1', 0), Device)
        thread = threading.Thread(target=server.serve_forever); thread.start()
        data = b'\xe9'+b'fake-test-binary'*40
        metadata = {'fw_title': 'greenhouse-node2', 'fw_version': '1.0.1', 'fw_size': len(data),
                    'fw_checksum_algorithm': 'SHA256', 'fw_checksum': hashlib.sha256(data).hexdigest()}
        try:
            upload_firmware(data, {'base_url': f'http://127.0.0.1:{server.server_port}',
                                  'ota_password': 'test-password-123456', 'firmware_title': 'greenhouse-node2'}, metadata)
            self.assertIn(data, captured['body'])
            self.assertEqual(captured['headers']['X-Sha256'], metadata['fw_checksum'])
            self.assertEqual(captured['headers']['Authorization'], 'Basic '+base64.b64encode(b'admin:test-password-123456').decode())
        finally:
            server.shutdown(); server.server_close(); thread.join()

    def test_http_dashboard_command_csrf_csv_and_stale_rejection(self):
        self.ready()
        bridge = DemoBridge({}, self.state, self.stop)
        server = make_server(self.state, bridge, 0)
        thread = threading.Thread(target=server.serve_forever); thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            html = urlopen(base).read().decode()
            csrf = re.search("const csrf='([^']+)'", html)[1]
            payload = json.dumps({'method': 'setPump', 'params': True}).encode()
            with self.assertRaises(HTTPError) as denied:
                urlopen(Request(base+'/api/command', data=payload, headers={'Content-Type': 'application/json'}))
            self.assertEqual(denied.exception.code, 403)
            req = Request(base+'/api/command', data=payload, headers={'Content-Type': 'application/json', 'X-CSRF-Token': csrf})
            self.assertTrue(json.load(urlopen(req))['pump'])
            self.state.sensor_seen -= 20
            with self.assertRaises(HTTPError) as stale: urlopen(req)
            self.assertEqual(stale.exception.code, 409)
            csv = urlopen(base+'/api/history.csv').read().decode()
            self.assertIn('rtt_ms', csv); self.assertIn('setPump', csv)
            with self.assertRaises(HTTPError):
                urlopen(Request(base+'/api/state', headers={'Host': 'attacker.example'}))
        finally:
            server.shutdown(); server.server_close(); thread.join()

    def test_serial_roundtrip_routes_ack_not_other_messages(self):
        incoming = queue.Queue()
        class FakeSerial:
            is_open = True
            def __init__(self, *args, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *_): self.is_open = False
            def write(self, raw):
                command = json.loads(raw)
                if command['method'] != 'heartbeat':
                    incoming.put((json.dumps({'type': 'ack', 'id': command['id'], 'ok': True, 'pump': True})+'\n').encode())
            def read(self, size):
                try: return incoming.get(timeout=.02)
                except queue.Empty: return b''
        fake_module = types.SimpleNamespace(Serial=FakeSerial, SerialException=OSError)
        bridge = SerialBridge({'port': 'TEST'}, self.state, self.stop)
        with patch.dict('sys.modules', {'serial': fake_module}):
            thread = threading.Thread(target=bridge.run); thread.start()
            try:
                deadline = time.monotonic()+1
                while bridge.port is None and time.monotonic()<deadline: time.sleep(.01)
                result = bridge.command('setPump', True)
                self.assertTrue(result['ok']); self.assertIn('rtt_ms', result)
                self.assertEqual(bridge.pending, {})
            finally: self.stop.set(); thread.join(2)

    def test_mqtt_topics_shared_partial_updates_and_invalid_rpc(self):
        config = {'coreiot': {'enabled': True}, 'node2': {}}
        cloud = Cloud(config, self.state, DemoBridge({}, self.state, self.stop), self.stop)
        published = []
        class Client:
            def publish(self, topic, payload, qos): published.append((topic, json.loads(payload), qos))
            def subscribe(self, topics): self.topics = topics
        client = Client(); cloud.client = client
        cloud.on_connect(client, None, None, 0, None)
        self.assertIn(('v1/devices/me/rpc/request/+',1), client.topics)
        for payload in [{'fw_title': 'greenhouse-node2'}, {'shared': {'fw_version': '1.0.1'}}]:
            cloud.on_message(client, None, types.SimpleNamespace(topic='v1/devices/me/attributes', payload=json.dumps(payload).encode()))
        self.assertEqual(cloud.targets['fw_version'], '1.0.1')
        cloud.on_message(client, None, types.SimpleNamespace(topic='v1/devices/me/rpc/request/7', payload=b'{"method":"bad"}', retain=False))
        worker = threading.Thread(target=cloud.command_worker); worker.start()
        try:
            deadline=time.monotonic()+1
            while not any(t.endswith('/7') for t,_,_ in published) and time.monotonic()<deadline: time.sleep(.01)
            response=[v for t,v,_ in published if t.endswith('/7')][0]
            self.assertFalse(response['ok']); self.assertEqual(response['error'], 'unknown_method')
        finally: self.stop.set(); worker.join(2)

    def test_demo_disables_cloud_even_if_enabled(self):
        state = State(self.store, demo=True)
        cloud = Cloud({'coreiot': {'enabled': True}, 'node2': {}}, state, None, self.stop)
        cloud.start(); self.assertIsNone(cloud.client)

    def test_ota_success_requires_observed_new_boot_version(self):
        data=b'\xe9'+b'0'*100
        target={'fw_title':'greenhouse-node2','fw_version':'1.0.1','fw_size':len(data),
                'fw_checksum_algorithm':'SHA256','fw_checksum':hashlib.sha256(data).hexdigest()}
        cloud=Cloud({'coreiot':{'http_base_url':'https://example.invalid','token':'test'},
                     'node2':{'firmware_title':'greenhouse-node2'}}, self.state, None, self.stop)
        with patch('gateway.cloud.http_read',return_value=data), patch('gateway.cloud.upload_firmware'), \
             patch.object(self.state,'snapshot',return_value={'node_online':True,'node':{
                 'current_fw_title':'greenhouse-node2','current_fw_version':'1.0.1'}}):
            cloud.perform_ota(target)
        self.assertEqual(self.state.ota_state,'UPDATED')

    def test_ota_upload_acceptance_without_confirmed_boot_is_failure(self):
        data=b'\xe9'+b'0'*100
        target={'fw_title':'greenhouse-node2','fw_version':'1.0.1','fw_size':len(data),
                'fw_checksum_algorithm':'SHA256','fw_checksum':hashlib.sha256(data).hexdigest()}
        cloud=Cloud({'coreiot':{'http_base_url':'https://example.invalid'},
                     'node2':{'firmware_title':'greenhouse-node2'}}, self.state, None, self.stop)
        self.stop.set()
        with patch('gateway.cloud.http_read',return_value=data), patch('gateway.cloud.upload_firmware'):
            cloud.perform_ota(target)
        self.assertEqual(self.state.ota_state,'FAILED')
        self.assertIn('not_confirmed', self.state.ota_error)

    def test_cloud_http_exception_does_not_leak_token(self):
        cloud=Cloud({'coreiot':{'http_base_url':'https://example.invalid','token':'SECRET_TOKEN'},
                     'node2':{}}, self.state, None, self.stop)
        with patch('gateway.cloud.http_read',side_effect=HTTPError('https://x/SECRET_TOKEN',401,'Unauthorized',None,None)):
            cloud.perform_ota({'fw_title':'greenhouse-node2','fw_version':'1.0.1'})
        self.assertEqual(self.state.ota_error, 'HTTPError')
        self.assertNotIn('SECRET_TOKEN', json.dumps(self.store.history()))


if __name__ == '__main__': unittest.main()
