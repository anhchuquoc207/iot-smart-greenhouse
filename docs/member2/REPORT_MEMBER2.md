# BÁO CÁO PHẦN THÀNH VIÊN 2

Smart Greenhouse - IoT Gateway, local interface and OTA

Ngày bàn giao: 04/12/2026. Phạm vi: T08, T10, T14 và phần node 2 phục vụ tích hợp. Tài liệu bổ sung để ghép vào IoTReport_Template.docx của nhóm; không thay báo cáo tổng, phân công/tỷ lệ đóng góp, thông tin sinh viên hay liên kết video/GitHub thực tế. Những mục chưa có thử nghiệm lab được ghi rõ, không tự chấm Done.

## 1.3-1.5. Mục tiêu, tính năng và phạm vi

Phần thành viên 2 xây dựng Gateway trên PC/Raspberry Pi để tập trung dữ liệu, kết nối CoreIOT và phân phối lệnh điều khiển. Gateway có giao diện tại chỗ để người vận hành theo dõi nhà kính, thao tác tải và xem tình trạng kết nối. Firmware node 2 hỗ trợ cập nhật qua Wi-Fi từ gói firmware do CoreIOT quản lý.

| Mã | Tính năng có thể kiểm chứng | Liên hệ công nghệ |
|---|---|---|
| F04 | Nhận gói cảm biến từ node 1 tại node 2, chuyển USB lên PC, lưu đệm và publish MQTT CoreIOT | T06 phối hợp, T08 |
| F05 | Nhận RPC CoreIOT, gửi xuống node 2 và trả kết quả sau ACK | T08 |
| F06 | Hiển thị số liệu/biểu đồ, điều khiển bơm/quạt tại PC và xuất lịch sử CSV | T10 |
| F07 | Tải gói được gán trên CoreIOT, kiểm tra SHA256, ghi phân vùng mới qua Wi-Fi và xác nhận version sau boot | T14 |
| F08 | Tắt tải khi mất cảm biến/Gateway và giới hạn thời gian bơm | Hỗ trợ vận hành T08 |

Các ngưỡng thiết kế là: heartbeat PC 2s, timeout Gateway 10s, timeout cảm biến 15s, thời gian bơm tối đa 30s, ACK command timeout tại PC 4s. Đây là cấu hình cần đo kiểm, không phải kết quả thực nghiệm. OTA mới áp dụng node 2. Node 1 gốc chưa có OTA, timestamp nguồn hay số thứ tự gói phát.

## 2.1. Kiến trúc hệ thống

Node 1 đo DHT20 và độ ẩm đất, truyền ESP-NOW đến node 2. Node 2 nhận gói, đưa vào queue và chuyển JSON một dòng qua USB. Chương trình Gateway trên PC ghi SQLite, cung cấp giao diện localhost và kết nối CoreIOT qua MQTT. Lệnh đi theo chiều ngược lại từ CoreIOT hoặc từ giao diện PC tới relay node 2. Gói OTA đi từ CoreIOT qua HTTPS tới PC, rồi từ PC qua Wi-Fi HTTP tới ESP32; USB vẫn dùng cho data và xác nhận boot.

Gateway theo tiêu chí T08 nằm trên PC, còn ESP32 node 2 là bộ thu/chấp hành. Cách tách này cho phép giữ nguyên code thành viên 1 và phát triển lưu trữ/giao diện trên Python. Chưa triển khai đồng bộ Gateway API của T15 hoặc AI T09.

## 2.3.2-2.3.3. Lớp truyền thông và Gateway

Gói ESP-NOW giữ nguyên ABI code gốc: float temp, float hum, int32 soil, tổng 12 byte. Node 2 dùng static_assert kiểm tra kích thước, loại gói sai độ dài, NaN và giá trị vượt miền. MAC STA node 2 được đặt bằng phần mềm thành 24:6F:28:AE:35:12 để khớp peer hardcode của node 1. Không thay file gốc. Địa chỉ này cần duy nhất trên mạng thử nghiệm.

