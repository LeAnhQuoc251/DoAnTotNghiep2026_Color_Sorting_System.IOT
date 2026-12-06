#include <WiFi.h>
#include <WiFiUdp.h>
#include <WebServer.h>
#include <DNSServer.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <ESP32Servo.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <lwip/sockets.h>

// ----------------------- cấu hình mặc định (đổi được trên trang cài đặt WiFi) -----------------------
#define MQTT_BROKER_MAC_DINH  "auto"              // "auto" = tự tìm laptop trong mạng WiFi
#define MQTT_PORT_MAC_DINH    1883
#define MQTT_TOPIC_MAC_DINH   "csort/7f3a91"
#define MQTT_USER_MAC_DINH    "csort"             // mật khẩu nhập trên trang cài đặt
#define CONG_TIM_BROKER       47474               // phải trùng DISCOVERY_PORT trong WEB_YOLO/config.py
#define TG_CHO_TIM            400                 // ms chờ laptop trả lời mỗi lần hỏi
#define AP_TEN                "ColorSort-Setup"   // WiFi do ESP32 phát ở chế độ cài đặt
#define AP_MAT_KHAU           "12345678"
#define UART_BAUD             115200              // phải trùng SERIAL_BAUD trong WEB_YOLO/config.py
// Công suất phát WiFi. Nếu log báo khởi động lại do BROWNOUT (sụt áp) hoặc hay mất WiFi
// khi servo/băng tải chạy, có thể giảm xuống WIFI_POWER_15dBm để giảm dòng đỉnh khi phát.
#define WIFI_TX_POWER         WIFI_POWER_19_5dBm

// ---------------------------------------------- chân -----------------------------------------------
#define CB1 26
#define CB2 27
#define CB3 14

#define BT        19
#define NUT_RESET 18
#define NUT_NHAN  LOW     // nút nối GPIO18 với GND, dùng điện trở kéo lên bên trong
#define LED_TT    33
#define LED_SANG  HIGH    // LED nối GPIO33 -> điện trở -> GND

// -------------------------------------------- thời gian --------------------------------------------
#define TG_GIU_RESET    5000   // giữ nút 5 s để reset
#define TG_GIU_CAI_DAT  3000   // giữ nút khi khởi động 3 s để vào cài đặt WiFi
#define TG_CAI_DAT      300000UL  // vào cài đặt bằng nút mà 5 phút không ai cài: dùng lại WiFi đã lưu
#define TG_THU_MQTT_MIN 3000UL    // thời gian chờ giữa 2 lần thử kết nối broker, tăng dần
#define TG_THU_MQTT_MAX 30000UL   // khi lỗi liên tiếp, tối đa 30 s
#define TG_THU_WIFI     15000UL   // mất WiFi quá lâu mà lõi ESP32 không tự kết nối lại: tự gọi lại
#define CHU_KY_MQTT     10        // ms giữa 2 lần gọi mqtt.loop()
#define CHU_KY_DEN      20        // ms giữa 2 lần cập nhật đèn báo
#define TG_LOC_NHIEU    20        // ms: cảm biến phải giữ nguyên mức chừng này mới được tính (lọc nhiễu)
#define TG_DI_THEM      100       // ms: CB1 thấy vật thì chạy thêm để vật vào giữa khung hình
#define TG_ON_DINH      500       // ms: dừng băng tải chờ vật đứng yên rồi mới chụp
#define TG_GUI_LAI_YC   2000      // ms: chưa có kết quả thì gửi lại yêu cầu chụp (phòng mất gói)
#define TG_CHO_KQ       10000UL   // ms: quá thời gian này máy tính chưa trả kết quả thì dừng, báo lỗi
#define TG_TRE_DUNG     300       // ms: sau khi băng tải dừng vẫn tính sản phẩm tới CB2/CB3
#define TG_WDT_MS       30000     // watchdog: loop() bị treo quá 30 s thì ESP32 tự khởi động lại

#define thu   175   // góc servo 1 ở vị trí thu về
#define gat   130   // góc servo 1 khi gạt sản phẩm
#define thu2  180   // góc servo 2 ở vị trí thu về
#define gat2  130   // góc servo 2 khi gạt sản phẩm
#define BAT   1
#define TAT   0

// Mã loại sản phẩm (kết quả phân loại máy tính gửi về)
#define LOAI_LAM 0
#define LOAI_DO  1
#define LOAI_LUC 2
#define LOAI_KXD 3      // không xác định: không gạt, cho chạy tới cuối băng tải

// Mã lỗi
#define LOI_KHONG     0
#define LOI_HET_GIO   1   // máy tính không trả kết quả phân loại sau TG_CHO_KQ
#define LOI_HANG_DOI  2   // quá nhiều sản phẩm trên băng tải (hàng đợi đầy)

Servo servo1;
Servo servo2;

bool mqtt_treo = false;           // vừa bỏ kết nối broker vì không gửi được (mạng treo)

// Kết nối TCP cho MQTT, gửi không bao giờ chặn chương trình.
// WiFiClient gốc khi bộ đệm gửi đầy (mạng treo, sóng yếu) sẽ thử lại tới 10 lần x 1 s,
// làm đứng cả vòng điều khiển: không đọc cảm biến, không nhận STOP qua UART.
// Ở đây không gửi được ngay thì bỏ kết nối broker; hệ thống vẫn chạy qua UART và
// ESP32 kết nối lại broker khi băng tải dừng.
class ClientKhongChan : public WiFiClient {
public:
  size_t write(const uint8_t *buf, size_t size) override {
    int s = fd();
    if (s < 0 || size == 0) return 0;
    fd_set ghi;
    FD_ZERO(&ghi);
    FD_SET(s, &ghi);
    struct timeval tv = {0, 0};
    int res = -1;
    if (lwip_select(s + 1, NULL, &ghi, NULL, &tv) > 0) {
      res = lwip_send(s, buf, size, MSG_DONTWAIT);
    }
    if (res != (int)size) {       // bộ đệm gửi đầy hoặc lỗi: bỏ kết nối thay vì chờ
      mqtt_treo = true;
      stop();
      return res > 0 ? res : 0;
    }
    return res;
  }
  size_t write(uint8_t b) override {
    return write(&b, 1);
  }
};

// Cảm biến vật cản (mức 0 = có vật), có lọc nhiễu
struct CamBien {
  uint8_t chan;
  bool co_vat;                    // trạng thái đã lọc nhiễu
  bool tho;                       // mức đọc được lần gần nhất
  unsigned long t_doi;            // lúc mức đọc được thay đổi
};

