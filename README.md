# Đồ án tốt nghiệp 2026: Hệ thống phân loại sản phẩm theo màu sắc

Đề tài: *Thiết kế và chế tạo hệ thống phân loại sản phẩm theo màu sắc ứng dụng thị giác máy tính và IoT*

| | |
|---|---|
| Sinh viên thực hiện | **Lê Anh Quốc**, **Hoàng Ngọc Sơn** |
| Giảng viên hướng dẫn | TS. Vũ Anh Đào |
| Đơn vị | Khoa Kỹ thuật điện tử 1, Học viện Công nghệ Bưu chính Viễn thông |

Hệ thống dùng **thị giác máy tính (YOLO11)** nhận diện màu sản phẩm (ĐỎ, LỤC, LAM) trên băng tải. **ESP32** điều khiển băng tải và 2 servo gạt sản phẩm vào đúng ngăn. ESP32 và máy tính trao đổi dữ liệu qua **WiFi + MQTT** (kênh chính) và **UART qua cáp USB** (kênh dự phòng). Người vận hành giám sát và điều khiển qua một **trang web** trên máy tính hoặc điện thoại trong cùng mạng.

## Tính năng chính

- Nhận diện màu bằng YOLO11n, bỏ phiếu trên 3 khung hình, chỉ xét vật nằm trong vùng ROI.
- Sản phẩm không đủ độ tin cậy được xếp vào **KHÔNG XÁC ĐỊNH**, không gạt bừa.
- ESP32 điều khiển không chặn, theo dõi nhiều sản phẩm cùng lúc trên băng tải bằng **hàng đợi FIFO**.
- Hai kênh truyền song song **MQTT + UART**, tự chuyển kênh khi một kênh mất kết nối.
- Broker **Mosquitto** chạy ngay trên laptop, có đăng nhập. ESP32 **tự tìm laptop** trong mạng WiFi, đổi mạng không cần cài lại.
- An toàn:
  - quá 10 s không có kết quả phân loại thì ESP32 dừng băng tải và báo lỗi;
  - watchdog tự khởi động lại ESP32 nếu chương trình treo;
  - các nút điều khiển trên web cần **mã PIN**.
- Web hiển thị:
  - camera trực tiếp kèm khung nhận diện, kết quả và lịch sử phân loại;
  - bộ đếm theo màu, số sản phẩm đang trên băng tải;
  - kênh truyền đang dùng, độ mạnh sóng WiFi của ESP32;
  - thống kê và biểu đồ năng suất.
- Mỗi lần chạy ghi **nhật ký CSV + ảnh**. Có công cụ tạo bảng số liệu và biểu đồ cho báo cáo.
- Có **mô phỏng ESP32 + băng tải** để kiểm chứng thuật toán khi không có phần cứng.

## Kiến trúc

```
                         ┌──────────────────── Laptop (WEB_YOLO) ────────────────────┐
 Webcam ───────────────► │ vision.py   camera + YOLO11n, bỏ phiếu 3 khung hình       │
                         │ app.py      web Flask :5000, nhật ký (nhat_ky.py)         │ ◄──► Trình duyệt
                         │ esp32_link  ghép 2 kênh, chọn kênh, chống trùng lệnh      │      (máy tính / điện thoại)
                         │ Mosquitto   MQTT broker :1883 + tìm broker UDP 47474      │
                         └──────────────┬──────────────────────────────┬─────────────┘
                                 WiFi + MQTT (chính)            UART USB 115200 (dự phòng)
                                        └──────────────┬───────────────┘
                                                     ESP32
                          cảm biến CB1, CB2, CB3 ─► điều khiển ─► băng tải, servo gạt 1, servo gạt 2
                          nút GPIO18, đèn GPIO33
```

Quy trình một sản phẩm (chế độ AUTO):