ESP-NOW và Wi-Fi phải hoạt động cùng kênh vô tuyến [1]. Node 2 dùng kênh 1; router lab cần cố định Wi-Fi 2.4 GHz kênh 1 để đồng thời nhận sensor và OTA. Khi không kết nối được Wi-Fi hoặc kênh sai, node 2 ngắt Wi-Fi để tiếp tục ESP-NOW kênh 1. Cần đối chiếu kênh thực tế node 1 tại lab vì code gốc chưa tự chọn kênh.

Gateway ánh xạ temp/hum/soil thành temperature/humidity/soil_moisture. Telemetry có timestamp Unix milliseconds do PC gán khi nhận, publish QoS1 tới v1/devices/me/telemetry. SQLite outbox giữ tối đa 10.000 bản ghi và chỉ xóa sau publish ACK; dữ liệu có thể trùng theo ngữ nghĩa at-least-once. Khi đầy, bỏ bản cũ nhất và tăng bộ đếm. Lịch sử giữ 5.000 sự kiện. Không dùng timestamp PC để kết luận độ trễ đo tại cảm biến.

## 3.1-3.3. Firmware node 2 và phần cứng

Firmware mới dùng ESP32-S3, PlatformIO espressif32 6.9.0, Arduino core 2.0.17 và ArduinoJson 6.21.5. GPIO5 điều khiển relay bơm, GPIO6 điều khiển relay quạt, mặc định active LOW. Đây là sơ đồ tham khảo, cần xác nhận chân trống trên bo thật. Dùng relay có đầu vào tương thích 3.3 V và nguồn tải riêng; không cấp bơm từ GPIO.

Callback ESP-NOW chỉ kiểm tra packet và đưa mẫu vào FreeRTOS queue 16 phần tử. Vòng lặp chính xử lý serial, phát telemetry/state và kiểm tra điều kiện tự tắt. Việc này tránh thực hiện thao tác mạng hoặc in log chặn lâu trong callback Wi-Fi. Bơm bắt đầu tính giới hạn khi chuyển OFF sang ON; lệnh ON lặp trong cùng chu kỳ không gia hạn timer.

Trước khi bật GPIO, firmware đặt latch về mức relay OFF. Tải không lưu trạng thái bật qua reboot. Khi mất cảm biến hơn 15s hoặc mất heartbeat PC hơn 10s, cả hai tải tắt. Trong bảo trì OTA, tải luôn OFF và từ chối ON. ACK chỉ xác nhận trạng thái điều khiển GPIO; chưa có cảm biến dòng/lưu lượng để xác nhận tải cơ học.

## 3.4. IoT Gateway và giao diện T10

Gateway viết bằng Python 3.10 trở lên, pyserial 3.5 và paho-mqtt 2.1.0 [2]. Các tác vụ USB, MQTT, publish outbox, xử lý lệnh, OTA và web chạy tách để callback MQTT không chờ USB ACK. Lệnh setPump/setFan dùng params boolean; allOff tắt toàn bộ; getState trả snapshot kèm cờ freshness. Topic RPC request/response theo Device MQTT API [3].

Gateway tạo id serial riêng, liên hệ ACK theo id rồi mới trả RPC response. Hết 4s là kết quả chưa xác định, không báo bật thành công. Lệnh retained bị từ chối, lệnh đợi queue quá 5s bị hủy, 256 requestId gần nhất được ghi nhớ trong phiên để tránh xử lý trùng. Lệnh ON không lưu để phát lại sau restart.

Giao diện tiếng Việt tại 127.0.0.1:8765 hiển thị nhiệt độ, độ ẩm không khí/đất, biểu đồ gần đây, trạng thái node/CoreIOT, điều khiển, tiến trình OTA và xuất CSV. Giao diện chỉ bind localhost, có kiểm tra Host/CSRF cho thao tác. Khi dữ liệu cũ, giao diện khóa ON và đánh dấu trạng thái chưa xác định khi mất node. Đây là T10 trên PC; không thay ứng dụng di động N05 của thành viên 3.

