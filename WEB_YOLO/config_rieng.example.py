"""
MẪU cấu hình riêng của máy chạy hệ thống.

Cách dùng: chép file này thành config_rieng.py (cùng thư mục WEB_YOLO) rồi điền giá trị thật.
config.py tự đọc config_rieng.py nếu có và ghi đè các giá trị cùng tên.
config_rieng.py đã nằm trong .gitignore: KHÔNG đưa file đó lên GitHub.
"""
# Tài khoản MQTT broker Mosquitto trên laptop. Mật khẩu phải trùng mật khẩu đã tạo bằng
# mosquitto_passwd (file WEB_YOLO/mosquitto/passwd) và mật khẩu nhập trên trang cài đặt ESP32.
MQTT_USERNAME = "csort"
MQTT_PASSWORD = "doi-mat-khau-nay"

# Mã PIN cho các nút điều khiển trên web (START, STOP, chế độ, THOÁT...). Để trống = không cần PIN.
WEB_PIN = "doi-ma-pin-nay"

# Có thể ghi đè thêm các giá trị khác của config.py cho riêng máy này, ví dụ:
# SERIAL_PORT = "COM5"      # cổng COM của ESP32 trên máy này ("auto" = tự dò, "none" = tắt UART)
# CAMERA_SOURCE = 1         # webcam thứ hai