// Hàng đợi FIFO các sản phẩm đã phân loại đang nằm trên băng tải
#define HD_MAX 10
struct HangDoi {
  uint8_t a[HD_MAX];
  uint8_t dau = 0, n = 0;
  bool them(uint8_t v) {
    if (n >= HD_MAX) return false;
    a[(dau + n) % HD_MAX] = v;
    n++;
    return true;
  }
  int lay() {                     // -1 nếu hàng đợi rỗng
    if (n == 0) return -1;
    uint8_t v = a[dau];
    dau = (dau + 1) % HD_MAX;
    n--;
    return v;
  }
  void xoa() { dau = n = 0; }
};

// Các bước xử lý sản phẩm ở vị trí chụp ảnh (CB1)
enum BuocChup { CHO_VAT, DI_THEM, ON_DINH, CHO_KQ, RA_CB1 };

ClientKhongChan wifiClient;
PubSubClient mqtt(wifiClient);
Preferences prefs;
WebServer web(80);
DNSServer dns;

String wifi_ssid, wifi_pass, mqtt_host, mqtt_topic, mqtt_user, mqtt_pass;
uint16_t mqtt_port = MQTT_PORT_MAC_DINH;
bool broker_tu_tim = false;       // mqtt_host = "auto"
IPAddress ip_broker;              // broker tìm được (chế độ "auto")
uint16_t port_broker = MQTT_PORT_MAC_DINH;
String t_state, t_capture, t_status, t_event, t_cmd;
char mqtt_id[32];
String ds_wifi;                   // danh sách WiFi quét được (trang cài đặt), dạng <option>
String ssid_quet = "\n";          // tên các WiFi quét được, mỗi tên kẹp giữa 2 dấu xuống dòng
bool che_do_cai_dat = false;
unsigned long t_cai_dat = 0;      // lúc vào chế độ cài đặt

int time_gat = 2000;              // thời gian giữ servo ở vị trí gạt (ms)
char mang[40];
char uart_buf[40];                // dòng lệnh đang nhận từ UART
uint8_t uart_len = 0;
bool uart_bo_dong = false;        // dòng quá dài: bỏ tới hết dòng
int modee = 0;                    // 0 AUTO, 1 MANUAL
int sl_luc = 0, sl_lam = 0, sl_do = 0, sl_kxd = 0, st = 0, g1 = 0, g2 = 0, chup = 0, bt = 0;
int loi = LOI_KHONG;
bool bt_chay = false;             // băng tải đang chạy (mức thực tế trên chân BT)
unsigned long t_bt_tat = 0;       // lúc băng tải vừa dừng
unsigned long time_gui = 0, time_thu_mqtt = 0, t_nhan = 0, t_mqtt_loop = 0, t_den = 0;
unsigned long tg_thu_mqtt = TG_THU_MQTT_MIN;
bool dang_nhan = false;
bool mqtt_ok = false;             // kết quả mqtt.loop() gần nhất (tránh gọi connected() liên tục)
bool da_bao_khoi_dong = false;    // đã gửi "boot|<lý do>" qua MQTT
const char *ly_do_khoi_dong = "";

// AUTO
CamBien cb1 = {CB1, false, false, 0}, cb2 = {CB2, false, false, 0}, cb3 = {CB3, false, false, 0};
HangDoi hd12;                     // sản phẩm đã qua CB1, chưa tới CB2 (gạt 1)
HangDoi hd23;                     // sản phẩm đã qua CB2, chưa tới CB3 (gạt 2 / cuối băng tải)
BuocChup buoc = CHO_VAT;
unsigned long t_buoc = 0;         // lúc chuyển sang bước hiện tại
uint32_t ma_yc = 0;               // mã yêu cầu chụp ảnh hiện tại
unsigned long t_yc = 0;           // lần gửi yêu cầu gần nhất
unsigned long t_cho = 0;          // mốc tính thời gian chờ kết quả (đặt lại khi START)
unsigned long t_yc_dau = 0;       // lần gửi yêu cầu đầu tiên (đo thời gian chờ kết quả)
bool xong = false;                // đã nhận kết quả của yêu cầu hiện tại
int loai = LOAI_LAM;              // kết quả nhận được
char kenh_kq = '?';               // kênh mang kết quả tới: 'M' MQTT, 'U' UART
bool gat1_ra = false, gat2_ra = false;
unsigned long t_gat1 = 0, t_gat2 = 0;

// Theo dõi WiFi (chẩn đoán mất kết nối)
volatile uint8_t ly_do_mat_wifi = 0;      // ghi từ sự kiện WiFi (task khác)
volatile bool co_su_kien_mat_wifi = false;
uint8_t ly_do_da_bao = 0;
bool wifi_on = false;             // đang có WiFi (theo dõi lúc mất / có lại)
uint16_t so_lan_mat_wifi = 0;
int rssi = 0;                     // độ mạnh sóng WiFi gần nhất (dBm)
unsigned long t_co_wifi = 0, t_mat_wifi = 0, t_begin_wifi = 0, t_rssi = 0;