1. Sản phẩm tới **CB1**. Băng tải chạy thêm 100 ms cho vật vào giữa khung hình rồi dừng 500 ms cho vật đứng yên.
2. ESP32 gửi yêu cầu chụp. Máy tính chạy YOLO trên 3 khung hình mới và trả mã màu về.
3. ESP32 đưa mã màu vào cuối hàng đợi rồi cho băng tải chạy tiếp.
4. Tới **CB2**: sản phẩm ĐỎ bị gạt 1 gạt vào ngăn ĐỎ.
5. Tới **CB3**: sản phẩm LỤC bị gạt 2 gạt vào ngăn LỤC. LAM và KHÔNG XÁC ĐỊNH chạy tới cuối băng tải.

## Cấu trúc thư mục

```
├── ESP32_FIRMWARE/
│   └── ESP32_FIRMWARE.ino     Firmware ESP32 (Arduino): AUTO/MANUAL, cảm biến, servo, WiFi, MQTT, UART
├── WEB_YOLO/                  Phần mềm trên laptop
│   ├── run.bat                Nhấp đúp để chạy (tự bật Mosquitto, mở trình duyệt)
│   ├── app.py                 Chương trình chính: web Flask, ghép camera, YOLO và ESP32
│   ├── config.py              Cấu hình: broker, topic, cổng COM, camera, ngưỡng tin cậy, ROI...
│   ├── config_rieng.example.py  Mẫu cấu hình riêng (mật khẩu MQTT, mã PIN), chép thành config_rieng.py
│   ├── vision.py              Camera, YOLO, vẽ khung, phân loại
│   ├── esp32_link.py          Ghép 2 kênh MQTT + UART, giao thức với ESP32
│   ├── mqtt_link.py           Kênh MQTT
│   ├── uart_link.py           Kênh UART
│   ├── tim_broker.py          Trả lời ESP32 tìm broker trong mạng LAN
│   ├── nhat_ky.py             Ghi nhật ký CSV, ảnh, thống kê
│   ├── esp32_sim.py           Mô phỏng ESP32 + băng tải, tự kiểm tra thuật toán
│   ├── tools/phan_tich_log.py Tạo bảng số liệu và biểu đồ từ nhật ký
│   ├── model/best.pt          Model YOLO11n đã huấn luyện (Blue, Green, Red)
│   ├── mosquitto/             Cấu hình Mosquitto (mosquitto.conf, hướng dẫn cài)
│   ├── static/                Giao diện web (HTML, CSS, JS, không cần Internet)
│   └── requirements.txt       Thư viện Python
└── TRAIN_YOLO/
    ├── train.py               Huấn luyện YOLO11
    ├── danh_gia.py            Đánh giá model: mAP, ma trận nhầm lẫn, tốc độ
    ├── data.yaml              Mẫu data.yaml
    ├── dataset/               Dataset tải từ Roboflow (không có trong repo)
    └── runs/danh_gia/         Kết quả đánh giá model hiện tại
```

Các file sau chỉ có trên máy chạy hệ thống, không có trong repo: `WEB_YOLO/config_rieng.py` (mật khẩu MQTT, mã PIN), `WEB_YOLO/mosquitto/passwd` (tài khoản broker), `WEB_YOLO/logs/` (nhật ký), `TRAIN_YOLO/dataset/` (dataset). Máy mới tự tạo hai file đầu theo mục *Cài đặt*, mỗi máy dùng mật khẩu và mã PIN riêng.

## Phần cứng

| Thành phần | Chân ESP32 | Ghi chú |
|---|---|---|
| Cảm biến CB1 | GPIO26 | Vị trí chụp ảnh. Mức 0 = có vật |
| Cảm biến CB2 | GPIO27 | Trước gạt 1 (ngăn ĐỎ) |
| Cảm biến CB3 | GPIO14 | Trước gạt 2 (ngăn LỤC) |
| Băng tải | GPIO19 | Mức 1 = chạy |
| Servo gạt 1 | GPIO25 | Thu 175°, gạt 130° |
| Servo gạt 2 | GPIO13 | Thu 180°, gạt 130° |
| Nút bấm | GPIO18 | Nối GND, dùng điện trở kéo lên bên trong |
| Đèn báo | GPIO33 | GPIO33 → điện trở → LED → GND |

