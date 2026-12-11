# BÁO CÁO PHẦN THÀNH VIÊN 2

Smart Greenhouse - Gateway PC, giao diện tại chỗ và CoreIOT pull OTA

Cập nhật: 11/12/2026. Phạm vi T08, T10, T14 trên node 2. Tài liệu này để ghép vào báo cáo nhóm theo mẫu, chưa thay báo cáo tổng hoặc minh chứng thực nghiệm. Phần OTA v2 được đổi theo yêu cầu giảng viên: board tự tải firmware từ CoreIOT.

## 1.3-1.5. Mục tiêu và tính năng

Thành viên 2 cung cấp Gateway PC/Raspberry Pi để tập trung dữ liệu, kết nối CoreIOT, phân phối lệnh điều khiển và giám sát tại chỗ. Node 2 nhận ESP-NOW và điều khiển relay; phiên bản v2 tự kiểm tra, tải và cài firmware trực tiếp từ CoreIOT qua HTTPS.

| Mã | Tính năng có thể kiểm chứng | Công nghệ |
|---|---|---|
| F04 | Node 2 nhận gói cảm biến, chuyển USB tới PC; PC lưu đệm và gửi MQTT CoreIOT | T06 phối hợp, T08 |
| F05 | Nhận RPC CoreIOT, chuyển xuống node 2, trả kết quả sau ACK | T08 |
| F06 | Hiển thị số liệu/biểu đồ, điều khiển tại PC và xuất CSV | T10 |
| F07 | ESP32 tự đọc gói được gán, tải firmware từ CoreIOT, kiểm tra SHA256 và xác nhận boot version mới | T14 |
| F08 | Tắt tải khi mất sensor/Gateway, giới hạn thời gian bơm, tắt tải trước OTA | Hỗ trợ T08/T14 |

Các ngưỡng thiết kế: heartbeat 2s, timeout Gateway 10s, sensor 15s, bơm tối đa 30s, USB ACK 4s, poll OTA khoảng 30s. Đây là cấu hình cần đo kiểm, không phải kết quả đo phần cứng.

## 2.1. Kiến trúc hệ thống

Node 1 đo cảm biến và gửi ESP-NOW; node 2 nhận, đưa vào queue, chuyển JSON một dòng qua USB. PC Gateway ghi SQLite, cung cấp giao diện localhost và kết nối CoreIOT MQTT. RPC từ CoreIOT hoặc giao diện PC được chuyển qua USB tới relay node 2.

Luồng firmware riêng: chính ESP32 node 2 kết nối HTTPS tới CoreIOT để đọc shared attributes, tải file .bin và báo cáo trạng thái. PC không tải hoặc upload firmware xuống board. Node 2 không có endpoint upload /update. Cách này thay luồng cũ PC chuyển tiếp file, phù hợp yêu cầu board tự tải từ server.

Gateway T08 nằm trên PC, ESP32 node 2 là bridge/actuator và OTA client. Một logical device/token CoreIOT được dùng cho PC MQTT và board HTTP. Không triển khai Gateway API T15 hoặc AI T09; ứng dụng N05 thuộc thành viên 3.

## 2.3.2-2.3.3. Giao thức và lớp Gateway

Packet gốc gồm float temp, float hum và int32 soil, tổng 12 byte. Node 2 kiểm tra kích thước, NaN và miền giá trị trước khi nhận. MAC STA/base được đặt bằng phần mềm thành 24:6F:28:AE:35:12 trước Wi-Fi, rồi đọc lại xác nhận; không ghi eFuse [1]. Địa chỉ này khớp peer hardcode của node 1, giữ nguyên source thành viên 1.

ESP-NOW/Wi-Fi cùng radio, cần cùng kênh [2]. Node 2 dùng kênh 1; router/AP 2.4 GHz cần cố định kênh 1 và có Internet. Nếu kết nối không thành công/khác kênh, node 2 ngắt Wi-Fi, tiếp tục radio kênh 1 và chờ reboot để dùng lại OTA. Kênh thực tế node 1 cần đối chiếu tại lab vì code gốc chưa tự chọn kênh.

PC ánh xạ temp/hum/soil sang temperature/humidity/soil_moisture, gán timestamp Unix milliseconds khi nhận, publish QoS1 tới v1/devices/me/telemetry. SQLite outbox giữ tối đa 10.000 bản ghi, chỉ xóa sau publish ACK; có thể gửi trùng theo at-least-once. Khi đầy, bỏ bản cũ nhất và tăng bộ đếm. History giữ 5.000 sự kiện. Timestamp PC không chứng minh độ trễ đo tại sensor.

## 3.1-3.3. Firmware và phần cứng node 2

Cấu hình dùng ESP32-S3, flash tối thiểu 4 MB, espressif32 6.9.0, Arduino core 2.0.17 và ArduinoJson 6.21.5. GPIO5 điều khiển relay bơm, GPIO6 relay quạt, active LOW; cần xác nhận chân/mức kích trên bo thật. Tải dùng nguồn phù hợp riêng, không cấp từ GPIO.