//*****************************************************************************************//
void setup() {
  Serial.setTxBufferSize(512);    // gửi UART không phải chờ
  Serial.begin(UART_BAUD);        // UART: kênh dự phòng nối máy tính + log gỡ lỗi (dòng bắt đầu bằng '#')
  ly_do_khoi_dong = ten_ly_do_khoi_dong();
  pinMode(CB1, INPUT_PULLUP);
  pinMode(CB2, INPUT_PULLUP);
  pinMode(CB3, INPUT_PULLUP);
  pinMode(NUT_RESET, INPUT_PULLUP);
  pinMode(LED_TT, OUTPUT);
  den(false);
  pinMode(BT, OUTPUT);
  bang_tai(TAT);
  servo1.attach(25);
  servo2.attach(13);
  servo1.write(thu);
  servo2.write(thu2);
  khoi_tao_cam_bien(cb1);
  khoi_tao_cam_bien(cb2);
  khoi_tao_cam_bien(cb3);

  doc_cau_hinh();
  chuan_bi_mqtt();
  Serial.printf("# Khoi dong, ly do: %s\n", ly_do_khoi_dong);
  gui_uart("status", "online");   // báo máy tính ESP32 vừa khởi động
  char ev[24];
  snprintf(ev, sizeof(ev), "boot|%s", ly_do_khoi_dong);
  gui_uart("event", ev);
  if (wifi_ssid.length() == 0 || giu_nut_khi_khoi_dong()) {
    bat_cai_dat();                // phát WiFi cài đặt, hệ thống vẫn chạy qua UART
  }
  else {
    ket_noi_wifi();
  }
  bat_watchdog();
}
//*****************************************************************************************//
void loop() {
  phuc_vu();
  if (modee == 0) {
    Auto();
  }
  else {
    Manual();
  }
  delay(1);
}
//*****************************************************************************************//
// Chế độ AUTO.
// Vị trí chụp (CB1): sản phẩm tới thì băng tải dừng, ESP32 yêu cầu máy tính phân loại,
// nhận kết quả thì đưa mã loại vào cuối hàng đợi hd12 và chạy tiếp.
// Do thứ tự sản phẩm trên băng tải không đổi, sản phẩm tới CB2 luôn là sản phẩm đầu hàng hd12:
//   ĐỎ thì gạt 1 gạt vào ngăn ĐỎ, loại khác chuyển sang cuối hàng đợi hd23.
// Sản phẩm tới CB3 là sản phẩm đầu hàng hd23: LỤC thì gạt 2 gạt, LAM và KHÔNG XÁC ĐỊNH
// chạy tới cuối băng tải rơi vào ngăn LAM.
// Mọi bước đều không chặn: STOP dừng băng tải ngay (giữ nguyên hàng đợi), START chạy tiếp.
void Auto() {
  unsigned long t = millis();
  int e1 = doc_cam_bien(cb1);
  int e2 = doc_cam_bien(cb2);
  int e3 = doc_cam_bien(cb3);
  (void)e1;                       // CB1 dùng theo mức (có vật / không), không dùng sườn
  cap_nhat_gat();
  // Sản phẩm chỉ di chuyển khi băng tải chạy. Vật xuất hiện ở CB2/CB3 lúc băng tải đứng yên
  // (người vận hành đặt / lấy bằng tay) không được tính, để hàng đợi không bị lệch.
  // Cho thêm TG_TRE_DUNG sau khi dừng vì cảm biến lọc nhiễu báo trễ một chút.
  bool dang_di = bt_chay || t - t_bt_tat < TG_TRE_DUNG;
  if (!dang_di) e2 = e3 = 0;

  // ---- CB2: sản phẩm vừa tới trước gạt 1
  if (e2 == 1) {
    int v = hd12.lay();
    if (v < 0) {
      Serial.println("# CB2: co vat nhung hang doi rong (vat chua qua CB1?), cho di tiep");
      v = LOAI_KXD;
    }
    if (v == LOAI_DO) {
      gat_ra(1);
      sl_do++;
      gui_du_lieu();
    }
    else if (!hd23.them(v)) {
      bao_loi(LOI_HANG_DOI);
    }
  }

  // ---- CB3: sản phẩm vừa tới trước gạt 2 / cuối băng tải
  if (e3 == 1) {
    int v = hd23.lay();
    if (v < 0) {
      Serial.println("# CB3: co vat nhung hang doi rong, bo qua");
    }
    else {
      if (v == LOAI_LUC) {
        gat_ra(2);
        sl_luc++;
      }
      else if (v == LOAI_LAM) {
        sl_lam++;
      }
      else {
        sl_kxd++;
      }
      gui_du_lieu();
    }
  }

  // ---- CB1: vị trí chụp ảnh
  switch (buoc) {
    case CHO_VAT:
      if (st == 1 && loi == LOI_KHONG && cb1.co_vat) doi_buoc(DI_THEM);
      break;
    case DI_THEM:                 // chạy thêm một chút để vật vào giữa khung hình
      if (t - t_buoc >= TG_DI_THEM) doi_buoc(ON_DINH);
      break;
    case ON_DINH:                 // băng tải đã dừng, chờ vật đứng yên rồi mới chụp
      if (t - t_buoc >= TG_ON_DINH) {
        ma_yc++;
        xong = false;
        chup = 1;
        t_yc = t_cho = t_yc_dau = t;
        gui_yeu_cau();
        gui_du_lieu();
        doi_buoc(CHO_KQ);
      }
      break;
    case CHO_KQ:
      if (xong) {
        chup = 0;
        char ev[40];
        snprintf(ev, sizeof(ev), "kq|%lu|%d|%lu|%c", (unsigned long)ma_yc, loai, t - t_yc_dau, kenh_kq);
        gui_su_kien(ev);
        if (!hd12.them(loai)) bao_loi(LOI_HANG_DOI);
        gui_du_lieu();
        doi_buoc(RA_CB1);
      }
      else if (st == 1) {         // đang STOP thì không gửi lại và không tính giờ
        if (t - t_yc >= TG_GUI_LAI_YC) {
          gui_yeu_cau();
          t_yc = t;
        }
        if (t - t_cho >= TG_CHO_KQ) bao_loi(LOI_HET_GIO);
      }
      break;
    case RA_CB1:                  // chờ sản phẩm đã phân loại rời khỏi CB1
      if (!cb1.co_vat) doi_buoc(CHO_VAT);
      break;
  }

  bool chay = st == 1 && loi == LOI_KHONG && buoc != ON_DINH && buoc != CHO_KQ;
  bang_tai(chay ? BAT : TAT);
}

void doi_buoc(BuocChup b) {
  buoc = b;
  t_buoc = millis();
}

// Gạt sản phẩm: servo ra vị trí gạt, sau time_gat ms tự thu về (cap_nhat_gat)
void gat_ra(int so) {
  if (so == 1) {
    servo1.write(gat);
    gat1_ra = true;
    t_gat1 = millis();
  }
  else {
    servo2.write(gat2);
    gat2_ra = true;
    t_gat2 = millis();
  }
}

void cap_nhat_gat() {
  unsigned long t = millis();
  if (gat1_ra && t - t_gat1 >= (unsigned long)time_gat) {
    servo1.write(thu);
    gat1_ra = false;
  }
  if (gat2_ra && t - t_gat2 >= (unsigned long)time_gat) {
    servo2.write(thu2);
    gat2_ra = false;
  }
}

// Dừng băng tải vì lỗi; người vận hành kiểm tra rồi nhấn START để chạy tiếp
void bao_loi(int ma_loi) {
  loi = ma_loi;
  st = 2;
  bang_tai(TAT);
  Serial.printf("# LOI %d: %s, da dung bang tai. Nhan START de chay tiep\n", ma_loi,
                ma_loi == LOI_HET_GIO ? "may tinh khong tra ket qua phan loai" : "hang doi day");
  char ev[32];
  snprintf(ev, sizeof(ev), "loi|%d|%lu", ma_loi, (unsigned long)ma_yc);
  gui_su_kien(ev);
  gui_du_lieu();
}

// Đưa phần AUTO về trạng thái ban đầu (khi đổi chế độ)
void xoa_auto() {
  hd12.xoa();
  hd23.xoa();
  doi_buoc(CHO_VAT);
  chup = 0;
  xong = false;
  loi = LOI_KHONG;
  gat1_ra = gat2_ra = false;
}

