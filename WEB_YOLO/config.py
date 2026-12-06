"""
Cấu hình hệ thống phân loại sản phẩm theo màu sắc (YOLO11 + ESP32 + Web).
Chỉ cần sửa file này khi đổi MQTT broker, cổng COM, camera, model hoặc vùng ROI.
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ----------------------------- ESP32 (MQTT) -----------------------------
# ESP32 kết nối WiFi và trao đổi dữ liệu với máy tính qua MQTT broker (không cần cáp USB).
# Mặc định: broker Mosquitto chạy ngay trên laptop này (run.bat tự bật, xem
# mosquitto/mosquitto.conf), không cần Internet, có đăng nhập. ESP32 đặt ô MQTT broker
# là "auto" để tự tìm laptop trong mạng WiFi (DISCOVERY_PORT), đổi mạng không cần cài lại.
# Muốn dùng broker công cộng (cần Internet, ai biết topic cũng gửi lệnh được):
# MQTT_BROKER = "broker.emqx.io", để trống MQTT_USERNAME, và nhập broker.emqx.io trên ESP32.
MQTT_BROKER = "localhost"
MQTT_PORT = 1883
# ESP32 tìm broker: gửi gói UDP broadcast "CSORT?|<topic>" tới cổng này, máy tính trả lời.
# Chỉ trả lời khi MQTT_BROKER là broker trên chính máy này. Phải trùng DISCOVERY_PORT trong firmware.
DISCOVERY_PORT = 47474
# Tiền tố topic, PHẢI trùng với giá trị trên ESP32 (MQTT_TOPIC_MAC_DINH trong
# firmware hoặc ô "Tiền tố topic" trên trang cài đặt). Trên broker công cộng
# nên dùng chuỗi riêng, khó đoán để không trùng với hệ thống khác.
MQTT_TOPIC = "csort/7f3a91"
# Tài khoản broker (để trống với broker công cộng). ESP32 nhập cùng tài khoản trên trang
# cài đặt. Giá trị thật đặt trong config_rieng.py (không đưa lên GitHub).
MQTT_USERNAME = ""
MQTT_PASSWORD = ""

# ------------------------- ESP32 (UART dự phòng) -------------------------
# Cáp USB nối ESP32 với máy tính, chạy song song với MQTT và được dùng khi
# mất WiFi / Internet / broker. "COM8", "auto" (tự dò cổng USB-UART) hoặc
# "none" (tắt UART). Khi chương trình đang chạy, cổng COM bị chiếm: muốn nạp
# firmware hoặc mở Serial Monitor thì phải tắt chương trình trước.
SERIAL_PORT = "COM8"
SERIAL_BAUD = 115200      # phải trùng UART_BAUD trong firmware

# Kênh truyền lúc khởi động (đổi được trên web, mục "Kênh truyền"):
#   "auto" = dùng cả 2 kênh, MQTT ưu tiên, UART dự phòng
#   "mqtt" / "uart" = chỉ dùng 1 kênh. Nút STOP luôn gửi qua mọi kênh còn mở.
CHANNEL_MODE = "auto"

# ------------------------------- Camera --------------------------------
# Số thứ tự webcam (0, 1, ...) hoặc đường dẫn video / URL camera IP.
CAMERA_SOURCE = 0
CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480

# -------------------------------- YOLO ---------------------------------
MODEL_PATH = os.path.join(BASE_DIR, "model", "best.pt")   # YOLO11n đã huấn luyện (Blue/Green/Red)
IMG_SIZE = 640            # kích thước ảnh lúc train
CONF_THRESHOLD = 0.5      # ngưỡng độ tin cậy

# Tên lớp trong best.pt (không phân biệt hoa thường)  ->  mã "loai" gửi cho ESP32
# (trùng LOAI_* trong firmware): 1 = ĐỎ, 2 = LỤC, 0 = LAM.
# 3 = KHÔNG XÁC ĐỊNH: YOLO không thấy vật nào trong ROI, ESP32 không gạt, cho sản
# phẩm chạy tới cuối băng tải và đếm riêng.
CLASS_TO_LOAI = {"red": 1, "green": 2, "blue": 0}
UNKNOWN_LOAI = 3

LOAI_INFO = {
    1: {"key": "red",     "name": "ĐỎ",  "hex": "#e53935"},
    2: {"key": "green",   "name": "LỤC", "hex": "#2e9d48"},
    0: {"key": "blue",    "name": "LAM", "hex": "#1e7be0"},
    3: {"key": "unknown", "name": "KHÔNG XÁC ĐỊNH", "hex": "#7a8794"},
}

# Vùng quan tâm (ROI) theo tỉ lệ khung hình (x1, y1, x2, y2), khung vàng trên web.
# Chỉ những vật có tâm nằm trong ROI mới được dùng để phân loại.
USE_ROI = True
ROI = (160 / 600, 130 / 450, 515 / 600, 1.0)

# Khi ESP32 báo "chup = 1": gom kết quả YOLO trên N khung hình mới
# (tối đa T giây) rồi bỏ phiếu theo tổng độ tin cậy. Không khung nào thấy vật
# trong ROI thì trả KHÔNG XÁC ĐỊNH (UNKNOWN_LOAI).
# Lưu ý: ESP32 chờ kết quả tối đa 10 s (TG_CHO_KQ), CLASSIFY_TIMEOUT phải nhỏ hơn nhiều.
CLASSIFY_FRAMES = 3
CLASSIFY_TIMEOUT = 2.0

# --------------------------------- Web ---------------------------------
WEB_HOST = "0.0.0.0"      # 0.0.0.0 = cho phép máy khác trong mạng LAN truy cập
WEB_PORT = 5000
STREAM_FPS = 15
JPEG_QUALITY = 80
HISTORY_SIZE = 20         # số kết quả gần nhất hiện trong bảng lịch sử trên web

# Mã PIN cho các nút điều khiển trên web (START, STOP, chế độ, THOÁT...).
# Để trống = không cần PIN. Xem trạng thái và camera không cần PIN.
# Giá trị thật đặt trong config_rieng.py.
WEB_PIN = ""

# ------------------------------ Nhật ký --------------------------------
# Mỗi lần chạy app.py tạo một thư mục logs/<ngày_giờ>/ chứa:
#   ket_qua.csv  mỗi lần phân loại một dòng (màu, độ tin cậy, thời gian xử lý, độ trễ...)
#   su_kien.csv  chuyển kênh, ESP32 khởi động lại, lỗi...
#   anh/         ảnh chụp lúc phân loại (dùng để kiểm tra lại, bổ sung dataset)
# File CSV mở được bằng Excel; tools/phan_tich_log.py tạo bảng số liệu và biểu đồ.
# Không dùng cơ sở dữ liệu.
LOG_DIR = os.path.join(BASE_DIR, "logs")
SAVE_SNAPSHOTS = True

# ------------------------- Cấu hình riêng của máy ------------------------
# config_rieng.py (nếu có) ghi đè các giá trị trên: mật khẩu MQTT, mã PIN...
# File này không đưa lên GitHub.
try:
    from config_rieng import *  # noqa: F401,F403
except ImportError:
    pass
