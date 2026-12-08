# OTA node 2 từ CoreIOT

## Chuẩn bị

1. Build hai environment `node2_v1` và `node2_v2`; nạp `node2_v1` bằng USB **vào node 2**. Code node 1 giữ nguyên.
2. Chạy `gateway/provision.py --port COMx` để lưu Wi-Fi/OTA password. Node 2 và PC cùng LAN có thể liên lạc, router 2.4 GHz cố định kênh 1. Giữ dây USB cho data/heartbeat/ACK; dữ liệu cập nhật firmware sẽ truyền qua Wi-Fi.
3. Chạy Gateway thật, xác nhận local dashboard báo `greenhouse-node2 / 1.0.0`, IP và OTA ready. Cấu hình `node2.base_url` khớp IP, mật khẩu từ provision đã lưu. Bật `coreiot.enabled` và xác nhận telemetry trên device CoreIOT. Đặt `node2.ota_enabled:true` để cho phép cài gói được gán từ CoreIOT.

## Tạo và gán gói firmware

Trên CoreIOT của lớp, mở mục OTA/Firmware packages (tên menu tùy bản triển khai), tạo package loại Firmware:

| Trường | Giá trị |
|---|---|
| Title | `greenhouse-node2` |
| Version | `1.0.1` |
| File | `firmware/node_actuator/.pio/build/node2_v2/firmware.bin` |
| Checksum algorithm | `SHA256` |
| Target | Device đang dùng token của Gateway |

Không upload `bootloader.bin`, `partitions.bin`, `firmware.elf`, merged/full-flash image hay file node 1. Nếu server tự tính checksum, đối chiếu bằng `Get-FileHash ... -Algorithm SHA256`. Nếu server chỉ cung cấp thuật toán khác, chọn/tạo gói SHA256; code chủ động từ chối MD5. Gán package cho đúng device/profile theo UI; không tự tạo shared attributes khi CoreIOT có cơ chế gán package chuẩn.

Sau khi gán, shared attributes phải có đủ:

```json
{
  "fw_title":"greenhouse-node2",
  "fw_version":"1.0.1",
  "fw_size":123456,
  "fw_checksum_algorithm":"SHA256",
  "fw_checksum":"64_ky_tu_hex_sha256_thuc_te_cua_file"
}
```

`fw_size` và checksum ở ví dụ phải là số/hash thật của file build. Đây là metadata minh họa, không chép nguyên giá trị mẫu lên server.

## Luồng chạy trong mã nguồn

Gateway subscribe shared attribute updates và request chúng lại mỗi lần MQTT reconnect. Khi có gói khác version đang chạy, đúng title, node online/OTA ready và OTA enabled:

1. Tải từ `https://<CoreIOT>/api/v1/<token>/firmware?title=...&version=...`. Không theo HTTP redirect, kiểm chứng TLS. Không ghi token/URL bí mật vào log lỗi.
2. Kiểm tra title, kích thước, byte đầu ESP image, giới hạn phân vùng và SHA256 trước khi chuyển tiếp.
3. Gửi multipart `POST http://<node2-ip>/update` qua LAN Wi-Fi, Basic Auth admin/OTA password, kèm `X-SHA256`, `X-Firmware-Size`, `X-Firmware-Title`.
4. Node 2 xác thực, tắt tải, chặn ON, ghi vào phân vùng app không hoạt động. Hash lần nữa trên node. Chỉ sau khi đủ byte và đúng hash, `Update.end()` mới chọn app mới cho lần boot sau.
5. Node trả accepted, reboot. Gateway chờ state USB cho đúng title/version mới tối đa 60s rồi mới báo `UPDATED`. Accepted một mình chưa được coi là thành công.

Trạng thái ghi telemetry: `DOWNLOADING -> DOWNLOADED -> VERIFIED -> UPDATING -> UPDATED`, hoặc `FAILED` cùng mã lỗi. Retry cùng metadata sau tối thiểu 60s. Khi hủy tải/checksum sai, không chọn app dở dang. Cấu hình Wi-Fi ở NVS được giữ qua OTA. Nếu app mới boot nhưng lỗi logic vẫn cần USB recovery: chưa bật tự rollback dựa vào kiểm tra sức khỏe sau boot và chưa ký số firmware.

## Ca lỗi phải thử tại lab

| Ca | Kết quả cần quan sát |
|---|---|
| Đúng gói 1.0.1 từ CoreIOT | Version node đổi 1.0.0 -> 1.0.1; fw_state UPDATED sau boot |
| Sai checksum hoặc size | Không gửi/không commit image; FAILED; version cũ giữ nguyên |
| Sai password node 2 | HTTP 401, FAILED, không cập nhật |
| Ngắt Wi-Fi giữa lúc upload | Upload thất bại, app cũ vẫn boot; reboot node để bật lại OTA |
| Bơm đang ON khi OTA | Tải OFF trước khi ghi flash; sau boot vẫn OFF |
| Dùng lại cùng version | Không lặp OTA khi current title/version đã khớp |

HTTP Basic Auth trên LAN không mã hóa; dùng mạng lab riêng có WPA2 và không mở port Internet. SHA256 xác minh dữ liệu, không thay chữ ký/xác thực tác giả. USB cấu hình và MQTT token đều cần giữ cục bộ.

Tài liệu nền tảng: [ThingsBoard OTA](https://thingsboard.io/docs/user-guide/ota-updates/), [HTTP Device API](https://thingsboard.io/docs/reference/http-api/), [Espressif OTA Web Updater](https://github.com/espressif/arduino-esp32/blob/2.0.17/libraries/Update/examples/OTAWebUpdater/OTAWebUpdater.ino). Luồng relay từ CoreIOT qua PC tới HTTP OTA trên ESP32 do phần thành viên 2 triển khai; cần chạy chứng minh trên instance CoreIOT thực tế.