## 3.6.3. Cập nhật firmware OTA T14

Thiết bị được nạp 1.0.0 lần đầu bằng USB. Script provision nhập Wi-Fi và sinh mật khẩu OTA, lưu chúng trong NVS ESP32 và config.local.json trên PC. Hai image 1.0.0/1.0.1 giữ cấu hình này qua OTA. Bảng phân vùng có app0/app1, mỗi phân vùng 0x1E0000 byte, cùng NVS và otadata, nằm trong vùng 4 MB đầu flash.

CoreIOT gán package title greenhouse-node2, version 1.0.1, SHA256 cho logical device của Gateway. Shared attributes fw_title, fw_version, fw_size, fw_checksum và fw_checksum_algorithm được Gateway đọc theo API nền tảng [4]. Gateway chỉ bắt đầu khi đúng title, khác version đang chạy và node online/OTA ready. Tệp được tải qua HTTPS Device Firmware API [5], kiểm tra kích thước, SHA256 và byte đầu ESP image.

PC chuyển firmware.bin ứng dụng bằng HTTP multipart qua LAN tới /update của node 2, có Basic Auth và header hash/size/title. ESP32 xác thực, tắt tải và ghi vào phân vùng app chưa chạy bằng Update API [6]. Firmware tính lại SHA256 trước Update.end; sai hash, thiếu byte hoặc upload bị hủy thì không commit. Sau phản hồi accepted, node reboot. Gateway chờ state serial có đúng version mục tiêu tối đa 60s trước khi phát UPDATED.

Trạng thái được ghi telemetry gồm DOWNLOADING, DOWNLOADED, VERIFIED, UPDATING, UPDATED hoặc FAILED kèm lỗi. Accepted không đủ để chứng minh cập nhật hoàn tất. T14 cần quay gói CoreIOT, version trước/sau và node hoạt động sau reboot. Chưa có chứng minh vật lý cho các bước này trong phiên tạo mã.

## 4.1-4.3. Kiểm thử và đo lường

Bộ unittest trên PC đã kiểm tra dữ liệu sai/NaN, boolean lệnh, stale data, SQLite bền qua restart/giới hạn dung lượng, giao thức HTTP dashboard/CSRF/CSV, serial command/ACK giả lập, MQTT topic/shared attributes giả lập và SHA256/metadata/multipart OTA. Kết quả cụ thể được lưu trong validation.json và test-results.txt đi kèm. Các test dùng mock/thiết bị giả, không chứng minh ESP-NOW, GPIO, Wi-Fi hay CoreIOT thật.

| Hạng mục | Trạng thái bàn giao | Minh chứng cần thêm |
|---|---|---|
| T08 Gateway | Mã nguồn và kiểm thử PC | Sensor thật lên CoreIOT và RPC xuống relay |
| T10 giao diện tại PC | Mã nguồn, endpoint HTTP được test | Ảnh giao diện với dữ liệu thật và thao tác tải |
| T14 OTA node 2 | Mã nguồn, kiểm tra image và build | Gán package CoreIOT, truyền Wi-Fi và boot version mới |

Đo USB RTT ít nhất 10 lệnh bằng rtt_ms trong CSV; tách riêng với độ trễ cloud-to-actuator cần đo toàn tuyến. Lặp OTA ít nhất 3 lần và tính mean/min/max từ thời điểm bắt đầu tải tới boot mới. Thử mất sensor, heartbeat, Internet, sai hash và sai mật khẩu OTA. Điền measurement_template.csv sau khi đo; hiện chưa có số đo vật lý để báo cáo.

## 5.1-5.3. Kết quả, hạn chế và hướng phát triển

