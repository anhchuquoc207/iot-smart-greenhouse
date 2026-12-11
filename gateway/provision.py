"""Provision Wi-Fi + CoreIOT credentials over local USB for autonomous pull OTA."""
import argparse
import getpass
import json
import os
import secrets
import sys
import time
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gateway.core import compact, validate_coreiot_origin


def network_command(ssid, password, core_url='', token='', enabled=True, ident=None):
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode('utf-8')) <= 32:
        raise ValueError('SSID must contain 1-32 UTF-8 bytes')
    if not isinstance(password, str) or len(password.encode('utf-8')) > 63:
        raise ValueError('Wi-Fi password exceeds 63 UTF-8 bytes')
    if enabled:
        core_url = validate_coreiot_origin(core_url)
        if not isinstance(token, str) or not 1 <= len(token.encode('utf-8')) <= 256:
            raise ValueError('CoreIOT device token is required (maximum 256 bytes)')
    else:
        core_url, token = '', ''
    ident = ident or secrets.token_hex(6)
    command = {'id': ident, 'method': 'configureNetwork', 'params': {
        'ssid': ssid, 'password': password, 'coreiot_url': core_url,
        'coreiot_token': token, 'ota_enabled': bool(enabled), 'configuration_id': ident}}
    if len(compact(command).encode('utf-8')) > 2047:
        raise ValueError('configuration exceeds the device serial frame limit')
    return command


def provision(port, command, save_config, timeout=75):
    """Wait for v2 firmware, retry a busy checker, and match configuration after reboot."""
    import serial
    connection = serial.Serial(port, 115200, timeout=.3, write_timeout=2)
    deadline = time.monotonic()+timeout
    sent = False
    acknowledged = False
    try:
        while time.monotonic() < deadline:
            try:
                if not connection.is_open:
                    connection.open()
                raw = connection.readline()
                try: message = json.loads(raw)
                except (ValueError, UnicodeError): continue
            except (serial.SerialException, OSError):
                connection.close()
                time.sleep(.5)
                continue
            if not isinstance(message, dict):
                continue
            if message.get('type') == 'state':
                if message.get('ota_mode') != 'coreiot_http_pull':
                    raise ValueError('Flash the new node2_v1 / 2.0.0 firmware over USB first')
                if message.get('configuration_id') == command['id']:
                    save_config()
                    return message
                if not sent and not message.get('ota_busy') and not message.get('maintenance'):
                    # Keep a recoverable local token/config if native USB resets before ACK.
                    save_config()
                    connection.write((compact(command)+'\n').encode('utf-8'))
                    sent = True
            elif message.get('type') == 'ack' and message.get('id') == command['id']:
                if message.get('ok'):
                    acknowledged = True
                elif message.get('error') == 'ota_busy_try_again':
                    sent = False
                else:
                    raise ValueError('Node rejected configuration: '+str(message.get('error', 'unknown')))
        if acknowledged:
            raise TimeoutError('Settings saved, but reboot was not confirmed; check USB and restart Gateway')
        raise TimeoutError('No configuration confirmation; check COM port and firmware version')
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description='USB provisioning for CoreIOT pull OTA v2')
    parser.add_argument('--port', required=True)
    parser.add_argument('--config', type=Path, default=Path(__file__).with_name('config.local.json'))
    parser.add_argument('--wifi-only', action='store_true', help='Test ESP-NOW/Wi-Fi without enabling OTA')
    args = parser.parse_args()
    source = args.config if args.config.exists() else Path(__file__).with_name('config.example.json')
    config = json.loads(source.read_text(encoding='utf-8-sig'))
    print('Close Gateway and Serial Monitor. Node 2 must already run firmware 2.0.x.')
    ssid = input('Wi-Fi 2.4 GHz SSID (channel 1): ').strip()
    password = getpass.getpass('Wi-Fi password (hidden): ')
    core_url = token = ''
    if not args.wifi_only:
        default = config['coreiot'].get('http_base_url', 'https://app.coreiot.io')
        core_url = input('CoreIOT HTTPS URL ['+default+']: ').strip() or default
        token = os.environ.get('COREIOT_TOKEN') or config['coreiot'].get('token', '')
        if token:
            print('Using device token from COREIOT_TOKEN or local config (value hidden).')
        else:
            token = getpass.getpass('CoreIOT DEVICE access token (hidden): ').strip()
    command = network_command(ssid, password, core_url, token, not args.wifi_only)
    config['serial']['port'] = args.port
    config['node2'] = {'ota_enabled': not args.wifi_only, 'firmware_title': 'greenhouse-node2'}
    if not args.wifi_only:
        config['coreiot']['http_base_url'] = command['params']['coreiot_url']
        config['coreiot']['token'] = token

    def save():
        args.config.parent.mkdir(parents=True, exist_ok=True)
        args.config.write_text(json.dumps(config, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

    state = provision(args.port, command, save)
    print('Configuration confirmed after reboot. Wi-Fi ready: '+str(bool(state.get('wifi_ready'))))
    print('OTA mode: coreiot_http_pull; configured: '+str(bool(state.get('ota_configured'))))
    if state.get('ip'): print('Node 2 IP: '+state['ip']+' (not needed as an OTA upload destination)')
    if not state.get('wifi_ready'):
        print('Check router 2.4 GHz/channel 1/password, then reboot node 2.')
    print('Local config saved. MQTT cloud enable setting keeps its existing value.')


if __name__ == '__main__':
    main()
