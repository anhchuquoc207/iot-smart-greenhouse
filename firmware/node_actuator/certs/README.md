# Public HTTPS trust roots

`x509_crt_bundle.bin` is a public root-certificate bundle generated from the
installed certifi/Mozilla trust store. It contains certificate subject names and
public keys in the Arduino-ESP32 2.x format, not private keys or access tokens.
PlatformIO embeds it in both firmware images; normal builds need no extra tools.

The included Mozilla certificate data is distributed under MPL-2.0; see
`CERTIFI_LICENSE`. Source: https://github.com/certifi/python-certifi and
https://curl.se/docs/caextract.html. The bundle format follows Espressif's
ESP-IDF v4.4.7 `gen_crt_bundle.py` (Apache-2.0).

To refresh roots or include a private lab CA, install `cryptography` and run from
the node_actuator directory:

```powershell
python tools/build_ca_bundle.py --input path/to/cacert.pem --extra path/to/lab-root.pem
```

Rebuild/flash the bootstrap image after changing trust roots. No insecure TLS
fallback is used. A missing trust anchor, wrong hostname, invalid clock or
expired server certificate causes the HTTPS request to fail.