Callback ESP-NOW chỉ kiểm tra packet và đẩy queue 16 mẫu. Vòng chính xử lý serial, GPIO, cảm biến, state và các timeout. Task HTTPS OTA chạy riêng, nên tác vụ mạng không chặn xử lý heartbeat hoặc giới hạn thời gian bơm.

Latch GPIO được đặt OFF trước khi bật chân output; không lưu trạng thái tải ON qua reboot. Mất sensor 15s hoặc heartbeat PC 10s thì hai tải OFF. Bơm tự OFF sau 30s; ON lặp trong một chu kỳ không gia hạn timer. Trước ghi flash, task OTA bật maintenance và đợi vòng chính xác nhận cả hai GPIO đã OFF. Trong maintenance chặn ON, vẫn nhận allOff.

## 3.4. Gateway PC và giao diện T10

Gateway dùng Python, pyserial 3.5 và paho-mqtt 2.1.0 [3]. USB, MQTT, outbox, RPC và HTTP dashboard chạy tách. RPC theo Device MQTT API [4]: setPump/setFan dùng params boolean, allOff tắt tải, getState lấy snapshot, checkOta đánh thức board kiểm tra CoreIOT sớm.

PC tạo id serial và đợi ACK tối đa 4s trước trả kết quả. Timeout là chưa biết kết quả, cần đọc state mới. ACK chỉ xác nhận GPIO logic, chưa có phản hồi dòng/lưu lượng. Retained RPC bị từ chối; lệnh đợi queue quá 5s bị hủy; nhớ 256 requestId gần nhất trong phiên; không lưu ON để phát lại sau restart.

Dashboard tiếng Việt tại 127.0.0.1:8765 hiển thị môi trường, biểu đồ, kết nối, tải, firmware/OTA và CSV. Kiểm tra Host/CSRF cho thao tác. Trong v2, fw_state từ board được dùng hiển thị và lưu history cục bộ; PC không phát lại tiến trình OTA cũ qua outbox vì board đã báo trực tiếp bằng HTTPS.

## 3.6.3. CoreIOT pull OTA T14

Nạp bootstrap node2_v1 version 2.0.0 bằng USB. Script provision nhập SSID/password, URL HTTPS mặc định https://app.coreiot.io và DEVICE access token, ghi một JSON NVS rồi xác nhận configuration_id sau reboot. Wi-Fi cũ của v1 có thể được đọc để chuyển đổi, nhưng cần provision v2 để lưu CoreIOT/token. Không dùng token/mật khẩu tài khoản trong source công khai.

Cả hai image nhúng bundle CA công khai Mozilla/certifi. HTTPS xác minh chain/hostname/thời hạn, không dùng setInsecure, không fallback HTTP và không theo redirect. Đồng hồ được lấy qua SNTP hoặc Unix time từ USB Gateway. Khi có CA riêng, bổ sung CA và rebuild.

Người vận hành tạo package loại Firmware trên CoreIOT: title greenhouse-node2, version 2.0.1, file application firmware.bin của node2_v2, checksum SHA256; gán đúng device. Board dùng HTTP Device API [5] để GET shared attributes fw_title/fw_version/fw_size/fw_checksum/fw_checksum_algorithm, khoảng mỗi 30s. Metadata 1.x bị từ chối để tránh quay lại luồng cũ.

Khi khác version đang chạy và đúng metadata, ESP32 tự GET /api/v1/TOKEN/firmware?title=...&version=... từ CoreIOT, đọc stream và ghi staging partition. Kiểm tra magic, đúng số byte, giới hạn phân vùng và SHA256 trước khi chọn image. Không tải toàn bộ file vào RAM; HTTPClient xử lý cả chunked body [6].

Hai app partition dùng 0x1E0000 byte mỗi vùng, cùng NVS/otadata. Sau xác minh, ghi marker mục tiêu vào NVS, báo UPDATING và Update.end để chọn image cho lần boot sau. Marker/current version phải khớp mới báo UPDATED qua HTTP telemetry; xóa marker sau khi CoreIOT chấp nhận báo cáo. Mismatch sau boot không tự lặp cùng gói, cần sửa package/provision/recovery.

Board báo DOWNLOADING, DOWNLOADED, VERIFIED, UPDATING, UPDATED hoặc FAILED/fw_error trực tiếp tới CoreIOT. PC không phải máy chủ firmware hay bên upload. Node có thể cập nhật khi Gateway tắt, còn relay tự OFF do mất heartbeat theo chính sách điều khiển.

## 4.1-4.3. Kiểm thử và đo lường

Kiểm thử phần mềm hiện gồm 21 unittest cho dữ liệu/boolean/freshness, SQLite bền/giới hạn, HTTP dashboard/CSRF/CSV, serial ACK, MQTT transport, payload/provision sau reboot, loại firmware cũ, state OTA từ board và CA bundle. Test MQTT dùng thư viện Paho thật với wire peer cục bộ, không phải CoreIOT thật.

