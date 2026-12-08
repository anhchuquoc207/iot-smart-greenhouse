# Smart Greenhouse - phần thành viên 2

Mã nguồn mới cho **T08 (Gateway PC/Raspberry Pi), T10 (giao diện tại Gateway), T14 (OTA node 2)**, dựa trên firmware node cảm biến của thành viên 1. Đã đọc đề bài, mẫu báo cáo và ảnh phân công: ảnh cuối bổ sung T10; N05 thuộc phần ứng dụng của thành viên 3. Các file gốc được giữ nguyên, kể cả `README.md` rỗng.

## Sản phẩm

| Thành phần mới | Công dụng |
|---|---|
| `firmware/node_actuator/` | ESP32-S3 nhận ESP-NOW, USB serial, relay, tự tắt an toàn và OTA qua Wi-Fi |
| `gateway/main.py` | Gateway PC nhận số liệu, lưu SQLite, gửi MQTT CoreIOT và chuyển RPC xuống node 2 |
| `gateway/static/index.html` | Dashboard tiếng Việt tại `http://127.0.0.1:8765`, biểu đồ, bật/tắt, xuất CSV |
| `gateway/provision.py` | Nhập Wi-Fi qua USB, lưu NVS trên node 2; không phải sửa source hay nhúng mật khẩu vào `.bin` |
| `docs/member2/` | Giao thức cho nhóm, hướng dẫn OTA, phần báo cáo và checklist demo |
| `gateway/tests/` | Kiểm thử phần mềm bằng unittest, dùng dữ liệu và thiết bị giả lập rõ ràng |

## 1. Chạy thử ngay trên PC, chưa cần bo mạch

Mở terminal tại `iot-smart-greenhouse-main`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r gateway/requirements.txt
.\.venv\Scripts\python.exe gateway/main.py --demo
```

Mở `http://127.0.0.1:8765`. Bấm bật bơm/quạt, tắt tất cả, tạm ngưng cảm biến giả lập và xuất CSV. Nhãn **MÔ PHỎNG** luôn hiện; chế độ này luôn tắt CoreIOT và OTA, dù config bật cloud. Dữ liệu giả nằm trong `gateway/data/demo.sqlite3`, tách khỏi dữ liệu thật.

Trong máy đã chuẩn bị ở thư mục Assignmen, có thể chạy ngay:

```powershell
.\.venv-member2\Scripts\python.exe iot-smart-greenhouse-main/gateway/main.py --demo
```

## 2. Kết nối thực tế

```text
Node 1 (code gốc) -- ESP-NOW 12 byte --> Node 2 ESP32-S3 -- USB JSON --> PC Gateway
                                           |                             |
                                       Relay bơm/quạt                MQTT / CoreIOT
                                           ^                             |
                                           +--- Wi-Fi OTA .bin <--- HTTPS firmware
```

Gateway theo T08 là **chương trình trên PC**, node 2 là bộ thu và chấp hành. PC cần Internet để nối CoreIOT; node 2 chỉ cần Wi-Fi khi dùng OTA. PC và node 2 phải truy cập được nhau trên LAN, không dùng mạng khách có client isolation. Không có MQTT trực tiếp trên node 2; toàn bộ số liệu và lệnh đi qua Gateway.

### Chân nối tham khảo

| ESP32-S3 node 2 | Kết nối |
|---|---|
| GPIO5 | IN relay bơm, mặc định kích mức LOW |
| GPIO6 | IN relay quạt, mặc định kích mức LOW |
| GND | GND mạch relay có đầu vào tương thích 3.3 V |
| USB data | PC; chọn đúng cổng COM của node 2 |

Xác nhận GPIO5/GPIO6 còn trống trên bo lab trước khi cắm. Đổi chân/độ tích cực trong **file mới** `firmware/node_actuator/include/config.h` nếu cần. Dùng nguồn phù hợp cho relay/bơm/quạt, tải đi qua tiếp điểm COM-NO; không cấp nguồn bơm từ GPIO. Thử relay không gắn tải trước. Cấu hình mặc định dùng hai phân vùng OTA, cần flash ít nhất 4 MB; board build là `esp32-s3-devkitc-1`, có override flash size 4 MB để dùng được cả bo 4/8/16 MB mà không yêu cầu PSRAM.