Board: **DOIT ESP32 DevKit V1**. Camera: webcam USB đặt nhìn xuống vị trí CB1.

## Cài đặt (làm một lần)

### 0. Tải mã nguồn

```bat
git clone https://github.com/LeAnhQuoc251/DoAnTotNghiep2026_Color_Sorting_System.IOT.git
```

Hoặc trên GitHub bấm **Code → Download ZIP** rồi giải nén. Model đã huấn luyện (`WEB_YOLO/model/best.pt`) có sẵn trong repo, chạy hệ thống không cần dataset.

### 1. Phần mềm trên laptop

Cần **Windows** và **Python 3.12** (tải ở python.org, khi cài giữ tuỳ chọn *py launcher*). Cài thư viện (cần Internet, lần đầu tải khoảng 1 GB vì có PyTorch):

```bat
cd WEB_YOLO
py -3.12 -m pip install -r requirements.txt
```

### 2. MQTT broker Mosquitto

Các bước này cũng được ghi ở đầu file [WEB_YOLO/mosquitto/mosquitto.conf](WEB_YOLO/mosquitto/mosquitto.conf).

1. Cài Mosquitto (cài vào `C:\Program Files\mosquitto`; chương trình chạy nền, không có biểu tượng trong menu Start):
   ```bat
   winget install EclipseFoundation.Mosquitto
   ```
2. Bộ cài tạo dịch vụ Windows `mosquitto` chiếm cổng 1883. Chuyển dịch vụ này sang chạy tay để `run.bat` bật broker với cấu hình của dự án (PowerShell **quyền Admin**):
   ```powershell
   Stop-Service mosquitto; Set-Service mosquitto -StartupType Manual
   ```
3. Mở tường lửa cho 3 cổng: TCP 1883 (MQTT), UDP 47474 (ESP32 tìm broker), TCP 5000 (web) (PowerShell **quyền Admin**):
   ```powershell
   New-NetFirewallRule -DisplayName "DATN MQTT 1883" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 1883 -Profile Any
   New-NetFirewallRule -DisplayName "DATN tu tim broker 47474" -Direction Inbound -Action Allow -Protocol UDP -LocalPort 47474 -Profile Any
   New-NetFirewallRule -DisplayName "DATN Web 5000" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 5000 -Profile Any
   ```
4. Tạo tài khoản broker `csort` với mật khẩu tự chọn (CMD):
   ```bat
   cd WEB_YOLO\mosquitto
   "C:\Program Files\mosquitto\mosquitto_passwd.exe" -c -b passwd csort <mật khẩu>
   ```
   Lệnh tạo file `WEB_YOLO\mosquitto\passwd`. `run.bat` chỉ bật Mosquitto khi có file này.
5. Tạo file cấu hình riêng từ file mẫu (CMD, trong thư mục `WEB_YOLO`):
   ```bat
   copy config_rieng.example.py config_rieng.py
   ```
   Mở `config_rieng.py`, điền `MQTT_PASSWORD` trùng mật khẩu ở bước 4 và đặt `WEB_PIN`. File này ghi đè giá trị trong `config.py` và không được đưa lên repo.

### 3. Nạp firmware ESP32

