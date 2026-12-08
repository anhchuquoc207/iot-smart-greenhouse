/*
 * PROJECT: Smart Greenhouse - Node 1 (Sensor Node)
 * Framework: PlatformIO (ESP32-S3 / Yolo UNO)
 * - DHT20 cắm vào cổng I2C1 (SDA = GPIO 11, SCL = GPIO 12)
 * - Cảm biến độ ẩm đất V1.2 cắm vào chân A1 (GPIO 2)
 */

#include <Arduino.h>
#include <esp_now.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <Wire.h>
#include "DHT20.h"

#define SOIL_PIN 2 

#define ESPNOW_CHANNEL 1

uint8_t broadcastAddress[] = {0x24, 0x6F, 0x28, 0xAE, 0x35, 0x12};

typedef struct struct_message {
    float temp;
    float hum;
    int soil;
} struct_message;

struct_message sensorData;
esp_now_peer_info_t peerInfo;

DHT20 DHT;

// Biến cờ lưu trạng thái gửi ESP-NOW để tránh xung đột Serial
volatile bool sendSuccess = false;
volatile bool dataSentFlag = false;

void OnDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
  sendSuccess = (status == ESP_NOW_SEND_SUCCESS);
  dataSentFlag = true;
}

void setup() {
  Serial.begin(115200);
  delay(1000);

  Wire.begin(11, 12);

  if (!DHT.begin()) {
    Serial.println("Lỗi: Không tìm thấy cảm biến DHT20 ở cổng I2C1!");
    while (1) delay(1000);
  }
  Serial.println("Đã khởi tạo cảm biến DHT20 thành công!");

  pinMode(SOIL_PIN, INPUT);

  WiFi.mode(WIFI_STA);
  esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);

  if (esp_now_init() != ESP_OK) {
    Serial.println("Lỗi khởi tạo ESP-NOW!");
    return;
  }

  esp_now_register_send_cb(OnDataSent);
  
  memcpy(peerInfo.peer_addr, broadcastAddress, 6);
  peerInfo.channel = ESPNOW_CHANNEL;  
  peerInfo.encrypt = false;
  
  if (esp_now_add_peer(&peerInfo) != ESP_OK){
    Serial.println("Cảnh báo: Không thể thêm Peer ESP-NOW!");
    return;
  }
  Serial.println("Hệ thống Node 1 đã sẵn sàng!\n");
}

void loop() {
  // 1. Đọc dữ liệu DHT20
  int status = DHT.read();
  if (status == DHT20_OK) {
    sensorData.temp = DHT.getTemperature();
    sensorData.hum = DHT.getHumidity();
  }
  
  // 2. Đọc giá trị Analog cảm biến độ ẩm đất
  int rawSoil = analogRead(SOIL_PIN);
  
  // Quy đổi: Khi để ngoài không khí, rawSoil thường > 3000. 
  // (Nếu ADC thô của bạn đang bị kẹt ở mức nhỏ, hãy kiểm tra lại dây cắm GND/A1)
  sensorData.soil = map(rawSoil, 3500, 1500, 0, 100);
  sensorData.soil = constrain(sensorData.soil, 0, 100);

  // 3. Gửi qua ESP-NOW
  dataSentFlag = false;
  esp_now_send(broadcastAddress, (uint8_t *) &sensorData, sizeof(sensorData));
  
  // Đợi ngắn để callback cập nhật trạng thái gửi
  delay(50); 

  // 4. In log chuẩn xác, không bị lỗi chồng chữ
  Serial.println("----------------------------------------");
  Serial.printf(" - Nhiệt độ không khí (DHT20): %.1f °C\n", sensorData.temp);
  Serial.printf(" - Độ ẩm không khí (DHT20)  : %.1f %%\n", sensorData.hum);
  Serial.printf(" - Độ ẩm đất (Chân A1/GPIO2): %d %% (ADC Thô: %d)\n", sensorData.soil, rawSoil);
  
  if (dataSentFlag) {
    Serial.print(" - Trạng thái gửi ESP-NOW  : ");
    Serial.println(sendSuccess ? "Thành công" : "Thất bại (Chưa kết nối Node 2)");
  } else {
    Serial.println(" - Trạng thái gửi ESP-NOW  : Đang chờ phản hồi...");
  }

  delay(3000);
}