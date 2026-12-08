# Hợp đồng tích hợp cho thành viên 1 và 3

## Kiến trúc và trách nhiệm

Thành viên 1 giữ nguyên `firmware/node_sensor` và phần cảm biến/ESP-NOW. Thành viên 2 cung cấp `firmware/node_actuator`, Gateway PC, T10 và OTA cho node 2. Thành viên 3 cấu hình device/dashboard/template, RuleChain/cảnh báo CoreIOT và app N05. Phần mới dùng một CoreIOT logical device cho toàn bộ stream của nhà kính. Không bật cờ gateway/T15 chỉ để nhận telemetry; adapter đang dùng Device API.

## Telemetry và state

| Key | Kiểu | Ý nghĩa |
|---|---|---|
| `temperature` | number | Nhiệt độ không khí °C, từ float `temp` node 1 |
| `humidity` | number | Độ ẩm không khí %, từ float `hum` |
| `soil_moisture` | number | Độ ẩm đất %, từ int32 `soil` đã quy đổi tại node 1 |
| `sensor_mac` | string | MAC nguồn ESP-NOW, để đối chiếu đúng node lab |
| `seq` | integer | Số gói nhận hợp lệ tại node 2 kể từ reboot; không phải sequence phát |
| `node_uptime_ms` | integer | millis tại node 2 lúc nhận gói, không phải giờ cảm biến |
| `pump`, `fan` | boolean | Trạng thái GPIO logic trong state mới nhất |
| `sensor_online`, `node_online` | boolean | Còn dữ liệu mới/còn state USB mới |
| `actuator_state_known` | boolean | Chỉ diễn giải pump/fan là hiện tại khi true |
| `current_fw_title`, `current_fw_version` | string | Tên và version từ firmware node 2 |
| `fw_state`, `fw_error` | string | Tiến trình OTA và mã lỗi |
| `data_source` | string | `espnow` cho dữ liệu thật; `simulation` chỉ tồn tại ở demo offline |

Gateway publish QoS1 tới `v1/devices/me/telemetry` dạng:

```json
{"ts":1796346000000,"values":{"temperature":28.2,"humidity":70,"soil_moisture":25,"data_source":"espnow"}}
```

Timestamp trên là **ví dụ giao thức**, không phải kết quả đo. `ts` thật là Unix milliseconds tại PC khi nhận, PC cần đồng bộ giờ. QoS1 là at-least-once: có thể gửi trùng sau mất kết nối. SQLite outbox giữ tối đa 10.000 bản ghi, đầy sẽ bỏ bản cũ nhất và dashboard hiển thị bộ đếm. Lịch sử giữ 5.000 sự kiện, xuất CSV từ T10. Timestamp hiện tại không phản ánh độ trễ sensor -> cloud vì node 1 không gửi thời gian đo.

## RPC cho dashboard, app và RuleChain

Thiết lập dashboard button/switch gửi **server-side two-way RPC**. Params phải là boolean JSON, không phải chuỗi hay object.

```json
{"method":"setPump","params":true}
{"method":"setPump","params":false}
{"method":"setFan","params":true}
{"method":"setFan","params":false}
{"method":"allOff","params":null}
{"method":"getState","params":null}
```

Topics:

```text
CoreIOT -> PC: v1/devices/me/rpc/request/<requestId>
PC -> CoreIOT: v1/devices/me/rpc/response/<requestId>
PC -> node2: {"id":"local-id","method":"setPump","params":true}\n
node2 -> PC: {"type":"ack","id":"local-id","ok":true,"error":"","pump":true,"fan":false}\n
```

Gateway thêm `rtt_ms` cho thời gian khứ hồi USB command/ACK. `getState` trả snapshot có cờ freshness. ACK xác nhận GPIO logic, chưa có cảm biến dòng/lưu lượng để chứng minh bơm cơ khí hoạt động. Các lỗi thường gặp: `sensor_or_gateway_stale`, `ota_in_progress`, `boolean_required`, `unknown_method`, `serial_disconnected`, `ack_timeout_outcome_unknown`. Khi timeout, kiểm tra state rồi quyết định; không hiển thị đã bật. Gateway từ chối retained RPC, chặn lệnh tồn trong queue >5s, ghi nhớ 256 requestId gần nhất trong phiên chạy để tránh xử lý trùng. Không lưu lệnh điều khiển để tự phát lại sau restart.

RuleChain cần chỉ dùng mẫu **mới đang tới**, bỏ gói backfill có `ts` quá cũ và xác nhận node/cảm biến online trước khi phát lệnh ON. Gateway/node còn chặn ON nếu cảm biến cũ. RuleChain gợi ý dùng ngưỡng đất <30% bật, >40% tắt, giới hạn tần suất tưới/cooldown; node luôn giới hạn mỗi lần bơm 30s. Nếu RuleChain cứ gửi ON sau mỗi mẫu khô, bơm có thể bắt đầu chu kỳ mới sau khi timeout; thành viên 3 phải đặt khoảng nghỉ theo kịch bản tưới. Khi manual và auto cùng hoạt động, lệnh đến sau có hiệu lực; nên tắt auto trong lúc demo manual để quan sát rõ.

## Luồng serial khác

Node 2 gửi JSON một dòng `type:telemetry` khi nhận gói và `type:state` mỗi giây. Gateway gửi `{"method":"heartbeat"}` mỗi 2s. Mất heartbeat 10s hoặc mẫu cảm biến 15s sẽ tắt cả hai tải. Không có EEPROM lưu trạng thái bật.

`configureNetwork` chỉ dùng trên USB bởi `provision.py`, không expose qua cloud hay giao diện. Thông tin Wi-Fi và mật khẩu OTA được ghi NVS, giữ nguyên khi thay phân vùng app. Cổng USB là ranh giới tin cậy lab; firmware không mã hóa NVS và chưa có Secure Boot/chữ ký firmware. Tắt nguồn/đóng Gateway trước khi thay dây tải.

## Đối chiếu giao thức thực tế

Các API được triển khai theo tài liệu chính thức ThingsBoard [MQTT attributes](https://thingsboard.io/docs/reference/mqtt-api/attributes/), [MQTT RPC](https://thingsboard.io/docs/reference/mqtt-api/rpc/) và [HTTP device API](https://thingsboard.io/docs/reference/http-api/). Cần xác nhận instance CoreIOT của lớp hỗ trợ các endpoint này. Không có token/tài khoản instance trong dữ liệu đầu vào nên bộ bàn giao chưa kết nối live hay tạo dashboard thay thành viên 3.
