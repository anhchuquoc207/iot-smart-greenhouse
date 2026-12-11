# Hợp đồng tích hợp - Gateway và CoreIOT pull OTA v2

## Trách nhiệm

Node 1 giữ nguyên code cảm biến/ESP-NOW của thành viên 1. Thành viên 2 làm node_actuator, Gateway Python T08, giao diện PC T10 và OTA T14. Thành viên 3 ghép dashboard/RuleChain/cảnh báo và app N05.

Một logical device CoreIOT/token được dùng cho PC MQTT telemetry/RPC và board HTTP OTA. HTTPS song song không tạo thêm MQTT client trên board. Gateway chưa dùng Gateway API T15.

## Telemetry

| Key | Ý nghĩa |
|---|---|
| temperature | Nhiệt độ °C từ float temp node 1 |
| humidity | Độ ẩm không khí % từ float hum |
| soil_moisture | Độ ẩm đất % từ int32 soil |
| sensor_mac | MAC nguồn ESP-NOW |
| seq | Số gói nhận tại node 2, không phải sequence phát |
| node_uptime_ms | millis node 2 khi nhận gói |
| pump, fan | Trạng thái GPIO logic |
| sensor_online, node_online | Freshness của mẫu và USB state |
| actuator_state_known | Chỉ diễn giải trạng thái tải hiện tại khi true |
| current_fw_title, current_fw_version | Firmware node 2 |
| fw_state, fw_error, fw_version, ota_mode | Board tự POST qua HTTPS cho tiến trình OTA |

PC publish QoS1 tới v1/devices/me/telemetry với envelope ts/values. Timestamp là Unix milliseconds lúc PC nhận; không phải giờ đo từ node 1. SQLite outbox 10.000 bản ghi, chỉ xóa sau publish ACK, có thể gửi trùng. Khi đầy bỏ bản cũ nhất và tăng bộ đếm. History 5.000 sự kiện, xuất CSV qua T10.

Board là nguồn báo fw_state qua HTTP. PC đọc state/ota event để hiển thị và ghi history cục bộ; không phát lại tiến trình OTA cũ qua outbox, tránh ghi đè UPDATED bằng trạng thái cũ sau mất mạng.

## RPC

CoreIOT -> PC: v1/devices/me/rpc/request/ID.
PC -> CoreIOT: v1/devices/me/rpc/response/ID.

| Method | Params | Tác dụng |
|---|---|---|
| setPump | boolean true/false | Điều khiển relay bơm |
| setFan | boolean true/false | Điều khiển relay quạt |
| allOff | null | Tắt cả hai |
| getState | null | Snapshot trạng thái/freshness |
| checkOta | null | Đánh thức board kiểm tra CoreIOT sớm; không chuyển file |

Params cho tải phải là boolean JSON, không dùng string/object. PC tạo id USB, đợi ACK tối đa 4s. Timeout là kết quả chưa xác định, cần đọc state mới. ACK xác nhận GPIO, chưa có phản hồi dòng/lưu lượng. Retained RPC bị từ chối; queue >5s bị hủy; ghi nhớ 256 requestId gần nhất trong phiên. Không lưu ON để tự phát lại sau restart.

Firmware dùng heartbeat PC 2s, timeout 10s; mẫu sensor timeout 15s; bơm tối đa 30s. Trong OTA maintenance, chặn ON, vẫn nhận allOff. Tắt auto RuleChain khi demo manual. RuleChain cần bỏ telemetry backfill quá cũ, kiểm tra online và đặt cooldown tưới để tránh ON lặp sau mỗi lần bơm tự hết 30s.

## USB và cấu hình

Gói ESP-NOW gốc giữ nguyên 12 byte float/float/int32. MAC STA/base node 2 được đặt trước Wi-Fi, đọc lại xác nhận; không ghi eFuse. Dùng cùng kênh 1 và chỉ một board mang địa chỉ cố định của nhóm.

Serial JSON một dòng, giới hạn 2047 byte. configureNetwork chỉ dùng USB bởi provision.py, không expose qua RPC/giao diện. Nó lưu SSID/password, HTTPS origin/token, ota_enabled và configuration_id vào một JSON NVS rồi reboot. Script đối chiếu configuration_id sau boot, từ chối firmware cũ và retry khi task mạng bận. Password/token không xuất hiện trong state/ACK. NVS chưa mã hóa.

Heartbeat có unix_time để khởi tạo clock nếu SNTP chưa thành công. Task HTTPS riêng, không chặn vòng serial/GPIO; task đợi vòng điều khiển xác nhận tải OFF trước khi ghi flash.

## OTA CoreIOT

Board tự poll HTTP shared attributes mỗi 30s và tự GET firmware từ CoreIOT. PC vẫn quan sát metadata MQTT để chẩn đoán, không thực thi chuyển file. Không còn endpoint upload /update, password OTA LAN, base_url node 2 hoặc yêu cầu PC truy cập IP node.

Trình tự package và demo ở OTA_COREIOT.md. Firmware mới 2.0.0/2.0.1; sau chuyển đổi cần nạp bootstrap USB và provision URL/token. Bản 1.x/package cũ bị từ chối. Chỉ dùng file application đúng board/title/version/checksum. Chưa có signed image/automatic rollback.

API: https://thingsboard.io/docs/reference/http-api/ và https://thingsboard.io/docs/reference/mqtt-api/rpc/. Cần chạy với device/token thật của CoreIOT lớp để nghiệm thu.