- **Arduino IDE 2**, lõi **esp32 by Espressif 3.3.8** (Boards Manager), board **DOIT ESP32 DEVKIT V1**.
- Thư viện (Library Manager): **ESP32Servo** 3.2.0 (Kevin Harrington, John K. Bennett) và **PubSubClient** 2.8 (Nick O'Leary).
- Mở `ESP32_FIRMWARE/ESP32_FIRMWARE.ino`, chọn cổng COM của ESP32 rồi bấm Upload. Trước khi nạp phải tắt `run.bat`, vì chương trình đang chiếm cổng COM.

Nạp bằng dòng lệnh (thay `COM8` bằng cổng của ESP32 trên máy, xem trong Device Manager):

```bat
arduino-cli compile --fqbn esp32:esp32:esp32doit-devkit-v1 ESP32_FIRMWARE
arduino-cli upload  --fqbn esp32:esp32:esp32doit-devkit-v1 -p COM8 ESP32_FIRMWARE
```

Firmware không chứa mật khẩu nào. Tên WiFi, mật khẩu WiFi và mật khẩu MQTT được nhập trên trang cài đặt của ESP32 (bước 4) và lưu trong bộ nhớ flash của ESP32.

### 4. Kết nối ESP32 với WiFi

1. Lần đầu (chưa lưu WiFi), ESP32 tự vào **chế độ cài đặt**: đèn **nháy đôi**, ESP32 phát WiFi **`ColorSort-Setup`** (mật khẩu `12345678`).
2. Dùng điện thoại hoặc laptop vào WiFi đó. Trang cài đặt tự mở; nếu không, mở `http://192.168.4.1`.
3. Điền các ô:

   | Ô | Giá trị |
   |---|---|
   | Tên WiFi, mật khẩu WiFi | Mạng **2.4 GHz**. ESP32 không dùng được WiFi 5 GHz, thường là mạng có đuôi `5G` |
   | MQTT broker | `auto` |
   | Cổng MQTT | `1883` |
   | Tiền tố topic | `csort/7f3a91` (trùng `MQTT_TOPIC` trong `config.py`) |
   | Tên đăng nhập, mật khẩu MQTT | `csort` và mật khẩu đã tạo ở mục 2, bước 4 |

4. Bấm **Lưu và khởi động lại**. Đèn **sáng liên tục** là ESP32 đã vào broker.

Laptop và ESP32 phải vào **cùng một mạng WiFi**. Khi demo nên dùng điểm phát WiFi của điện thoại (băng tần 2.4 GHz). Muốn đổi WiFi sau này: giữ nút GPIO18 khoảng 8 giây (xem phần *Nút bấm và đèn báo*).

**Dùng ESP32 với một laptop khác:** ESP32 vẫn giữ mật khẩu MQTT của laptop cũ. Giữ nút GPIO18 khoảng 8 giây để vào trang cài đặt, nhập mật khẩu MQTT của laptop mới rồi lưu. Ô broker để `auto`, nên nếu cả hai laptop cùng chạy `run.bat` trong một mạng, ESP32 có thể vào nhầm laptop kia; khi đó tắt `run.bat` trên laptop không dùng.

## Chạy hệ thống

1. Cấp nguồn cho ESP32 và cắm webcam vào laptop. Có thể cắm thêm cáp USB của ESP32 để có kênh UART dự phòng. Cổng COM mặc định là `COM8` (`SERIAL_PORT` trong `config.py`); máy khác thì đặt `SERIAL_PORT` trong `config_rieng.py`, hoặc chạy `run.bat --serial-port auto` để tự dò.
2. Nhấp đúp **`WEB_YOLO\run.bat`** trong File Explorer. Script tự bật Mosquitto (cửa sổ thu nhỏ "MQTT broker Mosquitto - DATN", không đóng trong lúc chạy), tải model, mở camera, kết nối ESP32 rồi mở trình duyệt tại `http://localhost:5000`.
3. Mở web trên điện thoại cùng mạng bằng địa chỉ in trên cửa sổ `run.bat`, ví dụ `http://192.168.0.101:5000`.
4. Tắt hệ thống: bấm **THOÁT** trên web (băng tải dừng trước) hoặc đóng cửa sổ `run.bat`.

Tham số dòng lệnh (dùng thay cho việc sửa `config.py`):

```bat
run.bat --camera 1                 :: dùng webcam thứ 2
run.bat --serial-port COM5         :: cổng COM khác (auto = tự dò cổng USB-UART)
run.bat --serial-port none         :: tắt kênh UART
run.bat --channel uart             :: chỉ dùng UART (đổi được trên web)
run.bat --broker 192.168.1.10      :: dùng broker khác
run.bat --web-port 8080
```

### Sử dụng trên web

| Khu vực | Chức năng |
|---|---|
| Thanh tiêu đề | Trạng thái kết nối ESP32 (kênh đang dùng), sóng WiFi của ESP32, camera, đồng hồ |
| Camera trực tiếp | Hình camera, khung nhận diện YOLO và vùng ROI (khung vàng) |
| Kết quả phân loại | Màu, độ tin cậy, ảnh lúc chụp. Nút **Nhận diện thử** chạy YOLO mà không gửi kết quả cho ESP32 |
| Kênh truyền | **Tự động** (MQTT ưu tiên, UART dự phòng), chỉ **MQTT**, hoặc chỉ **UART** |
| Điều khiển | **CHẾ ĐỘ** AUTO/MANUAL, **START**, **STOP**; đèn trạng thái CHỜ / ĐANG CHẠY / ĐÃ DỪNG |
| Số lượng sản phẩm | Bộ đếm ĐỎ / LỤC / LAM / KHÔNG XÁC ĐỊNH, số sản phẩm đang trên băng tải, nút **Xoá bộ đếm** |
| MANUAL | Bật/tắt từng thanh gạt và băng tải (chỉ dùng được ở chế độ MANUAL, sau khi START) |
| Lịch sử nhận diện | 20 kết quả gần nhất. Nút **✗** đánh dấu kết quả sai để tính độ chính xác thực tế |
| Thống kê phiên chạy | Số sản phẩm, năng suất, độ chính xác, độ tin cậy, thời gian xử lý và phản hồi, biểu đồ năng suất, tải file CSV |

Khi ESP32 dừng băng tải vì lỗi, web hiện thanh cảnh báo màu đỏ. Người vận hành kiểm tra rồi nhấn **START** để chạy tiếp.

## Nút bấm và đèn báo

| Thao tác / đèn GPIO33 | Ý nghĩa |
|---|---|
| Giữ nút **5 s** | Reset hệ thống: dừng băng tải, thu 2 servo, xoá bộ đếm, khởi động lại ESP32 |
| Giữ tiếp **3 s** sau khi reset | Vào chế độ cài đặt WiFi. Sau 5 phút không ai cài thì ESP32 tự dùng lại WiFi đã lưu |
| Sáng liên tục | Đã vào MQTT broker, sẵn sàng |
| Nháy chậm (1 Hz) | Có WiFi, chưa vào được broker |
| Nháy nhanh | Chưa có WiFi |
| Nháy đôi | Chế độ cài đặt WiFi |
| Nháy ba | Lỗi, băng tải đã dừng (máy tính không trả kết quả, hoặc hàng đợi đầy) |
| Nháy rất nhanh | Đang giữ nút, sắp reset |

Dù đèn báo thế nào, hệ thống vẫn điều khiển được qua UART nếu có cắm cáp USB.

## Thuật toán phân loại

1. Luồng YOLO chạy liên tục trên khung hình mới nhất của camera.
2. Khi ESP32 yêu cầu chụp, máy tính lấy kết quả của **3 khung hình mới** (tối đa 2 s).
3. Ở mỗi khung chỉ xét vật có **tâm nằm trong ROI** và độ tin cậy **≥ 0.5**, chọn vật có độ tin cậy cao nhất.
4. **Bỏ phiếu** theo tổng độ tin cậy của từng màu, rồi gửi mã về ESP32: ĐỎ = 1, LỤC = 2, LAM = 0.
5. Không khung nào có vật hợp lệ thì trả **KHÔNG XÁC ĐỊNH** (mã 3). Sản phẩm không bị gạt, chạy tới cuối băng tải và được đếm riêng.

Các thông số nằm trong `WEB_YOLO/config.py`: `CONF_THRESHOLD`, `ROI`, `CLASSIFY_FRAMES`, `CLASSIFY_TIMEOUT`. Nếu dời camera, xem khung vàng trên web và chỉnh lại `ROI`.

Trên ESP32, sản phẩm không thể vượt nhau trên băng tải, nên thứ tự tới CB2, CB3 trùng thứ tự chụp ảnh. Hai hàng đợi FIFO lưu mã màu: `hd12` cho sản phẩm từ CB1 tới CB2, `hd23` cho sản phẩm từ CB2 tới CB3. Nhờ vậy trên băng tải có thể có nhiều sản phẩm cùng lúc.

## Giao thức truyền thông

Tiền tố topic `<p>` mặc định là `csort/7f3a91`. Kênh UART dùng cùng nội dung, mỗi dòng có dạng `<tên>|<nội dung>`.

| Topic MQTT / tên UART | Chiều | Nội dung |
|---|---|---|
| `<p>/state` / `state` | ESP32 → PC | `mode\|st\|chup\|sl_do\|sl_luc\|sl_lam\|g1\|g2\|bt\|rssi\|mat_wifi\|sl_kxd\|loi\|tren_bt`, mỗi 500 ms và khi có thay đổi |
| `<p>/capture` / `capture` | ESP32 → PC | Mã yêu cầu chụp; gửi lại mỗi 2 s tới khi có kết quả |
| `<p>/status` / `status` | ESP32 → PC | `online` / `offline` (MQTT: retained + LWT) |
| `<p>/event` / `event` | ESP32 → PC | `reset`, `boot\|<lý do>`, `kq\|<mã>\|<loại>\|<ms>\|<kênh>`, `loi\|<mã lỗi>\|<mã yêu cầu>` |
| `<p>/cmd` / dòng gửi xuống | PC → ESP32 | `<lệnh>\|<giá trị>[\|<mã yêu cầu>]` |

Lệnh:
- `a` chế độ (0 AUTO, 1 MANUAL);
- `b` 1 START, 2 STOP;
- `c` gạt 1, `d` gạt 2, `e` băng tải;
- `f` kết quả phân loại (1 ĐỎ, 2 LỤC, 0 LAM, 3 KHÔNG XÁC ĐỊNH) kèm mã yêu cầu;
- `g|1` xoá bộ đếm.

Mã lỗi: 1 = hết 10 s chờ kết quả, 2 = hàng đợi đầy. Dòng UART bắt đầu bằng `#` là log gỡ lỗi của ESP32; máy tính ghi các dòng này vào nhật ký.

**Tự tìm broker:** khi ô broker là `auto`, ESP32 gửi gói UDP broadcast `CSORT?|<p>` tới cổng 47474. Laptop trả lời `CSORT!|1883`, và ESP32 kết nối tới IP của laptop.

## Huấn luyện và đánh giá model

**Dataset:** ảnh tự chụp, gán nhãn trên Roboflow (phiên bản `PLMS.03 v3`). Dataset không có trong repo vì dung lượng lớn (khoảng 55 MB). Gồm 3 lớp Blue / Green / Red, khoảng 1000 ảnh gốc.
- Roboflow đưa ảnh về 640×640, rồi tăng cường tập train lên gấp đôi (thay đổi độ sáng ±15%, phơi sáng ±10%, làm mờ tối đa 2.5 px).
- Sau tăng cường: train 1450 ảnh (1476 vật), valid 184 ảnh (185 vật), test 93 ảnh (94 vật).

**Huấn luyện trên Google Colab** (GPU), thông số đọc từ `WEB_YOLO/model/best.pt`:

| Thông số | Giá trị |
|---|---|
| Model gốc | `yolo11n.pt` (pretrained) |
| Epochs, patience | 100, 20 |
| imgsz, batch | 640, 16 |
| Optimizer, lr0 | AdamW, 0.001429 |
| Tăng cường của YOLO | mặc định (hsv_h 0.015, hsv_s 0.7, hsv_v 0.4, fliplr 0.5, mosaic 1.0) |
| seed | 42 |
| Ultralytics | 8.4.216 |

Kết quả trên tập **valid** lúc kết thúc huấn luyện: Precision 0.9985, Recall 1.000, mAP@0.5 0.995, mAP@0.5:0.95 0.9945.

Huấn luyện lại hoặc đánh giá trên máy tính bằng các script trong `TRAIN_YOLO/`:

```bat
cd TRAIN_YOLO
:: tải dataset PLMS.03 v3 từ Roboflow (định dạng YOLOv11), giải nén vào dataset\PLMS.03\
py -3.12 train.py    --data dataset/PLMS.03/data.yaml --copy   :: --copy: chép best.pt sang WEB_YOLO/model
py -3.12 danh_gia.py --data dataset/PLMS.03/data.yaml           :: đánh giá WEB_YOLO/model/best.pt trên tập test
```

Khi train lại phải giữ tên lớp **Blue / Green / Red**: web ánh xạ sang ĐỎ/LỤC/LAM theo tên lớp, không theo thứ tự.

`train.py` mặc định dùng tăng cường màu nhẹ hơn bản Colab (`hsv_h=0`, `hsv_s=0.3`, `hsv_v=0.3`), nên model train lại bằng script này sẽ khác model hiện tại.

Đánh giá độc lập model hiện tại trên tập **test** (ảnh không dùng khi huấn luyện), chạy `danh_gia.py` trên laptop (chi tiết trong [TRAIN_YOLO/runs/danh_gia/best_hien_tai_test/danh_gia.md](TRAIN_YOLO/runs/danh_gia/best_hien_tai_test/danh_gia.md)):

| Lớp | Precision | Recall | mAP@0.5 | mAP@0.5:0.95 |
|---|---|---|---|---|
| Blue | 0.999 | 1.000 | 0.995 | 0.988 |
| Green | 0.996 | 1.000 | 0.995 | 0.995 |
| Red | 0.996 | 1.000 | 0.995 | 0.991 |
| **Tất cả** | 0.997 | 1.000 | 0.995 | 0.991 |

Ở ngưỡng vận hành 0.5: nhận đúng 94/94 vật, có 3 lần nhận nhầm nền thành vật. Thời gian xử lý mỗi ảnh test 640×640 trên CPU (Ryzen 5 5500U) khi chạy `danh_gia.py`: 60.5 ms (tiền xử lý 1.8, suy luận 58.3, hậu xử lý 0.4). Khi đưa 93 ảnh test về 640×480 như khung webcam và đo lại trong chương trình riêng (3 vòng, 279 lần đo), thời gian trung bình một khung là 44.88 ms (số liệu trong quyển đồ án, mục 4.2.2).

## Nhật ký và số liệu

Mỗi lần chạy, chương trình tạo thư mục `WEB_YOLO/logs/<ngày_giờ>/` gồm:
- `ket_qua.csv`: mỗi lần phân loại một dòng (màu, độ tin cậy, thời gian xử lý, thời gian phản hồi, kênh, đánh dấu sai);
- `su_kien.csv`: chuyển kênh, ESP32 khởi động lại, lỗi;
- `app.log`, và thư mục `anh/` chứa ảnh lúc phân loại.

Tạo bảng số liệu và biểu đồ:

```bat
cd WEB_YOLO
py -3.12 tools\phan_tich_log.py          :: phiên mới nhất
py -3.12 tools\phan_tich_log.py --all    :: gộp mọi phiên
```

## Mô phỏng và kiểm thử

`esp32_sim.py` mô phỏng băng tải và logic điều khiển giống firmware, dùng khi không có phần cứng.

Tự kiểm tra thuật toán (không cần Mosquitto, camera hay ESP32):

```bat
cd WEB_YOLO
py -3.12 esp32_sim.py --self-test 500      :: hàng đợi FIFO, hết giờ chờ, bộ đếm; cuối cùng in KẾT QUẢ: ĐẠT
```

Chạy web với ESP32 ảo (cần đã làm mục *Cài đặt* 1 và 2, có webcam). Mở 2 cửa sổ CMD trong thư mục `WEB_YOLO`:

```bat
run.bat --topic csort/sim --serial-port none      :: cửa sổ 1: bật Mosquitto và web
py -3.12 esp32_sim.py --topic csort/sim           :: cửa sổ 2: ESP32 + băng tải ảo
```

Trên web chọn AUTO rồi nhấn START. Sản phẩm ảo chạy trên băng tải ảo; tới CB1, web phân loại bằng camera thật. Camera không thấy sản phẩm ảo nên thường ra KHÔNG XÁC ĐỊNH; muốn thấy màu, đặt vật thật trước camera. Topic `csort/sim` tách riêng để không lẫn với ESP32 thật.

## Bảo mật

- Mật khẩu MQTT và mã PIN web chỉ nằm trong `config_rieng.py` và `mosquitto/passwd` trên máy chạy hệ thống. Hai file này nằm trong `.gitignore`. Không ghi mật khẩu thật vào `config.py`, `config_rieng.example.py` hay README.
- Mosquitto bắt buộc đăng nhập (`allow_anonymous false`), nên người ngoài trong cùng mạng không gửi được lệnh cho băng tải.
- Các nút điều khiển trên web cần mã PIN. Xem camera và trạng thái không cần PIN.
- WiFi cài đặt `ColorSort-Setup` dùng mật khẩu mặc định `12345678` (công khai trong firmware). ESP32 chỉ phát WiFi này khi chưa lưu WiFi hoặc khi giữ nút để vào cài đặt, và tự thoát sau 5 phút nếu đã có WiFi. Muốn đổi, sửa `AP_MAT_KHAU` trong firmware rồi nạp lại.
- MQTT và web chưa mã hoá (không có TLS/HTTPS), chỉ nên dùng trong mạng LAN tin cậy.

## Giới hạn

- Chỉ phân loại 3 màu đã huấn luyện. Vật màu khác có thể ra KHÔNG XÁC ĐỊNH, nhưng cũng có thể bị nhận nhầm sang màu gần nhất.
- Sản phẩm KHÔNG XÁC ĐỊNH rơi chung ngăn cuối với sản phẩm LAM (được đếm riêng trên web).
- Các sản phẩm phải đặt cách nhau đủ xa để thanh gạt (giữ 2 s) kịp thu về. Đặt quá sát có thể làm sản phẩm bị gạt nhầm và hàng đợi bị lệch. Khi băng tải trống mà web vẫn báo còn sản phẩm trên băng tải, chuyển MANUAL rồi về AUTO để xoá hàng đợi.
- ESP32 chỉ dùng WiFi 2.4 GHz. Laptop và ESP32 phải cùng mạng, và mạng không được chặn các thiết bị liên lạc với nhau.

## Xử lý sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| Đèn ESP32 nháy nhanh mãi | Sai tên/mật khẩu WiFi hoặc chọn mạng 5 GHz. Giữ nút ~8 s để vào trang cài đặt |
| Đèn nháy chậm, web: MQTT màu cam | Laptop và ESP32 khác mạng, `run.bat` chưa chạy, hoặc sai tài khoản MQTT. Xem log trong cửa sổ `run.bat` |
| `run.bat` không mở cửa sổ Mosquitto | Chưa cài Mosquitto vào `C:\Program Files\mosquitto`, chưa có file `WEB_YOLO\mosquitto\passwd`, hoặc dịch vụ `mosquitto` của Windows vẫn đang chạy và chiếm cổng 1883 (xem mục 2) |
| Web báo kênh MQTT "sai tài khoản MQTT" | `MQTT_PASSWORD` trong `config_rieng.py` không trùng mật khẩu đã tạo bằng `mosquitto_passwd` |
| Web báo "ESP32 đã có WiFi nhưng chưa vào broker của máy này" | Ô MQTT broker trên trang cài đặt ESP32 phải là `auto` |
| Không nạp được firmware | Tắt `run.bat` (đang chiếm cổng COM) và Serial Monitor rồi nạp lại |
| "Camera · không có tín hiệu" | Đóng ứng dụng khác đang dùng webcam, hoặc thử `run.bat --camera 1` |
| Hay ra KHÔNG XÁC ĐỊNH | Kiểm tra ánh sáng, vị trí vật trong khung vàng (ROI), chỉnh `ROI` hoặc `CONF_THRESHOLD` |
| Điện thoại không mở được web | Điện thoại phải cùng mạng với laptop. Kiểm tra tường lửa cổng 5000 |
| Lỗi "No module named ..." | Chạy bằng `py -3.12` hoặc `run.bat`, cài lại `requirements.txt` |
