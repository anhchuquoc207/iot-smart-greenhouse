"""Run from any directory: python gateway/main.py --demo [--config path]."""
from __future__ import annotations

import argparse
import csv
import io
import json
import secrets
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gateway.bridge import DemoBridge, SerialBridge
from gateway.cloud import Cloud, execute_command
from gateway.core import State, Store, compact


def make_server(state, bridge, port):
    csrf = secrets.token_urlsafe(32)
    html = (Path(__file__).parent/'static'/'index.html').read_text(encoding='utf-8').replace('__CSRF__', csrf)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def safe_host(self):
            return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')

        def reply(self, status, data, content_type='application/json; charset=utf-8'):
            if not isinstance(data, bytes):
                data = (data if isinstance(data, str) else compact(data)).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self.safe_host():
                return self.reply(403, {'error': 'invalid_host'})
            path = urlsplit(self.path).path
            if path == '/':
                return self.reply(200, html, 'text/html; charset=utf-8')
            if path == '/api/state':
                return self.reply(200, state.snapshot())
            if path == '/api/history':
                return self.reply(200, state.store.history())
            if path == '/api/history.csv':
                rows = state.store.history(5000)
                out = io.StringIO(newline='')
                fields = ['ts','kind','temperature','humidity','soil_moisture','pump','fan',
                          'method','params','ok','rtt_ms','fw_state','error','fw_error','data_source']
                writer = csv.DictWriter(out, fieldnames=fields, extrasaction='ignore')
                writer.writeheader(); writer.writerows(rows)
                return self.reply(200, out.getvalue(), 'text/csv; charset=utf-8')
            return self.reply(404, {'error': 'not_found'})

        def do_POST(self):
            if not self.safe_host() or not secrets.compare_digest(self.headers.get('X-CSRF-Token', ''), csrf):
                return self.reply(403, {'error': 'csrf_or_host_invalid'})
            origin = self.headers.get('Origin')
            if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}', f'http://localhost:{self.server.server_port}'):
                return self.reply(403, {'error': 'origin_invalid'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 1 <= length <= 2048:
                    raise ValueError('invalid_content_length')
                value = json.loads(self.rfile.read(length))
                if not isinstance(value, dict):
                    raise ValueError('JSON_object_required')
            except (ValueError, UnicodeError):
                return self.reply(400, {'error': 'invalid_request'})
            if self.path == '/api/command':
                result = execute_command(state, bridge, value.get('method'), value.get('params'))
                return self.reply(200 if result.get('ok') else 409, result)
            if self.path == '/api/demo/pause' and state.demo:
                if type(value.get('paused')) is not bool:
                    return self.reply(400, {'error': 'boolean_required'})
                bridge.paused = value['paused']
                return self.reply(200, {'ok': True, 'paused': bridge.paused})
            return self.reply(404, {'error': 'not_found'})

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def main():
    parser = argparse.ArgumentParser(description='Member 2 Smart Greenhouse Gateway (T08/T10/T14)')
    parser.add_argument('--config', type=Path, default=Path(__file__).with_name('config.local.json'))
    parser.add_argument('--demo', action='store_true', help='Simulated sensors/relays, ALWAYS disables cloud and OTA')
    parser.add_argument('--port', type=int, help='Override local web port')
    args = parser.parse_args()
    config_path = args.config
    if args.demo and not config_path.exists():
        config_path = Path(__file__).with_name('config.example.json')
    try:
        config = json.loads(config_path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        parser.error('Copy gateway/config.example.json to gateway/config.local.json, or use --demo')
    database = config_path.parent/config.get('database', 'data/gateway.sqlite3')
    if args.demo:
        database = database.with_name('demo.sqlite3')
    store = Store(database)
    stop = threading.Event()
    exit_requested = threading.Event()
    state = State(store, args.demo)
    bridge = (DemoBridge if args.demo else SerialBridge)(config['serial'], state, stop)
    cloud = Cloud(config, state, bridge, stop)
    server = make_server(state, bridge, args.port if args.port is not None else config['web']['port'])
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: exit_requested.set())
    threading.Thread(target=bridge.run, daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        cloud.start()
        print(f"{'SIMULATION - CLOUD/OTA DISABLED' if args.demo else 'HARDWARE MODE'}", flush=True)
        print(f'Local dashboard: http://127.0.0.1:{server.server_port}', flush=True)
        print('Ctrl+C to stop. Relay failsafe also stops outputs if gateway heartbeat is lost.', flush=True)
        exit_requested.wait()
    finally:
        # Stop physical outputs while serial worker is still available, before heartbeat ends.
        try: bridge.command('allOff')
        except (OSError, ConnectionError, ValueError): pass
        stop.set()
        server.shutdown(); server.server_close(); cloud.close()
        # SQLite is intentionally closed by process exit after daemon workers stop.


if __name__ == '__main__':
    main()