//*****************************************************************************************//
// Chế độ MANUAL: sau khi START, điều khiển trực tiếp 2 servo gạt và băng tải từ web.
// Chưa START hoặc đã STOP thì băng tải dừng.
void Manual() {
  if (st == 1) {
    servo1.write(g1 ? gat : thu);
    servo2.write(g2 ? gat2 : thu2);
    bang_tai(bt ? BAT : TAT);
  }
  else {
    bang_tai(TAT);
  }
}
//*****************************************************************************************//
void khoi_tao_cam_bien(CamBien &c) {
  c.tho = c.co_vat = digitalRead(c.chan) == 0;
  c.t_doi = millis();
}

// Đọc cảm biến có lọc nhiễu. Trả về 1 = vật vừa tới, -1 = vật vừa rời, 0 = không đổi
int doc_cam_bien(CamBien &c) {
  bool v = digitalRead(c.chan) == 0;
  unsigned long t = millis();
  if (v != c.tho) {
    c.tho = v;
    c.t_doi = t;
    return 0;
  }
  if (v != c.co_vat && t - c.t_doi >= TG_LOC_NHIEU) {
    c.co_vat = v;
    return v ? 1 : -1;
  }
  return 0;
}
//*****************************************************************************************//
// Bật / tắt băng tải và ghi nhớ trạng thái (dùng để biết lúc nào được phép thử kết nối broker)
void bang_tai(int muc) {
  digitalWrite(BT, muc);
  if (bt_chay && muc != BAT) t_bt_tat = millis();
  bt_chay = (muc == BAT);
}
//*****************************************************************************************//
// Việc nền gọi mỗi vòng loop(): nhận lệnh UART, giữ kết nối WiFi/MQTT, phục vụ trang
// cài đặt, gửi trạng thái định kỳ, đọc nút reset, cập nhật đèn báo, nuôi watchdog.
void phuc_vu() {
  esp_task_wdt_reset();
  unsigned long t = millis();
  doc_uart();
  if (che_do_cai_dat) {
    dns.processNextRequest();
    web.handleClient();
    // vào cài đặt bằng nút mà không ai cài trong 5 phút: quay lại dùng WiFi đã lưu
    if (wifi_ssid.length() > 0 && t - t_cai_dat > TG_CAI_DAT) tat_cai_dat();
  }
  else {
    bool co_wifi = WiFi.status() == WL_CONNECTED;
    theo_doi_wifi(co_wifi, t);
    if (!co_wifi) {
      mqtt_ok = false;
    }
    else if (t - t_mqtt_loop >= CHU_KY_MQTT) {
      t_mqtt_loop = t;
      bool truoc = mqtt_ok;
      mqtt_ok = mqtt.loop();          // nhận lệnh, giữ kết nối; trả về false nếu mất broker
      if (truoc && !mqtt_ok) {
        Serial.printf("# MQTT: mat ket noi broker (ma %d%s), WiFi van con, RSSI %d dBm\n", mqtt.state(),
                      mqtt_treo ? ", mang treo: khong gui duoc" : "", rssi);
      }
      mqtt_treo = false;
      // Kết nối broker có thể chặn chương trình vài giây (tra DNS, mở TCP), trong lúc đó
      // không đọc được cảm biến và UART. Vì vậy chỉ thử khi băng tải đang dừng,
      // và giãn dần thời gian giữa các lần thử khi lỗi liên tiếp.
      if (!mqtt_ok && !bt_chay && (time_thu_mqtt == 0 || t - time_thu_mqtt >= tg_thu_mqtt)) {
        ket_noi_mqtt();
        time_thu_mqtt = millis();
      }
    }
  }
  gui_du_lieu2();
  nut_bam();
  if (t - t_den >= CHU_KY_DEN) {
    t_den = t;
    cap_nhat_den();
  }
}
//*****************************************************************************************//
// Watchdog: nếu loop() không chạy tới phuc_vu() trong TG_WDT_MS (treo), ESP32 tự khởi động
// lại; lần khởi động sau báo lý do "WDT" lên máy tính.
void bat_watchdog() {
  esp_task_wdt_config_t c = {};
  c.timeout_ms = TG_WDT_MS;
  c.idle_core_mask = 0;           // chỉ theo dõi task loop()
  c.trigger_panic = true;
  if (esp_task_wdt_reconfigure(&c) != ESP_OK) esp_task_wdt_init(&c);
  esp_task_wdt_add(NULL);
}
//*****************************************************************************************//
// Gửi 1 dòng qua UART: "<tên>|<nội dung>"
void gui_uart(const char *ten, const char *noi_dung) {
  Serial.printf("%s|%s\n", ten, noi_dung);
}

