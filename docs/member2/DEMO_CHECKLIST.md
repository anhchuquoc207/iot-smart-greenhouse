# Nghiệm thu và quay demo - thành viên 2 v2

Build/test trên PC không thay cho minh chứng ESP-NOW/relay/CoreIOT/OTA thật. Thư mục evidence/ dành cho ảnh/log/video lab; không dùng dữ liệu --demo để nhận điểm phần cứng.

## Chuẩn bị

- Hai ESP32-S3; giữ nguyên node_sensor. Kiểm tra chân cảm biến node 1 theo code thành viên 1.
- Relay node 2 GPIO5/6 active LOW, nguồn tải riêng; thử không tải trước.
- Router/AP 2.4 GHz cố định kênh 1, node 2 có Internet.
- Nạp node2_v1 version2.0.0 bằng USB. Provision Wi-Fi, https://app.coreiot.io, token đúng device.
- Giữ USB, đóng Serial Monitor khi chạy Gateway; chọn đúng COM. Cloud MQTT host/port/TLS đúng theo Connectivity.
- Xác nhận PHẦN CỨNG / LIVE, MAC node 2 đúng, ota_mode=coreiot_http_pull, ota_ready=true.
- Bỏ gán package1.x; build2.0.1 và lấy đúng firmware.bin ứng dụng.

## Timeline gợi ý 4-5 phút phần bạn

| Đoạn | Nội dung | Minh chứng |
|---|---|---|
| 0:00-0:40 | Node1 -> ESP-NOW -> node2 -> USB PC -> MQTT CoreIOT | E01_architecture, E02_hardware |
| 0:40-1:30 | Đổi độ ẩm đất, dữ liệu thật lên local và CoreIOT | E03_local_live, E04_coreiot_live |
| 1:30-2:20 | RPC CoreIOT điều khiển relay, ACK/state trên PC | E05_rpc, CSV RTT |
| 2:20-2:50 | Điều khiển local T10, xuất CSV | E06_local_control |
| 2:50-3:20 | Mất node1 >15s, tải OFF, ON bị chặn | E07_failsafe |
| 3:20-4:40 | Trên CoreIOT tạo/gán package2.0.1, board tự tải HTTPS và reboot | E08_package, E09_ota_before, E10_ota_after |

Timeline là kế hoạch, chưa phải timestamp video thực tế. Với demo nhóm5-10 phút, chừa thời gian cho thành viên1 và3.

Khi quay T14, cho thấy không có thao tác upload .bin vào IP board/browser. Thao tác duy nhất về firmware là tạo/gán package trên CoreIOT; tự chờ30s hoặc yêu cầu checkOta. Sau boot phải thấy version2.0.1 và UPDATED trên CoreIOT. Có thể tắt Gateway trong một lần thử để chứng minh board vẫn tự tải/báo cáo; relay sẽ OFF do mất heartbeat theo thiết kế.

## Đo thật cho Chương4

1. Ít nhất10 lệnh điều khiển và thống kê USB command/ACK RTT từ CSV. RTT này không phải độ trễ cloud toàn tuyến; đo toàn tuyến riêng bằng timestamp/đo video.
2. Lặp mất sensor15s, mất heartbeat10s, bơm tối đa30s. Ngưỡng là thiết kế, số đo cần lấy từ lab.
3. OTA ít nhất3 lần giữa các package2.x khác version. Lấy thời gian từ DOWNLOADING đến boot mới/UPDATED trên CoreIOT. Giữ nguyên version cho một nội dung file, không đổi binary dưới cùng version.
4. Thử token sai, SHA/size sai, mất Wi-Fi giữa tải, package1.x cũ. Kiểm tra không commit image lỗi.
5. Kiểm tra mất Internet Gateway: outbox tăng và gửi bù đúng timestamp cũ sau hồi mạng.
6. Không suy ra ESP-NOW packet loss chỉ từ seq receiver: sender gốc chưa có sequence phát. Cần đếm độc lập sender/receiver cùng khoảng đo.

Điền measurement_template.csv bằng số thật. Không tick Done trước khi có ảnh/log/video tương ứng. T14 áp dụng node2; chưa OTA node1.

## Vấn đáp và công khai AI

Giải thích Gateway ở PC/T08; packet12byte/MAC/kênh; callback queue; RPC và USB ACK; SQLite/QoS1; hai app partition; HTTPS trust roots/clock; checksum trước commit; marker NVS và xác nhận version sau boot; task GPIO xác nhận OFF trước ghi flash.

Hạn chế: chưa ký firmware, NVS chưa mã hóa, chưa tự rollback app mới lỗi; Wi-Fi mất cần reboot để bật lại OTA; DHT cũ ở node1 có thể lặp nếu đọc lỗi. Code/thư viện và AI cần được khai báo theo đề bài; thành viên tự đọc hiểu, ghép phần cứng, đo và chịu trách nhiệm kết quả.
