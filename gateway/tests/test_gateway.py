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

from gateway.core import Store, State, validate_telemetry, validate_command, validate_coreiot_origin
from gateway.provision import network_command, provision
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

    def test_https_origin_validation(self):
        self.assertEqual(validate_coreiot_origin('https://app.coreiot.io/'), 'https://app.coreiot.io')
        self.assertEqual(validate_coreiot_origin('https://lab.example:8443'), 'https://lab.example:8443')
        for url in ['http://app.coreiot.io','https://','https://user@host','https://host/api',
                    'https://host?token=x','https://host#x','https://host:0','https://host:abc',
                    'https://host:65536','https://host name','https://host..name','https://-host',
                    'https://'+'a'*201]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_coreiot_origin(url)

    def test_provision_payload_contains_direct_server_credentials(self):
        command=network_command('lab','password','https://app.coreiot.io/','TEST_TOKEN',ident='cfg123')
        params=command['params']
        self.assertEqual(params['coreiot_url'],'https://app.coreiot.io')
        self.assertEqual(params['coreiot_token'],'TEST_TOKEN')
        self.assertTrue(params['ota_enabled'])
        self.assertEqual(params['configuration_id'],'cfg123')
        self.assertNotIn('ota_password',params)

    def test_wifi_only_provisioning_and_input_limits(self):
        command=network_command('lab','','','',False)
        self.assertFalse(command['params']['ota_enabled'])
        self.assertEqual(command['params']['coreiot_token'],'')
        for ssid, password, token in [('', '', 'x'),('a'*33,'','x'),('lab','a'*64,'x'),('lab','',''),('lab','','a'*257)]:
            with self.assertRaises(ValueError):
                network_command(ssid,password,'https://app.coreiot.io',token)
        with self.assertRaises(ValueError):
            network_command('ế'*11,'','https://app.coreiot.io','x') # UTF-8 exceeds 32 bytes.

    def test_provision_rejects_old_push_firmware_before_writing(self):
        writes=[]
        class OldBoard:
            is_open=True
            def __init__(self,*args,**kwargs): pass
            def readline(self): return b'{"type":"state","current_fw_version":"1.0.0"}\n'
            def write(self,data): writes.append(data)
            def close(self): self.is_open=False
        fake=types.SimpleNamespace(Serial=OldBoard,SerialException=OSError)
        with patch.dict('sys.modules',{'serial':fake}), self.assertRaisesRegex(ValueError,'2.0.0'):
            provision('TEST',network_command('lab','','https://app.coreiot.io','x'),lambda: None,1)
        self.assertEqual(writes,[])

    def test_provision_confirms_new_configuration_after_reboot_and_retries_busy(self):
        rows=queue.Queue(); writes=[]; saved=[]
        old={'type':'state','ota_mode':'coreiot_http_pull','configuration_id':'old','ota_busy':False}
        rows.put(old)
        class Board:
            is_open=True
            def __init__(self,*args,**kwargs): pass
            def readline(self):
                try: return (json.dumps(rows.get(timeout=.05))+'\n').encode()
                except queue.Empty: return b''
            def write(self,raw):
                value=json.loads(raw); writes.append(value)
                if len(writes)==1:
                    rows.put({'type':'ack','id':value['id'],'ok':False,'error':'ota_busy_try_again'})
                    rows.put(old)
                else:
                    rows.put({'type':'ack','id':value['id'],'ok':True})
                    rows.put({**old,'configuration_id':value['id'],'wifi_ready':True,'ota_configured':True})
            def close(self): self.is_open=False
        fake=types.SimpleNamespace(Serial=Board,SerialException=OSError)
        command=network_command('lab','','https://app.coreiot.io','x',ident='new-config')
        with patch.dict('sys.modules',{'serial':fake}):
            result=provision('TEST',command,lambda: saved.append(True),1)
        self.assertEqual(result['configuration_id'],'new-config')
        self.assertEqual(len(writes),2)
        self.assertTrue(saved)

    def test_ota_states_come_from_board_without_republishing_stale_progress(self):
        self.ready()
        initial=self.store.count()
        for phase in ['DOWNLOADING','DOWNLOADED','VERIFIED','UPDATING','UPDATED']:
            self.state.receive({'type':'ota','state':phase,'mode':'coreiot_http_pull'})
            self.assertEqual(self.state.snapshot()['ota_state'],phase)
        # The board reports these phases straight to CoreIOT by HTTPS. PC only records local history.
        self.assertEqual(self.store.count(),initial)
        self.state.receive({'type':'state','current_fw_version':'2.0.1','fw_state':'IDLE'})
        self.assertEqual(self.state.snapshot()['ota_state'],'IDLE') # New version alone is not an UPDATED event.

    def test_ota_maintenance_blocks_on_and_allows_emergency_all_off(self):
        self.ready()
        bridge=DemoBridge({},self.state,self.stop)
        self.state.node['maintenance']=True
        self.assertEqual(execute_command(self.state,bridge,'setPump',True)['error'],'ota_in_progress')
        self.assertTrue(execute_command(self.state,bridge,'allOff')['ok'])
        self.assertFalse(bridge.pump)

    def test_assigned_package_does_not_make_pc_transfer_firmware(self):
        calls=[]
        bridge=types.SimpleNamespace(command=lambda *args: calls.append(args))
        cloud=Cloud({'coreiot':{},'node2':{}},self.state,bridge,self.stop)
        message=types.SimpleNamespace(topic='v1/devices/me/attributes',
            payload=b'{"fw_title":"greenhouse-node2","fw_version":"2.0.1","fw_size":999}',retain=False)
        cloud.on_message(None,None,message)
        self.assertEqual(cloud.targets['fw_version'],'2.0.1')
        self.assertEqual(calls,[])
        self.assertEqual(self.store.count(),0)

    def test_simulation_cannot_start_ota(self):
        bridge=DemoBridge({},self.state,self.stop)
        self.assertEqual(bridge.command('checkOta')['error'],'ota_disabled_in_simulation')

    def test_embedded_public_ca_bundle_format_and_checksum(self):
        import struct
        certs=Path(__file__).resolve().parents[2]/'firmware/node_actuator/certs'
        data=(certs/'x509_crt_bundle.bin').read_bytes()
        info=json.loads((certs/'bundle-info.json').read_text())
        count=struct.unpack_from('>H',data)[0]; pos=2; subjects=[]
        for _ in range(count):
            name_len,key_len=struct.unpack_from('>HH',data,pos); pos+=4
            subjects.append(data[pos:pos+name_len]); pos+=name_len
            self.assertGreater(key_len,0); self.assertLessEqual(pos+key_len,len(data)); pos+=key_len
        self.assertEqual(pos,len(data)); self.assertEqual(subjects,sorted(subjects))
        self.assertEqual(count,info['roots'])
        self.assertEqual(hashlib.sha256(data).hexdigest(),info['sha256'])


if __name__ == '__main__': unittest.main()