// Gửi sự kiện qua cả UART và MQTT
void gui_su_kien(const char *noi_dung) {
  gui_uart("event", noi_dung);
  if (mqtt_ok) mqtt.publish(t_event.c_str(), noi_dung);
}
//*****************************************************************************************//
// Khung dữ liệu gửi lên PC (qua cả UART và MQTT):
// mode|st|chup|sl_do|sl_luc|sl_lam|g1|g2|bt|rssi|mat_wifi|sl_kxd|loi|tren_bt
void gui_du_lieu() {
  char buf[96];
  snprintf(buf, sizeof(buf), "%d|%d|%d|%d|%d|%d|%d|%d|%d|%d|%u|%d|%d|%u",
           modee, st, chup, sl_do, sl_luc, sl_lam, g1, g2, bt, wifi_on ? rssi : 0, so_lan_mat_wifi,
           sl_kxd, loi, (unsigned)(hd12.n + hd23.n));
  gui_uart("state", buf);
  if (mqtt_ok) mqtt.publish(t_state.c_str(), buf);
}
//*****************************************************************************************//
void gui_du_lieu2() {
  if (millis() - time_gui >= 500) {
    gui_du_lieu();
    time_gui = millis();
  }
}
//*****************************************************************************************//
// Yêu cầu PC chụp ảnh và phân loại sản phẩm đang nằm ở CB1 (qua cả UART và MQTT)
void gui_yeu_cau() {
  char buf[12];
  snprintf(buf, sizeof(buf), "%lu", (unsigned long)ma_yc);
  gui_uart("capture", buf);
  if (mqtt_ok) mqtt.publish(t_capture.c_str(), buf);
}
//*****************************************************************************************//
// Nhận lệnh từ máy tính qua UART: mỗi dòng giống payload của <p>/cmd
void doc_uart() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (uart_len > 0 && !uart_bo_dong) xu_ly_lenh(uart_buf, uart_len, 'U');
      uart_len = 0;
      uart_bo_dong = false;
    }
    else if (uart_len < sizeof(uart_buf) - 1) {
      uart_buf[uart_len++] = c;
    }
    else {
      uart_bo_dong = true;
    }
  }
}
//*****************************************************************************************//
// Nhận lệnh từ máy tính qua topic <p>/cmd
void nhan_lenh(char *topic, byte *payload, unsigned int len) {
  xu_ly_lenh((const char *)payload, len, 'M');
}
//*****************************************************************************************//
// Xử lý 1 lệnh "<lệnh>|<giá trị>[|<mã yêu cầu>]", đến từ MQTT ('M') hoặc UART ('U').
// Giá trị ngoài phạm vi bị bỏ qua (chống lệnh hỏng do nhiễu đường truyền).
void xu_ly_lenh(const char *data, unsigned int len, char kenh) {
  if (len >= sizeof(mang)) len = sizeof(mang) - 1;
  memcpy(mang, data, len);
  mang[len] = 0;
  char *lenh = strtok(mang, "|\r\n");
  char *gia_tri = strtok(NULL, "|\r\n");
  char *ma = strtok(NULL, "|\r\n");
  if (lenh == NULL || gia_tri == NULL) return;
  int v = atoi(gia_tri);
  bool bat_tat = (v == 0 || v == 1);

  if (strcmp(lenh, "a") == 0) {
    if (!bat_tat) return;
    modee = v;
    st = 0;
    bang_tai(TAT);
    bt = 0;
    g1 = 0;
    g2 = 0;
    servo1.write(thu);            // thu gạt về: tránh gạt còn chìa ra khi đổi chế độ
    servo2.write(thu2);
    xoa_auto();                   // bỏ hàng đợi: người vận hành có thể đã lấy sản phẩm ra
  }
  else if (strcmp(lenh, "b") == 0) {
    if (v < 0 || v > 2) return;
    st = v;
    if (st == 2) {
      bang_tai(TAT);              // STOP: dừng băng tải ngay
    }
    else if (st == 1) {
      loi = LOI_KHONG;            // START sau khi lỗi: chạy tiếp
      if (buoc == CHO_KQ) {       // đang chờ kết quả: gửi lại yêu cầu, tính lại thời gian chờ
        t_yc = t_cho = millis();
        gui_yeu_cau();
      }
    }
  }
  else if (strcmp(lenh, "c") == 0) { if (bat_tat) g1 = v; }
  else if (strcmp(lenh, "d") == 0) { if (bat_tat) g2 = v; }
  else if (strcmp(lenh, "e") == 0) { if (bat_tat) bt = v; }
  else if (strcmp(lenh, "f") == 0) {
    // chỉ nhận kết quả hợp lệ, khi đang chờ và đúng mã yêu cầu (bỏ qua kết quả cũ gửi lặp
    // và bản trùng do máy tính gửi kết quả qua cả 2 kênh)
    if (v >= 0 && v <= 3 && chup == 1 && !xong && (ma == NULL || strtoul(ma, NULL, 10) == ma_yc)) {
      loai = v;
      kenh_kq = kenh;
      xong = true;
    }
  }
  else if (strcmp(lenh, "g") == 0) {
    if (v == 1) {
      sl_do = sl_luc = sl_lam = sl_kxd = 0;
      Serial.println("# Da xoa bo dem");
      gui_du_lieu();
    }
  }
}
//*****************************************************************************************//
// Topic, thông số MQTT và mã yêu cầu ban đầu (gọi 1 lần khi khởi động)
void chuan_bi_mqtt() {
  t_state = mqtt_topic + "/state";
  t_capture = mqtt_topic + "/capture";
  t_status = mqtt_topic + "/status";
  t_event = mqtt_topic + "/event";
  t_cmd = mqtt_topic + "/cmd";
  wifiClient.setConnectionTimeout(2000);   // không để việc mở kết nối broker chặn quá lâu
  broker_tu_tim = mqtt_host.equalsIgnoreCase("auto");
  if (!broker_tu_tim) mqtt.setServer(mqtt_host.c_str(), mqtt_port);
  mqtt.setCallback(nhan_lenh);
  mqtt.setKeepAlive(10);
  mqtt.setSocketTimeout(2);
  ma_yc = esp_random() % 100000;  // mã khác nhau sau mỗi lần khởi động
}
//*****************************************************************************************//
void ket_noi_wifi() {
  static bool da_dang_ky = false;
  if (!da_dang_ky) {
    WiFi.onEvent(su_kien_wifi);
    da_dang_ky = true;
  }
  WiFi.persistent(false);         // SSID đã lưu trong Preferences: không ghi lại flash mỗi lần kết nối
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);           // giảm độ trễ nhận lệnh, tránh rớt gói do tiết kiệm điện
  WiFi.setAutoReconnect(true);
  WiFi.setTxPower(WIFI_TX_POWER);
  WiFi.begin(wifi_ssid.c_str(), wifi_pass.c_str());
  t_co_wifi = t_begin_wifi = millis();
  Serial.printf("# WiFi: dang ket noi \"%s\"\n", wifi_ssid.c_str());

  uint8_t mac[6];
  WiFi.macAddress(mac);
  snprintf(mqtt_id, sizeof(mqtt_id), "csort-esp32-%02X%02X%02X", mac[3], mac[4], mac[5]);
}
//*****************************************************************************************//
// Sự kiện WiFi chạy ở task khác: chỉ ghi lại, việc in log làm trong theo_doi_wifi()
// để không chen ngang các dòng dữ liệu đang gửi qua UART.
void su_kien_wifi(arduino_event_id_t event, arduino_event_info_t info) {
  if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    ly_do_mat_wifi = info.wifi_sta_disconnected.reason;
    co_su_kien_mat_wifi = true;
  }
}
//*****************************************************************************************//
// Ghi log lúc mất / có lại WiFi (kèm lý do và độ mạnh sóng) và tự kết nối lại
// khi lõi ESP32 không tự làm.
void theo_doi_wifi(bool co_wifi, unsigned long t) {
  if (co_wifi) {
    t_co_wifi = t;
    if (!wifi_on) {
      wifi_on = true;
      rssi = WiFi.RSSI();
      t_rssi = t;
      if (t_mat_wifi) {
        Serial.printf("# WiFi: da ket noi lai sau %lu s, RSSI %d dBm\n", (t - t_mat_wifi) / 1000, rssi);
      }
      else {
        Serial.printf("# WiFi: da ket noi, IP %s, kenh %d, RSSI %d dBm\n",
                      WiFi.localIP().toString().c_str(), (int)WiFi.channel(), rssi);
      }
      t_mat_wifi = 0;
    }
    else if (t - t_rssi >= 2000) {
      t_rssi = t;
      rssi = WiFi.RSSI();
    }
  }
  if (co_su_kien_mat_wifi) {
    co_su_kien_mat_wifi = false;
    uint8_t r = ly_do_mat_wifi;
    if (wifi_on) {
      wifi_on = false;
      so_lan_mat_wifi++;
      t_mat_wifi = t;
      Serial.printf("# WiFi: MAT KET NOI (lan %u), ly do %u %s, RSSI truoc do %d dBm, bang tai %s\n",
                    so_lan_mat_wifi, r, WiFi.disconnectReasonName((wifi_err_reason_t)r), rssi,
                    bt_chay ? "dang chay" : "dung");
    }
    else if (r != ly_do_da_bao && r != WIFI_REASON_ASSOC_LEAVE) {
      Serial.printf("# WiFi: chua ket noi duoc, ly do %u %s\n", r, WiFi.disconnectReasonName((wifi_err_reason_t)r));
    }
    ly_do_da_bao = r;
  }
  // Lõi ESP32 chỉ tự kết nối lại với một số lý do mất kết nối (không tự thử lại sau
  // AUTH_FAIL, ASSOC_LEAVE...). Mất WiFi quá TG_THU_WIFI thì tự gọi kết nối lại.
  // WiFi.begin() không chặn chương trình.
  if (!co_wifi && t - t_co_wifi >= TG_THU_WIFI && t - t_begin_wifi >= TG_THU_WIFI) {
    t_begin_wifi = t;
    Serial.printf("# WiFi: da mat %lu s, thu ket noi lai%s\n", (t - t_co_wifi) / 1000,
                  wifi_ssid.endsWith("5G") || wifi_ssid.endsWith("5g")
                    ? " (ten WiFi co duoi 5G: ESP32 chi dung duoc WiFi 2.4 GHz)" : "");
    WiFi.disconnectAsync();
    WiFi.begin(wifi_ssid.c_str(), wifi_pass.c_str());
  }
}
//*****************************************************************************************//
// Chế độ "auto": hỏi trong mạng WiFi xem laptop nào đang chạy broker cho topic này.
// Chặn tối đa 2 x TG_CHO_TIM ms (chỉ gọi khi băng tải dừng, như việc kết nối broker),
// trong lúc chờ vẫn nhận lệnh UART.
bool tim_broker() {
  WiFiUDP udp;
  if (!udp.begin(0)) return false;          // cổng nguồn ngẫu nhiên
  char goi[80];
  snprintf(goi, sizeof(goi), "CSORT?|%s", mqtt_topic.c_str());
  for (int lan = 0; lan < 2; lan++) {
    // lần 1 gửi broadcast của mạng con, lần 2 gửi 255.255.255.255 (một số điểm phát chỉ chuyển loại này)
    IPAddress dich = lan == 0 ? WiFi.broadcastIP() : IPAddress(255, 255, 255, 255);
    udp.beginPacket(dich, CONG_TIM_BROKER);
    udp.write((const uint8_t *)goi, strlen(goi));
    udp.endPacket();
    unsigned long t0 = millis();
    while (millis() - t0 < TG_CHO_TIM) {
      if (udp.parsePacket() > 0) {
        char buf[32];
        int n = udp.read(buf, sizeof(buf) - 1);
        buf[n > 0 ? n : 0] = 0;
        if (strncmp(buf, "CSORT!|", 7) == 0) {
          ip_broker = udp.remoteIP();
          int p = atoi(buf + 7);
          port_broker = (p > 0 && p < 65536) ? p : mqtt_port;
          udp.stop();
          mqtt.setServer(ip_broker, port_broker);
          return true;
        }
      }
      doc_uart();
      esp_task_wdt_reset();
      delay(5);
    }
  }
  udp.stop();
  return false;
}

