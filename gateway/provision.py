"""Configure node 2 over local USB; network secrets survive OTA in NVS."""
import argparse
import getpass
import json
import secrets
import time
from pathlib import Path


def main():
    import serial
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', required=True, help='USB port of node 2, e.g. COM5')
    parser.add_argument('--config', type=Path, default=Path(__file__).with_name('config.local.json'))
    args = parser.parse_args()
    print('Close Gateway and Serial Monitor first. Relays will be turned OFF.')
    ssid = input('Wi-Fi 2.4 GHz SSID (channel 1): ').strip()
    password = getpass.getpass('Wi-Fi password (hidden): ')
    ota_password = secrets.token_urlsafe(24)
    command = {'id': 'provision', 'method': 'configureNetwork',
               'params': {'ssid': ssid, 'password': password, 'ota_password': ota_password}}
    if not 1 <= len(ssid.encode()) <= 32 or len(password.encode()) > 63:
        raise SystemExit('SSID/password length invalid')
    config_path = args.config
    source = config_path if config_path.exists() else Path(__file__).with_name('config.example.json')
    config = json.loads(source.read_text(encoding='utf-8-sig'))
    # Save configuration before flashing credentials so it remains recoverable on a USB reset.
    config['serial']['port'] = args.port
    config['node2']['ota_password'] = ota_password
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    port = serial.Serial(args.port, 115200, timeout=.3, write_timeout=2)
    try:
        time.sleep(2)
        port.reset_input_buffer()
        port.write((json.dumps(command, separators=(',', ':'))+'\n').encode())
        deadline = time.monotonic()+25
        acknowledged = False
        while time.monotonic() < deadline:
            try:
                if not port.is_open:
                    port.open()
                message = json.loads(port.readline())
            except (serial.SerialException, OSError):
                port.close()
                time.sleep(.5)
                continue
            except (ValueError, UnicodeError): continue
            if message.get('type') == 'ack' and message.get('id') == 'provision':
                if not message.get('ok'):
                    raise SystemExit('Node rejected configuration: '+message.get('error', 'unknown'))
                acknowledged = True
            if message.get('type') == 'state' and message.get('ota_ready'):
                # A reset may hide the ACK, but an authenticated health check later verifies the password.
                config['node2']['base_url'] = 'http://'+message['ip']
                config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
                print('Node 2 Wi-Fi ready at '+message['ip'])
                print('Saved local gateway config. Cloud and automatic OTA keep their existing enable settings.')
                return
        if not acknowledged:
            raise SystemExit('No provisioning ACK. Check USB port; configuration was saved locally for recovery.')
        print('Credentials saved on node 2. Wi-Fi not ready: check 2.4 GHz, channel 1, password, then reboot.')
    finally:
        port.close()


if __name__ == '__main__': main()