### MAC và Wi-Fi: để nguyên code thành viên 1

Code node 1 gửi unicast tới `24:6F:28:AE:35:12`. Node 2 đặt **MAC STA bằng phần mềm** đúng địa chỉ này khi boot, nên không cần sửa đích gửi của bạn ấy. Không dùng thêm thiết bị cùng MAC này trên LAN. Firmware vẫn nhận đúng struct gốc `float temp; float hum; int soil;`, tổng 12 byte, little endian.

ESP-NOW và Wi-Fi trên ESP32 dùng chung radio. Node 1 hiện không chọn kênh; khi khởi động sạch thường ở kênh 1. Node 2 cố định kênh 1. Để chạy **đồng thời nhận cảm biến và OTA**, đặt router/AP **2.4 GHz, channel 1, không Auto channel**. Đây là kênh vô tuyến của router, khác với tên Wi-Fi hay tốc độ Internet. Nếu Wi-Fi không kết nối được hoặc ở kênh khác, node 2 ngắt Wi-Fi, về kênh 1 để tiếp tục thu ESP-NOW; log báo OTA chưa sẵn sàng. Nếu vẫn không nhận, kiểm tra node 1 thực sự ở kênh 1 và MAC đích; không sửa code của bạn ấy trong bộ bàn giao này.

Nếu không được đổi router lab, dùng một AP/router 2.4 GHz riêng ở kênh 1, nối PC và node 2 vào đó. AP cần cho phép các máy liên lạc LAN; PC có thể dùng Ethernet để có Internet. Chỉ dùng USB/ESP-NOW vẫn chạy T08/T10; T14 cần bước Wi-Fi này.

## 3. Build và nạp node 2

Cài PlatformIO CLI nếu chưa có:

```powershell
python -m pip install platformio==6.1.18
python -m platformio run -d firmware/node_actuator -e node2_v1 -e node2_v2
python -m platformio run -d firmware/node_actuator -e node2_v1 -t upload --upload-port COM5
```

Đổi COM5 thành cổng thực tế. Nếu chưa nhận cổng nạp, giữ BOOT, nhấn RESET, thả BOOT rồi nạp lại theo bo lab. Dùng cổng USB hỗ trợ data/native CDC phù hợp build flags. Không nạp vào node 1. Sau khi nạp, đóng Serial Monitor để Gateway mở được cổng.

Hai phiên bản chỉ khác version: `node2_v1` = `1.0.0`, `node2_v2` = `1.0.1`. Thư viện được ghim `espressif32@6.9.0`/Arduino core 2.0.17 để callback ESP-NOW đúng API. Không nâng Arduino core riêng lẻ.

Ở Assignmen đã có môi trường build riêng, không ảnh hưởng môi trường của bạn ấy:

```powershell
$env:PLATFORMIO_CORE_DIR = Join-Path (Get-Location) '.pio-member2'
.\.venv-member2\Scripts\python.exe -m platformio run -d iot-smart-greenhouse-main/firmware/node_actuator -e node2_v1 -e node2_v2
```

### Nhập Wi-Fi sau khi nạp (khuyến nghị)

Từ thư mục project, dừng Gateway/Serial Monitor, chạy:

```powershell
.\.venv\Scripts\python.exe gateway/provision.py --port COM5
```

Nhập tên Wi-Fi và mật khẩu khi được hỏi. Script tạo mật khẩu OTA ngẫu nhiên, lưu trong `gateway/config.local.json` và gửi qua USB vào NVS của node 2. Node khởi động lại, in IP; script cập nhật `node2.base_url` khi kết nối được. Nếu USB reset làm mất ACK, kiểm tra lại log/khởi động lại Gateway. Khi Wi-Fi đổi kênh/mất kết nối, OTA tắt cho đến lần reboot tiếp theo, ESP-NOW tiếp tục kênh 1. Muốn đổi Wi-Fi, chạy lại provision. Có thể dùng `include/secrets.example.h` thành `secrets.h` thay thế; thông tin NVS đã provision được ưu tiên.

