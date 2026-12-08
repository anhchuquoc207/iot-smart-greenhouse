# Kịch bản nghiệm thu và quay demo phần thành viên 2

## Trạng thái bàn giao

Code đã có và có bộ test PC. Những kết quả trong test đều dùng thiết bị/mock giả lập, không thay cho ảnh/video lab. Chưa có quyền truy cập bo ESP32-S3 hoặc instance CoreIOT của người dùng trong phiên làm việc nên chưa xác nhận thực nghiệm T08/T10/T14.

## Trước khi quay

- Nạp đúng bo node 1 và node 2; **không sửa source thành viên 1**. DHT20 I2C GPIO11/12, đất GPIO2 theo code gốc.
- Xác nhận relay GPIO5/6, kích LOW phù hợp bo thực tế, thử không tải, rồi nối tải nguồn riêng.
- Router 2.4 GHz kênh 1; PC Internet và truy cập được IP node 2, không bị client isolation.
- Provision Wi-Fi, kiểm tra config COM/token/hostname/OTA URL/password. Đóng mọi Serial Monitor đang giữ cổng của node 2.
- Bật hai node, chạy Gateway **không có --demo**. Nhãn phải PHẦN CỨNG / LIVE.
- Lưu minh chứng vào `docs/member2/evidence/` với tên dưới đây; che mật khẩu/token trước khi đưa GitHub/video.

## Đoạn quay đề xuất, khoảng 4-5 phút cho phần bạn

| Thời lượng gợi ý | Nội dung | Bằng chứng |
|---|---|---|
| 0:00-0:40 | Giải thích node 1 -> ESP-NOW -> node 2 USB -> PC MQTT CoreIOT | E01_architecture.jpg, E02_hardware.jpg |
| 0:40-1:30 | Thay đổi độ ẩm đất; local dashboard và CoreIOT cùng nhận mẫu thật | E03_local_live.png, E04_coreiot_live.png |
| 1:30-2:20 | Gửi setPump/setFan từ CoreIOT; quay relay và ACK/state tại PC | E05_rpc.png, CSV command có rtt_ms |
| 2:20-2:50 | Bật/tắt từ local dashboard, xuất CSV; nêu T10 | E06_local_control.png |
| 2:50-3:20 | Tắt nguồn node 1, chờ >15s; tải tự tắt và lệnh ON bị chặn | E07_failsafe.mp4 |
| 3:20-4:40 | Quay version 1.0.0, gán package 1.0.1 CoreIOT; trạng thái OTA và reboot đổi version | E08_package.png, E09_ota_before.png, E10_ota_after.png |

Cho demo tổng 5-10 phút của nhóm, điều chỉnh thời lượng để còn phần cảm biến của thành viên 1, RuleChain/cảnh báo/app của thành viên 3. Timeline ở đây là đề xuất, không phải timestamp video đã quay.

## Đo thật cho Chương 4

1. Làm ít nhất 10 lệnh CoreIOT bật/tắt khi cảm biến đang online, lưu CSV sau đó. `rtt_ms` đo từ PC gửi USB đến ACK USB; **không gọi đây là độ trễ toàn tuyến cloud**. Đo cloud end-to-end bằng quay cùng màn hình thao tác và relay hoặc timestamp đồng bộ ở hai đầu.
2. Thử bơm tối đa 30s, mất cảm biến 15s, mất heartbeat10s; ghi thời gian thực tế min/mean/max qua nhiều lần. Ngưỡng là cấu hình, chưa phải số đo.
3. OTA ít nhất 3 lần giữa hai version khác nhau, lấy thời điểm bắt đầu tải tới state version mới trong history. Muốn quay lại 1.0.0 thì gán gói title đúng version1.0.0; không dùng lại một version để chỉ định hai nội dung khác nhau.
4. Kiểm tra mất Internet: telemetry outbox tăng, hồi mạng gửi bù với timestamp lúc PC nhận. Chỉ hiển thị/truyền dữ liệu thật, không chạy demo cloud.
5. Không tính tỷ lệ mất ESP-NOW bằng `seq` tại receiver. Code sender gốc chưa có sequence truyền nên cần đếm độc lập từ log sender và receiver trên cùng khoảng đo, hoặc thống nhất với thành viên 1 mở rộng ở giai đoạn khác.

Mẫu điền số đo trống: `measurement_template.csv`. Điền sau khi đo; không dùng số giả. Trong báo cáo tự đánh giá, chỉ tick Done khi đã có bằng chứng tương ứng. T14 hiện áp dụng node 2, không khẳng định node 1 đã được OTA.

## Nội dung cần bạn giải thích khi vấn đáp

- Vì sao Gateway nằm trên PC (đúng T08), ESP32 node 2 chỉ bridge/actuator?
- Vì sao packet phải giữ đúng 12 byte, và MAC node 2 phải khớp đích hardcode?
- Vì sao ESP-NOW và Wi-Fi cần cùng kênh, channel khác band thế nào?
- Vì sao callback ESP-NOW chỉ đưa queue, không làm MQTT/HTTP/Serial blocking?
- RPC requestId và serial id khác nhau; ACK GPIO khác MQTT publish ACK.
- Vì sao QoS1 cần SQLite outbox, có thể gửi trùng và không lưu ON để phát lại sau restart?
- Vì sao cần hai app partition, SHA256 hai lần và xác nhận version sau boot?
- Hạn chế: OTA LAN HTTP, chưa signed image/rollback tự động; node 1 có thể lặp DHT cũ nếu đọc lỗi.

## Công khai AI

Theo quy định đề bài, ghi rõ đã dùng AI hỗ trợ đọc yêu cầu, thiết kế phần Gateway/actuator/OTA, viết mã, test và tài liệu. Thành viên chịu trách nhiệm đọc hiểu, ghép phần cứng, kiểm tra instance CoreIOT, thực hiện đo/video và xác nhận kết quả. Không tự nhận đã thử phần cứng trong phiên tạo mã này.