Phần bàn giao có firmware mới node 2, Gateway PC, giao diện tại chỗ, OTA coordinator, test và hướng dẫn tích hợp; giữ nguyên source thành viên 1. Chưa thể tự kết luận hoàn thành thực nghiệm do không truy cập bo mạch và tài khoản CoreIOT thật trong phiên. Giao diện và toàn bộ luồng thực tế cần được nghiệm thu tại lab.

Mã nguồn hiện chưa ký số firmware, chưa có tự rollback sau khi app mới boot lỗi, chưa mã hóa NVS; Basic Auth LAN không thay HTTPS. Dùng mạng lab WPA2 riêng, không mở port Internet. Bản gốc node 1 có thể giữ DHT cũ khi đọc lỗi và không có sequence phát nên không thể suy ra packet loss chính xác chỉ từ log receiver. Nếu Wi-Fi node 2 mất kết nối, cần reboot để bật lại OTA; luồng USB/ESP-NOW vẫn giữ kênh 1.

T01 trong đề chính thức yêu cầu I2C trên Tasmota, trong khi node 1 dùng Arduino; nhóm cần hỏi giảng viên trước khi nhận điểm T01. Đây không phải phần đã được sửa. Có thể mở rộng chữ ký image, secure boot, rollback, timestamp/sequence/cờ sensor validity và cơ chế đồng bộ Gateway T15 ở giai đoạn sau.

## 6.1-6.4. Mã nguồn và vận hành

Phần mới đặt ở firmware/node_actuator, gateway và docs/member2. README_MEMBER2.md có lệnh tạo môi trường, build/flash, provision Wi-Fi, cấu hình COM/token/CoreIOT, chạy thật và demo. Không commit secrets.h, config.local.json hay dữ liệu runtime. Dùng cùng một CoreIOT logical device/token cho telemetry, RPC và package OTA node 2.

Chạy python gateway/main.py --demo để thử offline; chế độ này luôn tắt cloud/OTA và lưu database riêng. Chạy thật bỏ --demo, bật coreiot.enabled và node2.ota_enabled trong config local sau khi xác nhận Wi-Fi. Nhóm ghép dashboard/RuleChain/app theo INTEGRATION.md; chỉ tự đánh giá Done sau khi hoàn tất bằng chứng ở DEMO_CHECKLIST.md. Repository/video/class/group/student ID và tỷ lệ đóng góp phải do nhóm điền bằng thông tin thực tế.

## Tài liệu tham khảo

[1] Espressif Systems, ESP-NOW, ESP-IDF Programming Guide. https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/api-reference/network/esp_now.html (truy cập 04/12/2026).

[2] Eclipse Foundation, Paho MQTT Python Client API. https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html (truy cập 04/12/2026).

[3] ThingsBoard, MQTT RPC API. https://thingsboard.io/docs/reference/mqtt-api/rpc/ (truy cập 04/12/2026).

[4] ThingsBoard, MQTT Attributes API. https://thingsboard.io/docs/reference/mqtt-api/attributes/ (truy cập 04/12/2026).

[5] ThingsBoard, HTTP Device API. https://thingsboard.io/docs/reference/http-api/ (truy cập 04/12/2026).

[6] Espressif Systems, Arduino-ESP32 2.0.17 OTA Web Updater example. https://github.com/espressif/arduino-esp32/blob/2.0.17/libraries/Update/examples/OTAWebUpdater/OTAWebUpdater.ino (truy cập 04/12/2026).

## Phụ lục: nguồn tái sử dụng và AI

Tái sử dụng: firmware/node_sensor của thành viên 1 được giữ nguyên; đối chiếu SHA256 theo member2-original-sha256.json và tools/member2_snapshot.py tại Assignmen. Code Gateway, bridge/actuator, OTA coordinator, giao diện và test là phần mới được tạo với AI hỗ trợ. API và thư viện tham khảo từ nguồn chính thức [1]-[6]. Thành viên 2 có trách nhiệm đọc hiểu, kiểm tra tích hợp ở lab, thực hiện đo/video và giải thích khi vấn đáp theo quy định đề bài.