## 4. Cấu hình và chạy Gateway thật

Nếu chưa provision, tạo `gateway/config.local.json` từ `gateway/config.example.json`. Điền cổng COM, hostname/port MQTT theo mục Connectivity của **CoreIOT đang dùng**, URL HTTPS và access token của **một device đại diện node 2**. Không mặc định đoán hostname hay ép bật TLS nếu instance không hỗ trợ; config mẫu dùng TLS/8883. Với MQTT plaintext do server lab cung cấp, đặt `tls:false` và port đúng cấu hình lab. HTTP tải OTA vẫn yêu cầu HTTPS hợp lệ. Nếu dùng CA riêng, điền `ca_file`.

Đặt token bằng biến môi trường hoặc file local, không commit:

```powershell
$env:COREIOT_TOKEN = 'DEVICE_ACCESS_TOKEN_CUA_BAN'
.\.venv\Scripts\python.exe gateway/main.py --config gateway/config.local.json
```

Đặt `coreiot.enabled:true` để bật cloud. Đặt `node2.ota_enabled:true` sau khi provision và kiểm tra IP/mật khẩu đúng. Nên giữ IP node 2 cố định bằng DHCP reservation, hoặc cập nhật `node2.base_url` khi IP thay đổi. Giao diện chỉ mở trên localhost của PC Gateway; đây là T10, không thay ứng dụng di động N05 của thành viên 3.

Khi node 1 gửi số liệu, dashboard phải hiện cảm biến online và telemetry CoreIOT có `temperature`, `humidity`, `soil_moisture`. Node 2 phát state mỗi giây. Gateway chỉ báo lệnh thành công sau ACK từ node; timeout là **chưa biết kết quả**, cần xem state mới. Bơm tự tắt sau 30 giây; mất mẫu >15 giây hoặc heartbeat PC >10 giây thì cả hai tải tắt. RuleChain điều khiển tự động thuộc thành viên 3; không có vòng tưới tự động thứ hai tại Gateway.

## 5. OTA qua CoreIOT

Làm theo [OTA_COREIOT.md](docs/member2/OTA_COREIOT.md): nạp `1.0.0` một lần qua USB, giữ dây USB để thu số liệu và xác nhận reboot; bản `.bin` `1.0.1` được chuyển tới ESP32 **qua Wi-Fi**. Chỉ tải `firmware.bin` ứng dụng lên OTA Package, không dùng bootloader hay merged image. Cấu hình NVS giữ nguyên qua update.

## 6. Kiểm thử và bàn giao nhóm

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s gateway/tests -v
```

Từ Assignmen kiểm tra nguyên vẹn file gốc bằng `python tools/member2_snapshot.py`. Xem [INTEGRATION.md](docs/member2/INTEGRATION.md) để thành viên 3 nối dashboard/RuleChain; [DEMO_CHECKLIST.md](docs/member2/DEMO_CHECKLIST.md) để quay bằng chứng; [REPORT_MEMBER2.md](docs/member2/REPORT_MEMBER2.md) để ghép phần báo cáo đúng mẫu.

**Giới hạn xác nhận:** build và test trên PC không chứng minh radio, relay, CoreIOT thật hay OTA trên bo đã chạy. Không gắn nhãn hoàn tất thực nghiệm cho các mục chưa có video/log phần cứng. Node 1 được giữ nguyên nên chưa có OTA trên node 1, sequence phát/timestamp nguồn hay cờ lỗi DHT20; `seq` là số gói nhận tại node 2, không dùng để kết luận packet loss. API CoreIOT thực tế cần kiểm tra theo instance; adapter này triển khai Device MQTT/HTTP API tương thích ThingsBoard, không triển khai Gateway API T15.

T01 trong đề chính thức ghi **I2C trên Tasmota**; firmware node 1 hiện dùng Arduino/DHT20, nên nhóm cần xác nhận với giảng viên trước khi tự chấm T01. Phần mới không sửa việc này.