void ket_noi_mqtt() {
  if (broker_tu_tim) {
    if (!tim_broker()) {
      mqtt_ok = false;
      tg_thu_mqtt = min(tg_thu_mqtt * 2, TG_THU_MQTT_MAX);
      Serial.printf("# MQTT: khong tim thay may tinh chay broker trong mang (WEB_YOLO chua chay?), "
                    "thu lai sau %lu s\n", tg_thu_mqtt / 1000);
      return;
    }
    Serial.printf("# MQTT: tim thay broker %s:%u, ket noi ... ", ip_broker.toString().c_str(), port_broker);
  }
  else {
    Serial.printf("# MQTT: ket noi %s:%u ... ", mqtt_host.c_str(), mqtt_port);
  }
  // Tài khoản broker (để trống nếu broker cho phép kết nối không cần đăng nhập)
  const char *user = mqtt_user.length() ? mqtt_user.c_str() : NULL;
  const char *pass = mqtt_user.length() ? mqtt_pass.c_str() : NULL;
  // LWT: broker tự báo "offline" cho PC nếu ESP32 mất kết nối đột ngột
  if (mqtt.connect(mqtt_id, user, pass, t_status.c_str(), 1, true, "offline")) {
    Serial.println("OK");
    mqtt_ok = true;
    tg_thu_mqtt = TG_THU_MQTT_MIN;
    mqtt.publish(t_status.c_str(), "online", true);
    mqtt.subscribe(t_cmd.c_str(), 1);
    if (!da_bao_khoi_dong) {        // báo lý do khởi động 1 lần (để chẩn đoán sụt áp, treo...)
      char ev[24];
      snprintf(ev, sizeof(ev), "boot|%s", ly_do_khoi_dong);
      mqtt.publish(t_event.c_str(), ev);
      da_bao_khoi_dong = true;
    }
    gui_du_lieu();
    if (chup == 1) gui_yeu_cau();   // đang chờ kết quả thì gửi lại yêu cầu
  }
  else {
    mqtt_ok = false;
    tg_thu_mqtt = min(tg_thu_mqtt * 2, TG_THU_MQTT_MAX);
    // mã 4 / 5: sai tài khoản hoặc broker không cho phép
    Serial.printf("loi %d, thu lai sau %lu s\n", mqtt.state(), tg_thu_mqtt / 1000);
  }
}
//*****************************************************************************************//
// Lý do khởi động lần này. BROWNOUT = sụt áp nguồn (thường do servo/động cơ dùng chung nguồn).
const char *ten_ly_do_khoi_dong() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:  return "POWERON";    // cấp nguồn / nạp firmware
    case ESP_RST_SW:       return "SW";         // ESP.restart(): nút reset, lưu cài đặt
    case ESP_RST_EXT:      return "EXT";        // chân reset ngoài
    case ESP_RST_BROWNOUT: return "BROWNOUT";   // sụt áp
    case ESP_RST_PANIC:    return "PANIC";      // lỗi chương trình
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:      return "WDT";        // treo, watchdog
    default:               return "OTHER";
  }
}
//*****************************************************************************************//
// Nút GPIO18: nhấn giữ 5 s thì reset hệ thống
void nut_bam() {
  if (digitalRead(NUT_RESET) != NUT_NHAN) {
    dang_nhan = false;
    return;
  }
  if (!dang_nhan) {
    dang_nhan = true;
    t_nhan = millis();
    return;
  }
  if (millis() - t_nhan >= TG_GIU_RESET) {
    reset_he_thong();
  }
}
//*****************************************************************************************//
// Dừng băng tải, đưa servo về vị trí thu, báo cho PC rồi khởi động lại ESP32
// (bộ đếm và chế độ trở về mặc định: AUTO, chờ START).
void reset_he_thong() {
  Serial.println("# Reset he thong (giu nut 5 s)");
  bang_tai(TAT);
  servo1.write(thu);
  servo2.write(thu2);
  gui_uart("event", "reset");
  if (mqtt.connected()) {
    mqtt.publish(t_event.c_str(), "reset");
    mqtt.publish(t_status.c_str(), "offline", true);
    mqtt.loop();
    delay(100);
    mqtt.disconnect();
  }
  Serial.flush();
  den(false);
  delay(300);
  ESP.restart();
}
//*****************************************************************************************//
void den(bool sang) {
  digitalWrite(LED_TT, sang ? LED_SANG : !LED_SANG);
}

