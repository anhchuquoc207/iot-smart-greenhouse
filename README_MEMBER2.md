# Smart Greenhouse - thành viên 2 (CoreIOT pull OTA v2)

Phạm vi: **T08 Gateway PC, T10 giao diện tại Gateway, T14 ESP32 tự tải firmware từ CoreIOT**. Firmware node 1 của thành viên 1 được giữ nguyên.

## Luồng hệ thống

```text
Node 1 -- ESP-NOW --> Node 2 -- USB JSON --> PC Gateway -- MQTT --> CoreIOT
                        |
                    Bơm/quạt
                        ^
                        +----- ESP32 tự GET firmware qua HTTPS từ CoreIOT
```

Node 2 tự đọc shared attributes trên CoreIOT khoảng mỗi 30 giây, tự tải và xác minh file .bin, cập nhật rồi báo kết quả trực tiếp về CoreIOT. PC không tải/chuyển tiếp firmware và không còn endpoint upload /update trên board. Giao diện PC nhận tiến trình từ serial; Gateway tiếp tục tập trung dữ liệu và chuyển RPC điều khiển.

## 1. Chạy thử giao diện, chưa cần phần cứng

Mở terminal tại greenhouse-team:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r gateway/requirements.txt
.\.venv\Scripts\python.exe gateway/main.py --demo
```

Mở http://127.0.0.1:8765. Nhãn MÔ PHỎNG luôn hiện; chế độ này tắt CoreIOT/OTA và dùng database riêng. Thử bật/tắt, mất cảm biến giả lập, xuất CSV. Khi đã kích hoạt .venv-member2 trong Assignmen thì có thể dùng python trực tiếp thay đường dẫn .venv bên trên.

## 2. Phần cứng và cấu hình radio

Cần 2 ESP32-S3: node 1 đọc DHT20/đất; node 2 nhận ESP-NOW, nối USB với PC và điều khiển relay. Chân tham khảo node 2: GPIO5 -> relay bơm, GPIO6 -> relay quạt, active LOW. Kiểm tra chân trống và mức kích relay trên bo lab trước khi nối tải; bơm/quạt dùng nguồn phù hợp riêng, không cấp từ GPIO. Flash tối thiểu 4 MB; cấu hình build dùng 4 MB đầu flash, không yêu cầu PSRAM.

MAC STA node 2 được đặt bằng phần mềm thành **24:6F:28:AE:35:12** trước khi khởi tạo Wi-Fi, khớp địa chỉ đích trong code gốc node 1. Firmware đọc lại để xác nhận; MAC gốc trong eFuse không bị ghi. Chỉ chạy một node 2 với địa chỉ này trong hệ thống.

ESP-NOW/Wi-Fi dùng chung radio. Node 2 cố định kênh 1. Dùng router/AP **2.4 GHz, channel 1, tắt Auto channel**, có Internet cho node 2. Nếu không kết nối đúng kênh, node 2 ngắt Wi-Fi và tiếp tục ESP-NOW kênh 1; OTA chờ lần reboot tiếp theo. Cần đối chiếu kênh thực tế node 1 tại lab vì code gốc chưa tự chọn kênh.

PC không cần truy cập IP node 2 để upload firmware. PC cần Internet cho MQTT; node 2 cần Internet cho HTTPS CoreIOT.

## 3. Build và nạp bootstrap v2 bằng USB

Từ project:

```powershell
python -m pip install platformio==6.1.18
python -m platformio run -d firmware/node_actuator -e node2_v1 -e node2_v2
python -m platformio run -d firmware/node_actuator -e node2_v1 -t upload --upload-port COM5
```

Đổi COM5 thành cổng thật của node 2. Chỉ nạp vào node 2. Nếu bo yêu cầu, giữ BOOT/nhấn RESET để vào chế độ nạp; dùng đúng cổng USB data/native CDC. Đóng Serial Monitor trước khi chạy Gateway/provision.

- node2_v1: **2.0.0**, nạp ban đầu bằng USB.
- node2_v2: **2.0.1**, file firmware.bin dùng làm gói OTA CoreIOT.
- Arduino core 2.0.17 / espressif32 6.9.0 / ArduinoJson 6.21.5 đã ghim.
- Bundle CA công khai trong certs/ được tự nhúng khi build. Không tắt xác minh HTTPS.

Bản 1.0.x cũ là luồng PC chuyển tiếp file; cần nạp bootstrap 2.0.0 qua USB trước khi dùng hướng dẫn này. Firmware v2 từ chối metadata version 1.x để tránh tự quay về luồng cũ. Chỉ dùng gói 2.x được build từ source v2 đúng board/partition.

## 4. Cấu hình Wi-Fi và CoreIOT một lần trên board

Tạo một device trên https://app.coreiot.io và lấy **DEVICE access token** ở Credentials/Connectivity. Dùng cùng device/token cho board HTTP OTA và PC MQTT. Token này khác mật khẩu đăng nhập tài khoản.

```powershell
python gateway/provision.py --port COM5
```

Script hỏi SSID, mật khẩu Wi-Fi, URL HTTPS (mặc định https://app.coreiot.io), token device (ẩn khi nhập). Có thể dùng COREIOT_TOKEN hoặc token trong config.local.json đã có. Script đợi firmware v2, ghi cấu hình vào NVS và xác nhận mã cấu hình sau reboot. Nó retry nếu board đang kiểm tra CoreIOT. Mật khẩu/token được giữ cục bộ, không in ra log.

Wi-Fi, URL, token và cờ bật OTA được lưu NVS; rút nguồn không mất. Đổi board/xóa flash thì provision lại. Bản 1.x có Wi-Fi cũ vẫn được đọc để hỗ trợ chuyển đổi, nhưng cần provision v2 để lưu URL/token. Nếu chỉ thử radio/relay trước, dùng:

```powershell
python gateway/provision.py --port COM5 --wifi-only
```

Lựa chọn này tắt OTA trên board. Muốn bật lại, chạy provision bình thường. Sửa node2.ota_enabled trong JSON trên PC chỉ thay giá trị dùng khi provision; không tự thay cấu hình đang lưu trong board.

NVS hiện chưa mã hóa; config.local.json/secrets.h không được commit. CA bundle là dữ liệu công khai, cần có trong repo. Với CA riêng của lab, xem firmware/node_actuator/certs/README.md.

## 5. Gateway PC và CoreIOT MQTT

Provision tạo gateway/config.local.json. Điền MQTT host/port/TLS theo mục Connectivity thực tế của CoreIOT, chọn COM đúng và đặt coreiot.enabled:true để bật MQTT. URL HTTPS đã biết không đồng nghĩa MQTT chắc dùng cùng hostname/port; kiểm tra cấu hình của lớp. Mẫu dùng TLS/8883; ca_file tùy chọn cho CA MQTT riêng.

```powershell
python gateway/main.py --config gateway/config.local.json
```

Dashboard localhost hiển thị số liệu, relay, version, fw_state, lỗi OTA và nút “Kiểm tra cập nhật CoreIOT”. Nút chỉ yêu cầu board kiểm tra sớm; board vẫn tự kiểm tra mỗi 30s khi Gateway tắt. Khi PC tắt/mất heartbeat, relay tự OFF theo thiết kế.

HTTPS cần đồng hồ đúng: firmware dùng SNTP; Gateway USB cũng gửi Unix time để khởi tạo đồng hồ nếu SNTP bị chặn. Máy PC cần đặt giờ đúng.

## 6. Demo OTA trực tiếp từ CoreIOT

1. Xác nhận node 2 đang chạy 2.0.0 và state có ota_mode:coreiot_http_pull, ota_ready:true.
2. Upload **firmware/node_actuator/.pio/build/node2_v2/firmware.bin** lên CoreIOT, title greenhouse-node2, version 2.0.1, checksum SHA256. Gán cho đúng device.
3. Chờ khoảng 30s hoặc bấm nút kiểm tra trên PC. Board tự GET metadata và file từ CoreIOT qua HTTPS, tắt tải trước khi ghi flash.
4. Quan sát DOWNLOADING -> DOWNLOADED -> VERIFIED -> UPDATING; sau boot phải có version 2.0.1 và UPDATED.
5. CoreIOT nhận trạng thái/phiên bản trực tiếp từ HTTP telemetry của board, không phụ thuộc việc PC đẩy file.

Chỉ dùng application firmware.bin, không dùng bootloader/partitions/ELF/merged image. Kiểm tra hướng dẫn chi tiết và ca lỗi tại docs/member2/OTA_COREIOT.md. Nếu vừa chuyển từ bản cũ, bỏ gán package 1.x trước khi demo.

## 7. Giới hạn và kiểm thử

Bơm giới hạn 30s; mất mẫu 15s hoặc heartbeat PC 10s thì hai tải OFF. Task OTA chạy riêng; vòng điều khiển vẫn xử lý serial, heartbeat và cảm biến. Trước Update.begin, task OTA đợi vòng điều khiển xác nhận đã OFF cả hai GPIO. Trong cập nhật, chặn ON, vẫn nhận allOff.

Ảnh mới chỉ được chọn sau khi đủ byte/đúng magic/SHA256 và ghi marker NVS. Sau reboot, marker/version phải khớp mới báo UPDATED. Nếu boot lại mà version không khớp, chặn tự lặp cùng gói; sửa package hoặc provision lại để thử. Chưa có signed firmware/secure boot hoặc tự rollback app mới boot lỗi; cần USB recovery khi cần.

```powershell
python -m unittest discover -s gateway/tests -v
```

Có thêm kiểm thử C++ độc lập cho policy và giới hạn stream tại firmware/node_actuator/test/native_ota_policy.cpp (cần g++); đây không thay kiểm thử driver ESP32.

Build/test trên PC và kiểm tra HTTPS công khai không chứng minh đã chạy OTA trên board hay tài khoản thật. Cần quay/đo ở lab theo DEMO_CHECKLIST.md. Node 1 giữ nguyên nên chưa có OTA, sequence phát, timestamp nguồn hay cờ lỗi DHT. T01 trong đề yêu cầu I2C trên Tasmota, cần nhóm xác nhận với giảng viên vì node 1 hiện dùng Arduino.

Xem docs/member2/INTEGRATION.md để thành viên 3 ghép dashboard/RuleChain. Phần Gateway dùng Device API, chưa làm T15 Gateway API. N05 thuộc phần thành viên 3.
