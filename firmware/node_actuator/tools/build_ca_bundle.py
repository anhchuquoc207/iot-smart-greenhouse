"""Build the Arduino-ESP32 2.x subject/public-key bundle from public PEM roots.

Format reference (Apache-2.0): Espressif ESP-IDF v4.4.7
components/mbedtls/esp_crt_bundle/gen_crt_bundle.py.
Requires cryptography; build only, not needed to run Gateway or PlatformIO with
the checked-in bundle. Add a lab CA with --extra lab-root.pem and rebuild images.
"""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path


def main():
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    parser=argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, required=True, help='Mozilla/certifi cacert.pem')
    parser.add_argument('--extra', type=Path, action='append', default=[])
    args=parser.parse_args()
    entries={}
    for path in [args.input]+args.extra:
        for pem in re.findall(rb'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----',path.read_bytes(),re.S):
            cert=x509.load_pem_x509_certificate(pem)
            subject=cert.subject.public_bytes()
            key=cert.public_key().public_bytes(Encoding.DER,PublicFormat.SubjectPublicKeyInfo)
            entries[(subject,key)]=struct.pack('>HH',len(subject),len(key))+subject+key
    if not entries: raise SystemExit('No certificates found')
    bundle=struct.pack('>H',len(entries))+b''.join(entries[k] for k in sorted(entries))
    folder=Path(__file__).resolve().parents[1]/'certs'
    folder.mkdir(exist_ok=True)
    (folder/'x509_crt_bundle.bin').write_bytes(bundle)
    (folder/'bundle-info.json').write_text(json.dumps({'roots':len(entries),
        'sha256':hashlib.sha256(bundle).hexdigest(),'input_sha256':hashlib.sha256(args.input.read_bytes()).hexdigest(),
        'format':'Arduino-ESP32 2.x / ESP-IDF 4.4 subject-public-key bundle'},indent=2)+'\n',encoding='utf-8')
    print(f'Built {len(entries)} public roots, {len(bundle)} bytes')


if __name__=='__main__': main()