void cap_nhat_den() {
  unsigned long t = millis();
  bool sang;
  if (dang_nhan && t - t_nhan >= 500) {
    sang = (t / 50) % 2;                       // đang giữ nút: nháy rất nhanh
  }
  else if (loi != LOI_KHONG) {
    unsigned long p = t % 1500;                // lỗi: nháy ba
    sang = p < 100 || (p >= 250 && p < 350) || (p >= 500 && p < 600);
  }
  else if (che_do_cai_dat) {
    unsigned long p = t % 1200;                // nháy đôi
    sang = p < 100 || (p >= 250 && p < 350);
  }
  else if (!wifi_on) {
    sang = (t / 150) % 2;                      // mất WiFi: nháy nhanh
  }
  else if (!mqtt_ok) {
    sang = (t / 500) % 2;                      // chưa vào broker: nháy chậm
  }
  else {
    sang = true;                               // sẵn sàng
  }
  den(sang);
}
//*****************************************************************************************//
// ------------------------------- cấu hình WiFi / MQTT ------------------------------------//
void doc_cau_hinh() {
  prefs.begin("csort", true);
  wifi_ssid = prefs.getString("ssid", "");
  wifi_pass = prefs.getString("pass", "");
  mqtt_host = prefs.getString("host", MQTT_BROKER_MAC_DINH);
  mqtt_port = prefs.getUShort("port", MQTT_PORT_MAC_DINH);
  mqtt_topic = prefs.getString("topic", MQTT_TOPIC_MAC_DINH);
  mqtt_user = prefs.getString("muser", MQTT_USER_MAC_DINH);
  mqtt_pass = prefs.getString("mpass", "");
  prefs.end();
  if (mqtt_host.length() == 0) mqtt_host = MQTT_BROKER_MAC_DINH;
  if (mqtt_topic.length() == 0) mqtt_topic = MQTT_TOPIC_MAC_DINH;
  if (mqtt_port == 0) mqtt_port = MQTT_PORT_MAC_DINH;
}

// Nút đang được giữ lúc khởi động (thường là ngay sau khi reset bằng nút):
// giữ tiếp 3 s (đèn sáng liên tục) thì vào chế độ cài đặt, thả sớm thì chạy bình thường.
bool giu_nut_khi_khoi_dong() {
  if (digitalRead(NUT_RESET) != NUT_NHAN) return false;
  unsigned long t0 = millis();
  while (digitalRead(NUT_RESET) == NUT_NHAN) {
    den(true);
    if (millis() - t0 >= TG_GIU_CAI_DAT) return true;
    delay(10);
  }
  den(false);
  return false;
}

String html(const String &s) {
  String r;
  for (unsigned int i = 0; i < s.length(); i++) {
    char c = s[i];
    if (c == '&') r += "&amp;";
    else if (c == '<') r += "&lt;";
    else if (c == '>') r += "&gt;";
    else if (c == '"') r += "&quot;";
    else if (c == '\'') r += "&#39;";
    else r += c;
  }
  return r;
}

void trang_cai_dat() {
  String p;
  p.reserve(3800);
  p += F("<!doctype html><html lang='vi'><head><meta charset='utf-8'>"
         "<meta name='viewport' content='width=device-width,initial-scale=1'>"
         "<title>Cài đặt ESP32</title><style>"
         "body{font-family:system-ui,sans-serif;background:#f4f6f8;margin:0;padding:16px;color:#1d2733}"
         "form{max-width:420px;margin:auto;background:#fff;padding:20px;border-radius:12px;box-shadow:0 2px 10px #0001}"
         "h2{margin:0 0 4px}h3{margin:20px 0 0;font-size:15px}p{color:#5b6b7b;margin:0 0 16px;font-size:14px}"
         "label{display:block;font-size:14px;margin:12px 0 4px;font-weight:600}"
         "input{width:100%;box-sizing:border-box;padding:10px;border:1px solid #c9d2dc;border-radius:8px;font-size:16px}"
         "button{margin-top:20px;width:100%;padding:12px;border:0;border-radius:8px;background:#1e7be0;color:#fff;font-size:16px;font-weight:600}"
         "small{color:#5b6b7b}</style></head><body><form method='post' action='/luu'>"
         "<h2>Cài đặt kết nối ESP32</h2><p>Hệ thống phân loại sản phẩm theo màu sắc</p>"
         "<label>Tên WiFi</label><input name='ssid' list='ds' required value='");
  p += html(wifi_ssid);
  p += F("'><datalist id='ds'>");
  p += ds_wifi;
  p += F("</datalist><label>Mật khẩu WiFi</label>"
         "<input name='pass' type='password' placeholder='để trống: giữ mật khẩu đã lưu'>"
         "<small>Để trống thì giữ mật khẩu đã lưu (nếu không đổi tên WiFi). "
         "WiFi mới không có mật khẩu thì cũng để trống.</small>"
         "<label>MQTT broker</label><input name='host' required value='");
  p += html(mqtt_host);
  p += F("'><small><b>auto</b> = tự tìm laptop chạy WEB_YOLO trong cùng mạng WiFi (khuyên dùng). "
         "Hoặc nhập IP / tên miền broker, ví dụ broker.emqx.io</small>"
         "<label>Cổng MQTT</label><input name='port' type='number' min='1' max='65535' value='");
  p += String(mqtt_port);
  p += F("'><label>Tiền tố topic</label><input name='topic' required value='");
  p += html(mqtt_topic);
  p += F("'><small>Phải trùng MQTT_TOPIC trong WEB_YOLO/config.py</small>"
         "<h3>Tài khoản MQTT (không bắt buộc)</h3>"
         "<label>Tên đăng nhập</label><input name='muser' autocomplete='off' value='");
  p += html(mqtt_user);
  p += F("'><label>Mật khẩu MQTT</label>"
         "<input name='mpass' type='password' placeholder='để trống: giữ mật khẩu đã lưu'>"
         "<small>Mosquitto trên laptop: tên csort, mật khẩu xem MQTT_PASSWORD trong "
         "WEB_YOLO/config_rieng.py. Để trống tên đăng nhập nếu dùng broker công cộng.</small>"
         "<button type='submit'>Lưu và khởi động lại</button></form></body></html>");
  web.send(200, "text/html; charset=utf-8", p);
}

