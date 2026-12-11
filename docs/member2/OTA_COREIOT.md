# OTA v2: ESP32 tự tải trực tiếp từ CoreIOT

Luồng được đổi theo yêu cầu “Dùng CoreIoT, để board tự tải về”. Node 2 tự GET shared attributes/file firmware và POST trạng thái qua HTTPS Device API; PC không chuyển tiếp file .bin, board không có trang upload /update.

## Chuyển từ firmware cũ

1. Dừng Gateway/Serial Monitor và nạp node2_v1 **2.0.0 qua USB** vào node 2. Chạy build cả hai environment để có 2.0.1.
2. Chạy python gateway/provision.py --port COMx. Nhập Wi-Fi 2.4 GHz kênh 1, https://app.coreiot.io và token của device CoreIOT.
3. Giữ USB để thấy trạng thái trên PC; kiểm tra ota_mode=coreiot_http_pull, ota_configured=true, wifi_ready=true, current_fw_version=2.0.0.
4. Bỏ gán các package 1.x cũ. V2 chỉ nhận version 2.x đúng title và SHA256. Đặt version khác khi đổi nội dung file.

Cấu hình được lưu NVS. Không còn OTA password/base_url upload trên LAN; IP của board không phải đích chuyển firmware. provision.py từ chối firmware 1.x để tránh cấu hình nhầm giao thức. node2.ota_enabled trong config PC là giá trị dùng khi provision; chạy lại provision để thay cờ lưu trên board.

## Tạo package trên CoreIOT

| Trường | Giá trị |
|---|---|
| Loại | Firmware, upload binary file |
| Title | greenhouse-node2 |
| Version | 2.0.1 |
| File | firmware/node_actuator/.pio/build/node2_v2/firmware.bin |
| Checksum | SHA256 |
| Device | Device có access token đã provision vào board |

Không dùng file bootloader, partitions, ELF, merged image hay firmware node 1. Lấy đúng size/hash từ build hoặc releases/firmware-metadata.json mới. Mục gán firmware/package có thể khác tên giữa các bản UI CoreIOT; xác nhận shared attributes của device sau khi gán có fw_title, fw_version, fw_size, fw_checksum và fw_checksum_algorithm.

## Board tự thực hiện

- Mỗi khoảng 30s, ESP32 gửi GET /api/v1/TOKEN/attributes?sharedKeys=fw_title,fw_version,fw_size,fw_checksum,fw_checksum_algorithm tới CoreIOT.
- Khi có gói 2.x khác version đang chạy, đúng title/size/algorithm/hash, board tắt tải và chờ xác nhận GPIO OFF.
- ESP32 gửi GET /api/v1/TOKEN/firmware?title=...&version=... tới chính CoreIOT.
- HTTPClient đọc stream (hỗ trợ cả chunked), kiểm tra magic/kích thước và tính SHA256 trong khi ghi staging partition. File không được giữ toàn bộ trong RAM.
- Đủ byte, đúng hash mới ghi marker version vào NVS, gọi Update.end và reboot.
- Sau boot, version thật khớp marker mới báo UPDATED qua POST /api/v1/TOKEN/telemetry cùng current_fw_title/current_fw_version/fw_version. Marker được xóa sau khi server chấp nhận báo cáo.
- Serial cũng phát tiến trình cho dashboard PC. PC chỉ quan sát; không có hàm tải/upload firmware thay board.

Task mạng chạy riêng để serial/heartbeat và giới hạn bơm tiếp tục hoạt động. Có thể yêu cầu kiểm tra sớm bằng checkOta (không truyền URL/file). Node tự kiểm tra và cập nhật ngay cả khi Gateway PC tắt; relay vẫn OFF khi mất heartbeat PC theo chính sách điều khiển.

## HTTPS và đồng hồ

Firmware nhúng bundle CA Mozilla/certifi công khai. Không có setInsecure hay fallback HTTP; không theo redirect. Node dùng SNTP hoặc Unix time từ USB Gateway để xác minh thời hạn chứng chỉ. PC/lab phải có giờ đúng và node 2 có Internet. Nếu CA riêng của lab, bổ sung CA và rebuild theo certs/README.md.

Đã kiểm tra từ PC: HTTPS app.coreiot.io được xác minh bằng cùng nguồn CA, endpoint attributes trả 401 với token giả. Đây không phải kiểm thử token thật hay TLS trên board. Token thực tế nhập cục bộ; không gửi lên chat/GitHub.

## Ca nghiệm thu

| Ca | Kết quả cần có |
|---|---|
| Package 2.0.1 hợp lệ từ CoreIOT | Board tự tải; version 2.0.0 -> 2.0.1; UPDATED sau boot |
| Hash/size/title/algorithm sai | FAILED; không chọn image chưa xác minh |
| Package 1.x còn gán | Từ chối metadata, không quay về luồng OTA cũ |
| Token sai | attributes_http_401/firmware_http_401, version giữ nguyên |
| Chặn HTTPS/đồng hồ sai | FAILED, không tắt xác minh TLS để lách lỗi |
| Mất Wi-Fi giữa lúc tải | Hủy ghi/không commit; reboot để bật lại Wi-Fi/OTA |
| Bơm đang ON khi có update | OFF trước Update.begin; ON bị chặn khi maintenance |
| Gói đã khớp current version | Không tải/cập nhật lặp |
| Version trong file không khớp metadata | Chưa báo UPDATED; sửa package, USB recovery/provision lại nếu cần |

NVS chưa mã hóa và image chưa ký số; SHA256 không thay chữ ký. A/B staging giúp không chọn image thiếu/sai hash, nhưng chưa bật tự rollback sau khi app mới boot lỗi. Luôn giữ USB recovery.

## Nguồn API chính thức

- https://thingsboard.io/docs/reference/http-api/
- https://thingsboard.io/docs/user-guide/ota-updates/
- https://github.com/thingsboard/thingsboard/blob/master/common/transport/http/src/main/java/org/thingsboard/server/transport/http/DeviceApiController.java
- https://github.com/espressif/arduino-esp32/tree/2.0.17/libraries/HTTPClient
- https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32s3/api-reference/system/system.html#custom-base-mac

Điểm T14 do giảng viên xét theo chạy thật và minh chứng; code/build không tự bảo đảm điểm.
