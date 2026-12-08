"""Real Paho client against a test-only MQTT 3.1.1 wire peer, not CoreIOT.

Exercises actual CONNECT/SUBSCRIBE/PUBLISH/PUBACK and cloud-to-serial dispatch.
The peer is deliberately minimal and is not a production MQTT broker.
"""
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path

from gateway.bridge import DemoBridge
from gateway.cloud import Cloud
from gateway.core import State, Store


def packet(header, body):
    size=len(body); encoded=bytearray([header])
    while True:
        digit=size%128; size//=128
        encoded.append(digit | (128 if size else 0))
        if not size: break
    return bytes(encoded)+body


class WirePeer:
    def __init__(self):
        self.server=socket.socket(); self.server.bind(('127.0.0.1',0)); self.server.listen()
        self.port=self.server.getsockname()[1]
        self.closed=threading.Event(); self.publications=[]; self.error=None
        self.thread=threading.Thread(target=self.run); self.thread.start()

    def run(self):
        connection=None
        try:
            self.server.settimeout(5); connection,_=self.server.accept(); connection.settimeout(.2)
            buffer=bytearray()
            while not self.closed.is_set():
                try: chunk=connection.recv(8192)
                except socket.timeout: continue
                if not chunk: break
                buffer.extend(chunk)
                while len(buffer)>1:
                    length=0; multiplier=1; offset=1; complete=False
                    while offset<len(buffer):
                        digit=buffer[offset]; offset+=1; length+=(digit&127)*multiplier; multiplier*=128
                        if digit<128: complete=True; break
                    if not complete or len(buffer)<offset+length: break
                    header=buffer[0]; body=bytes(buffer[offset:offset+length]); del buffer[:offset+length]
                    kind=header>>4
                    if kind==1: connection.sendall(b'\x20\x02\x00\x00')
                    elif kind==8:
                        # All three subscriptions request QoS1.
                        connection.sendall(packet(0x90,body[:2]+b'\x01\x01\x01'))
                        topic=b'v1/devices/me/rpc/request/42'
                        payload=b'{"method":"setPump","params":true}'
                        connection.sendall(packet(0x30,struct.pack('!H',len(topic))+topic+payload))
                    elif kind==3:
                        n=struct.unpack('!H',body[:2])[0]; topic=body[2:2+n].decode(); pos=2+n
                        qos=(header>>1)&3
                        if qos:
                            ident=body[pos:pos+2]; pos+=2
                            connection.sendall(packet(0x40,ident))
                        self.publications.append((topic,json.loads(body[pos:])))
                    elif kind==12: connection.sendall(b'\xd0\x00')
                    elif kind==14: return
        except Exception as exc:
            if not self.closed.is_set(): self.error=exc
        finally:
            if connection: connection.close()

    def close(self):
        self.closed.set(); self.server.close(); self.thread.join(6)


class MqttTransportTest(unittest.TestCase):
    def test_real_paho_qos1_telemetry_and_two_way_rpc(self):
        peer=WirePeer(); stop=threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'wire.sqlite3'); state=State(store)
            state.serial_online=True
            state.receive({'type':'telemetry','temperature':29,'humidity':60,'soil_moisture':20})
            state.receive({'type':'state','sensor_online':True,'pump':False,'fan':False})
            bridge=DemoBridge({},state,stop)
            cloud=Cloud({'coreiot':{'enabled':True,'host':'127.0.0.1','port':peer.port,'tls':False,'token':'TEST_ONLY'},
                         'node2':{'ota_enabled':False}},state,bridge,stop)
            try:
                cloud.start(); deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    if any(t.endswith('/42') for t,_ in peer.publications) and any(t.endswith('/telemetry') for t,_ in peer.publications): break
                    time.sleep(.02)
                self.assertIsNone(peer.error)
                replies=[p for t,p in peer.publications if t=='v1/devices/me/rpc/response/42']
                self.assertEqual(len(replies),1); self.assertTrue(replies[0]['ok']); self.assertTrue(replies[0]['pump'])
                telemetry=[p for t,p in peer.publications if t=='v1/devices/me/telemetry']
                self.assertTrue(any(p['values'].get('temperature')==29 for p in telemetry))
                deadline=time.monotonic()+1
                while store.count() and time.monotonic()<deadline: time.sleep(.02)
                self.assertEqual(store.count(),0)
            finally:
                stop.set(); cloud.close(); peer.close(); time.sleep(.3); store.close()


if __name__=='__main__': unittest.main()