void luu_cai_dat() {
  String ssid = web.arg("ssid");
  String host = web.arg("host");
  String topic = web.arg("topic");
  String muser = web.arg("muser");
  ssid.trim();
  host.trim();
  topic.trim();
  muser.trim();
  while (topic.endsWith("/")) topic.remove(topic.length() - 1);
  long port = web.arg("port").toInt();
  if (ssid.length() == 0 || host.length() == 0 || topic.length() == 0 ||
      topic.indexOf('#') >= 0 || topic.indexOf('+') >= 0 || port < 1 || port > 65535) {
    web.send(400, "text/plain; charset=utf-8", "Thông tin không hợp lệ, hãy quay lại và nhập lại.");
    return;
  }
  // Tên WiFi không có trong danh sách ESP32 quét thấy (thường do chọn nhầm mạng 5 GHz,
  // ESP32 chỉ dùng được WiFi 2.4 GHz): cảnh báo, chỉ lưu khi người dùng xác nhận.
  if (ssid_quet.length() > 1 && ssid_quet.indexOf("\n" + ssid + "\n") < 0 && web.arg("chac") != "1") {
    String w;
    w.reserve(2000);
    w += F("<!doctype html><html lang='vi'><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
           "<body style='font-family:system-ui;padding:20px;max-width:440px;margin:auto'>"
           "<h3 style='color:#c62828'>ESP32 không thấy WiFi \"");
    w += html(ssid);
    w += F("\"</h3><p>ESP32 chỉ kết nối được WiFi <b>2.4 GHz</b>. Mạng có tên kết thúc bằng <b>5G</b> "
           "thường là 5 GHz: hãy chọn mạng cùng tên không có đuôi 5G.</p>"
           "<p><a href='/'>&larr; Quay lại chọn mạng khác</a></p><form method='post' action='/luu'>");
    const char *ten[] = {"ssid", "pass", "host", "port", "topic", "muser", "mpass"};
    for (const char *k : ten) {
      w += "<input type='hidden' name='" + String(k) + "' value='" + html(web.arg(k)) + "'>";
    }
    w += F("<input type='hidden' name='chac' value='1'>"
           "<button style='padding:10px 16px'>Vẫn lưu (mạng ẩn / ở xa)</button></form></body></html>");
    web.send(200, "text/html; charset=utf-8", w);
    return;
  }
  // Ô mật khẩu để trống: giữ mật khẩu đã lưu nếu vẫn là WiFi / tài khoản cũ
  String pass = web.arg("pass");
  if (pass.length() == 0 && ssid == wifi_ssid) pass = wifi_pass;
  String mpass = web.arg("mpass");
  if (mpass.length() == 0 && muser == mqtt_user) mpass = mqtt_pass;
  if (muser.length() == 0) mpass = "";

  prefs.begin("csort", false);
  prefs.putString("ssid", ssid);
  prefs.putString("pass", pass);
  prefs.putString("host", host);
  prefs.putUShort("port", (uint16_t)port);
  prefs.putString("topic", topic);
  prefs.putString("muser", muser);
  prefs.putString("mpass", mpass);
  prefs.end();
  web.send(200, "text/html; charset=utf-8",
           "<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
           "<body style='font-family:system-ui;padding:24px'><h3>Đã lưu.</h3>"
           "<p>ESP32 đang khởi động lại và kết nối WiFi \"" + html(ssid) + "\". "
           "Đèn GPIO33 sáng liên tục là đã kết nối xong.</p></body>");
  bang_tai(TAT);                  // hệ thống có thể đang chạy qua UART: dừng an toàn trước khi khởi động lại
  servo1.write(thu);
  servo2.write(thu2);
  gui_uart("event", "reset");
  Serial.flush();
  delay(1500);
  ESP.restart();
}

// Chế độ cài đặt: ESP32 phát WiFi "ColorSort-Setup" (mật khẩu 12345678), mở trang
// http://192.168.4.1 để nhập WiFi và MQTT broker. Hàm này không chặn chương trình:
// trang cài đặt được phục vụ trong phuc_vu(), hệ thống vẫn chạy và trao đổi với
// máy tính qua UART trong lúc cài đặt.
void bat_cai_dat() {
  che_do_cai_dat = true;
  t_cai_dat = millis();
  Serial.println("# Che do cai dat WiFi: ket noi WiFi \"" AP_TEN "\", mo http://192.168.4.1");
  WiFi.mode(WIFI_AP_STA);
  WiFi.softAP(AP_TEN, AP_MAT_KHAU);
  delay(100);
  int n = WiFi.scanNetworks();
  ds_wifi = "";
  ssid_quet = "\n";
  for (int i = 0; i < n; i++) {
    ds_wifi += "<option value=\"" + html(WiFi.SSID(i)) + "\">" + String(WiFi.RSSI(i)) + " dBm</option>";
    ssid_quet += WiFi.SSID(i) + "\n";
  }
  WiFi.scanDelete();
  dns.start(53, "*", WiFi.softAPIP());   // điện thoại tự bật trang cài đặt
  web.on("/", HTTP_GET, trang_cai_dat);
  web.on("/luu", HTTP_POST, luu_cai_dat);
  web.onNotFound([]() {
    web.sendHeader("Location", "http://192.168.4.1/");
    web.send(302, "text/plain", "");
  });
  web.begin();
}

// Thoát chế độ cài đặt và kết nối WiFi đã lưu, không cần khởi động lại
// (giữ nguyên bộ đếm và trạng thái đang chạy).
void tat_cai_dat() {
  Serial.println("# Het thoi gian cai dat, ket noi WiFi da luu");
  web.stop();
  dns.stop();
  WiFi.softAPdisconnect(true);
  che_do_cai_dat = false;
  ket_noi_wifi();
}