Bộ kiểm tra C++ dùng chính ota_policy.h của firmware để thử HTTPS origin, metadata version/title/size/hash và nhận stream đủ/thiếu/thừa/sai magic. Build hai environment và kiểm tra firmware image được thực hiện trên PC.

HTTPS app.coreiot.io đã được kiểm tra từ PC bằng cùng nguồn CA: endpoint attributes trả 401 với token giả. Điều này chỉ xác nhận kết nối HTTPS/API công khai, không chứng minh token thật, driver TLS ESP32, flash/relay hoặc OTA vật lý.

| Hạng mục | Đã kiểm tra trên PC | Cần minh chứng tại lab |
|---|---|---|
| T08 | Mã nguồn, USB/ACK giả lập, MQTT wire test, outbox | Sensor thật lên cloud, RPC xuống relay |
| T10 | HTTP endpoint, JS syntax, CSV và thao tác qua API | Ảnh giao diện dữ liệu thật và tải |
| T14 | Native policy/stream, build, provisioning và trạng thái | Board tự HTTPS tải package được gán, boot version mới |

Đo USB RTT ít nhất 10 lệnh, tách với độ trễ cloud toàn tuyến. OTA lặp ít nhất 3 lần giữa các package2.x khác version, đo từ bắt đầu tải đến boot/UPDATED. Thử token sai, hash/size sai, mất Wi-Fi và timeout tải. Điền measurement_template.csv bằng số đo thật, không dùng ngưỡng thiết kế hay dữ liệu demo thay thực nghiệm.

## 5.1-5.3. Kết quả và hạn chế

Bản mới có Gateway/T10, radio/actuator và OTA client trực tiếp CoreIOT; source node 1 giữ nguyên. Chưa truy cập board/device token thật trong phiên này nên chưa kết luận hoàn tất thực nghiệm hoặc bảo đảm điểm T14. Điểm cần minh chứng theo yêu cầu giảng viên.

Chưa có firmware ký số, mã hóa NVS hay tự rollback app mới boot lỗi; cần USB recovery. SHA256 không thay chữ ký. Mất Wi-Fi cần reboot để bật lại OTA; board cần Internet/giờ đúng/CA phù hợp. Node 1 có thể lặp DHT cũ khi đọc lỗi, chưa có sequence phát/timestamp nguồn nên không suy packet loss chính xác chỉ từ receiver. T01 yêu cầu I2C trên Tasmota trong đề chính thức; nhóm cần xác nhận vì node 1 dùng Arduino.

## 6.1-6.4. Cài đặt và vận hành

Source mới nằm ở firmware/node_actuator, gateway và docs/member2. README_MEMBER2.md có hướng dẫn build/flash2.0.0, provision URL/token, tạo package2.0.1, MQTT config và demo. Không commit secrets.h, config.local.json hoặc dữ liệu runtime. Bundle CA công khai cần có để build.

Chạy python gateway/main.py --demo để thử offline; cloud/OTA bị tắt, database riêng. Chạy thật bỏ --demo, cấu hình MQTT theo Connectivity của lớp và COM đúng. node2.ota_enabled trong config PC là giá trị provision xuống NVS; muốn đổi trên board phải provision lại. Giao diện PC chỉ localhost, không thay app N05.

Gán package trên CoreIOT rồi chờ board tự poll hoặc dùng checkOta. Không upload firmware qua IP board/browser. Báo cáo nhóm cần tự điền danh tính/lớp/nhóm, tỷ lệ đóng góp, GitHub/video và ảnh/log thật theo DEMO_CHECKLIST.md.

## Tài liệu tham khảo

[1] Espressif Systems, Custom Base MAC. https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32s3/api-reference/system/system.html#custom-base-mac (truy cập 11/12/2026).

[2] Espressif Systems, ESP-NOW. https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/network/esp_now.html (truy cập 11/12/2026).

[3] Eclipse Foundation, Paho MQTT Python client. https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html (truy cập 11/12/2026).

[4] ThingsBoard, MQTT RPC API. https://thingsboard.io/docs/reference/mqtt-api/rpc/ (truy cập 11/12/2026).

[5] ThingsBoard, HTTP Device API và OTA. https://thingsboard.io/docs/reference/http-api/ ; https://thingsboard.io/docs/user-guide/ota-updates/ (truy cập 11/12/2026).

[6] Espressif Systems, Arduino-ESP32 2.0.17 HTTPClient. https://github.com/espressif/arduino-esp32/tree/2.0.17/libraries/HTTPClient (truy cập 11/12/2026).

## Phụ lục: tái sử dụng và AI

Tái sử dụng firmware/node_sensor của thành viên 1, giữ nguyên file gốc và kiểm tra SHA256 bằng snapshot trong Assignmen. Phần Gateway, node2, OTA, giao diện/test/tài liệu được phát triển với AI hỗ trợ. Nguồn API/thư viện và CA được ghi ở tài liệu và certs/README.md. Thành viên chịu trách nhiệm đọc hiểu, ghép thiết bị, đo/video thật và giải thích phần mình khi vấn đáp.
