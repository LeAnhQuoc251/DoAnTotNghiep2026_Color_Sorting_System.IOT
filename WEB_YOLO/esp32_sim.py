"""
Mô phỏng ESP32 + băng tải, dùng khi không có phần cứng (demo, kiểm thử).

Thuật toán điều khiển giống hệt firmware ESP32_FIRMWARE.ino (AUTO dùng hàng đợi FIFO,
không chặn, hết giờ chờ kết quả thì dừng và báo lỗi, MANUAL, xoá bộ đếm) và nói cùng
giao thức MQTT (state / capture / status / event / cmd).

Hai cách dùng:

1) Chạy cùng web (thay cho ESP32 thật), qua MQTT:
       py -3.12 esp32_sim.py --topic csort/sim
       py -3.12 app.py --topic csort/sim --serial-port none
   Mở web, nhấn START: sản phẩm ảo màu ngẫu nhiên chạy trên băng tải ảo, tới CB1 thì
   web phân loại bằng camera thật. Camera không thấy sản phẩm ảo nên thường ra
   KHÔNG XÁC ĐỊNH; muốn thấy màu, đặt vật thật trước camera hoặc dùng --camera <video>.
   Dùng topic riêng (vd. csort/sim) để không lẫn với ESP32 thật.

2) Tự kiểm tra thuật toán, không cần MQTT / camera (chạy nhanh hơn thời gian thực):
       py -3.12 esp32_sim.py --self-test 500
   Máy tính ảo trả đúng màu thật (thỉnh thoảng KHÔNG XÁC ĐỊNH, chậm, hoặc không trả để
   thử hết giờ chờ). Cuối cùng kiểm tra mọi sản phẩm rơi đúng ngăn và bộ đếm khớp.
"""
import argparse
import logging
import queue
import random
import sys
import time

import config as cfg

log = logging.getLogger("sim")

# Mã loại giống firmware
LAM, DO, LUC, KXD = 0, 1, 2, 3
TEN = {LAM: "LAM", DO: "ĐỎ", LUC: "LỤC", KXD: "KXĐ"}

# Thời gian (giây) giống firmware
TG_DI_THEM = 0.1
TG_ON_DINH = 0.5
TG_GUI_LAI_YC = 2.0
TG_CHO_KQ = 10.0
TG_GAT = 2.0
TG_TRE_DUNG = 0.3
HD_MAX = 10

# Băng tải ảo (cm)
VI_TRI = {"CB1": 30.0, "CB2": 60.0, "CB3": 90.0}
CUOI = 100.0
DAI_SP = 5.0


class BangTaiAo:
    """Mô hình vật lý: sản phẩm chạy trên băng tải, cảm biến, gạt, rơi ở cuối."""

    def __init__(self, rng, toc_do=8.0, cach=4.0):
        self.rng = rng
        self.toc_do = toc_do          # cm/s
        self.cach = cach              # giây giữa 2 lần đặt sản phẩm (khi băng tải chạy)
        self.sp = []                  # {"id", "mau", "x"}: x = mép sau
        self.ngan = {"gat1": [], "gat2": [], "cuoi": []}
        self._id = 0
        self._t_dat = 0.0

    def buoc(self, dt, chay, so_toi_da=None):
        if not chay:
            return
        for p in self.sp:
            p["x"] += self.toc_do * dt
        for p in [p for p in self.sp if p["x"] > CUOI]:
            self.sp.remove(p)
            self.ngan["cuoi"].append(p)
        self._t_dat += dt
        con_cho = all(p["x"] > DAI_SP * 2 for p in self.sp)
        if self._t_dat >= self.cach and con_cho and (so_toi_da is None or self._id < so_toi_da):
            self._t_dat = 0.0
            self._id += 1
            self.sp.append({"id": self._id, "mau": self.rng.choice([LAM, DO, LUC]), "x": -DAI_SP})

    def co_vat(self, cb):
        x = VI_TRI[cb]
        return next((p for p in self.sp if p["x"] <= x <= p["x"] + DAI_SP), None)

    def gat(self, cb, ngan):
        p = self.co_vat(cb)
        if p:
            self.sp.remove(p)
            self.ngan[ngan].append(p)


class HangDoi:
    def __init__(self):
        self.a = []

    def them(self, v):
        if len(self.a) >= HD_MAX:
            return False
        self.a.append(v)
        return True

    def lay(self):
        return self.a.pop(0) if self.a else -1


class Esp32Ao:
    """Logic điều khiển giống firmware. gui(tên, nội dung) gửi lên máy tính."""

    def __init__(self, bang_tai, gui, ma_dau=1000):
        self.bt_vl = bang_tai
        self.gui = gui
        self.mode = 0
        self.st = 0
        self.sl = {DO: 0, LUC: 0, LAM: 0, KXD: 0}
        self.g1 = self.g2 = self.bt = 0
        self.chup = 0
        self.loi = 0
        self.hd12, self.hd23 = HangDoi(), HangDoi()
        self.buoc_chup = "CHO_VAT"
        self.t_buoc = 0.0
        self.ma_yc = ma_dau
        self.t_yc = self.t_cho = self.t_yc_dau = 0.0
        self.xong = False
        self.loai = LAM
        self.kenh_kq = "M"
        self.gat_ra = {1: None, 2: None}
        self.bt_chay = False
        self.t_bt_tat = -10.0
        self.cb_truoc = {"CB2": False, "CB3": False}
        self.t_gui = 0.0
        self.now = 0.0
        self.vat_o_cb1 = None          # sản phẩm đang được chụp (để tự kiểm tra)
        self.ket_qua_sp = {}           # id sản phẩm -> loại nhận được

    # ------------------------------------------------------------ gửi
    def gui_du_lieu(self):
        tren_bt = len(self.hd12.a) + len(self.hd23.a)
        self.gui("state", f"{self.mode}|{self.st}|{self.chup}|{self.sl[DO]}|{self.sl[LUC]}|{self.sl[LAM]}|"
                          f"{self.g1}|{self.g2}|{self.bt}|-55|0|{self.sl[KXD]}|{self.loi}|{tren_bt}")

    def gui_yeu_cau(self):
        self.gui("capture", str(self.ma_yc))

    def bao_loi(self, ma):
        self.loi = ma
        self.st = 2
        self.bang_tai(False)
        log.warning("ESP32 ảo: LỖI %d, dừng băng tải", ma)
        self.gui("event", f"loi|{ma}|{self.ma_yc}")
        self.gui_du_lieu()

    def bang_tai(self, bat):
        if self.bt_chay and not bat:
            self.t_bt_tat = self.now
        self.bt_chay = bat

    # ------------------------------------------------------------ lệnh
    def xu_ly_lenh(self, text, kenh="M"):
        parts = text.strip().split("|")
        if len(parts) < 2:
            return
        lenh, ma = parts[0], parts[2] if len(parts) > 2 else None
        try:
            v = int(parts[1])
        except ValueError:
            return
        if lenh == "a" and v in (0, 1):
            self.mode, self.st, self.bt, self.g1, self.g2 = v, 0, 0, 0, 0
            self.bang_tai(False)
            self.hd12, self.hd23 = HangDoi(), HangDoi()
            self.buoc_chup, self.t_buoc = "CHO_VAT", self.now
            self.chup, self.xong, self.loi = 0, False, 0
            self.gat_ra = {1: None, 2: None}
        elif lenh == "b" and 0 <= v <= 2:
            self.st = v
            if v == 2:
                self.bang_tai(False)
            elif v == 1:
                self.loi = 0
                if self.buoc_chup == "CHO_KQ":
                    self.t_yc = self.t_cho = self.now
                    self.gui_yeu_cau()
        elif lenh == "c" and v in (0, 1):
            self.g1 = v
        elif lenh == "d" and v in (0, 1):
            self.g2 = v
        elif lenh == "e" and v in (0, 1):
            self.bt = v
        elif lenh == "f":
            if 0 <= v <= 3 and self.chup == 1 and not self.xong and (ma is None or int(ma) == self.ma_yc):
                self.loai, self.kenh_kq, self.xong = v, kenh, True
        elif lenh == "g" and v == 1:
            self.sl = {DO: 0, LUC: 0, LAM: 0, KXD: 0}
            self.gui_du_lieu()

    # ------------------------------------------------------------ vòng lặp
    def tick(self, now):
        self.now = now
        if now - self.t_gui >= 0.5:
            self.t_gui = now
            self.gui_du_lieu()
        if self.mode == 0:
            self._auto()
        else:
            chay = self.st == 1 and self.bt == 1
            self.bang_tai(chay)
            if self.st == 1:
                if self.g1:
                    self.bt_vl.gat("CB2", "gat1")
                if self.g2:
                    self.bt_vl.gat("CB3", "gat2")

    def _canh_len(self, cb):
        co = self.bt_vl.co_vat(cb) is not None
        len_ = co and not self.cb_truoc[cb]
        self.cb_truoc[cb] = co
        return len_

    def _auto(self):
        now = self.now
        for so, cb in ((1, "CB2"), (2, "CB3")):
            if self.gat_ra[so] is not None and now - self.gat_ra[so] >= TG_GAT:
                self.gat_ra[so] = None
        dang_di = self.bt_chay or now - self.t_bt_tat < TG_TRE_DUNG
        e2, e3 = self._canh_len("CB2"), self._canh_len("CB3")
        if not dang_di:
            e2 = e3 = False

        if e2:
            v = self.hd12.lay()
            if v < 0:
                v = KXD
            if v == DO:
                self.gat_ra[1] = now
                self.bt_vl.gat("CB2", "gat1")     # servo gạt sản phẩm vào ngăn ĐỎ
                self.sl[DO] += 1
                self.gui_du_lieu()
            elif not self.hd23.them(v):
                self.bao_loi(2)
        if e3:
            v = self.hd23.lay()
            if v >= 0:
                if v == LUC:
                    self.gat_ra[2] = now
                    self.bt_vl.gat("CB3", "gat2")
                self.sl[v if v in self.sl else KXD] += 1
                self.gui_du_lieu()

        b = self.buoc_chup
        if b == "CHO_VAT":
            if self.st == 1 and self.loi == 0 and self.bt_vl.co_vat("CB1"):
                self._doi("DI_THEM")
        elif b == "DI_THEM":
            if now - self.t_buoc >= TG_DI_THEM:
                self._doi("ON_DINH")
        elif b == "ON_DINH":
            if now - self.t_buoc >= TG_ON_DINH:
                self.ma_yc += 1
                self.xong, self.chup = False, 1
                self.t_yc = self.t_cho = self.t_yc_dau = now
                self.vat_o_cb1 = self.bt_vl.co_vat("CB1")
                self.gui_yeu_cau()
                self.gui_du_lieu()
                self._doi("CHO_KQ")
        elif b == "CHO_KQ":
            if self.xong:
                self.chup = 0
                self.gui("event", f"kq|{self.ma_yc}|{self.loai}|{int((now - self.t_yc_dau) * 1000)}|{self.kenh_kq}")
                if self.vat_o_cb1:
                    self.ket_qua_sp[self.vat_o_cb1["id"]] = self.loai
                if not self.hd12.them(self.loai):
                    self.bao_loi(2)
                self.gui_du_lieu()
                self._doi("RA_CB1")
            elif self.st == 1:
                if now - self.t_yc >= TG_GUI_LAI_YC:
                    self.gui_yeu_cau()
                    self.t_yc = now
                if now - self.t_cho >= TG_CHO_KQ:
                    self.bao_loi(1)
        elif b == "RA_CB1":
            if not self.bt_vl.co_vat("CB1"):
                self._doi("CHO_VAT")

        chay = self.st == 1 and self.loi == 0 and self.buoc_chup not in ("ON_DINH", "CHO_KQ")
        self.bang_tai(chay)

    def _doi(self, b):
        self.buoc_chup, self.t_buoc = b, self.now


# ---------------------------------------------------------------- tự kiểm tra
def self_test(n, seed):
    rng = random.Random(seed)
    bang = BangTaiAo(rng, toc_do=8.0, cach=rng.uniform(1.5, 3.0))
    cho_tra = []                       # (thời điểm trả, mã, loại)
    so_su_kien = {"capture": 0, "het_gio": 0, "max_tren_bt": 0}

    def may_tinh_mat_ket_noi():
        return t % 180 >= 165          # mỗi 3 phút có 15 s máy tính không trả lời (thử hết giờ chờ)

    def gui(name, text):
        if name == "capture":
            so_su_kien["capture"] += 1
            if esp.vat_o_cb1 is None or may_tinh_mat_ket_noi() or any(m == int(text) for _, m, _ in cho_tra):
                return
            r = rng.random()
            if r < 0.03:
                return                 # máy tính "treo": không trả, ESP32 phải gửi lại / báo lỗi
            loai = KXD if r < 0.08 else esp.vat_o_cb1["mau"]
            cho_tra.append((t + rng.uniform(0.15, 0.8), int(text), loai))
        elif name == "event" and text.startswith("loi|1|"):
            so_su_kien["het_gio"] += 1

    esp = Esp32Ao(bang, gui)
    t, dt = 0.0, 0.01
    esp.xu_ly_lenh("b|1")
    t_loi = None
    while t < n * 60:
        t += dt
        for item in [c for c in cho_tra if c[0] <= t]:
            cho_tra.remove(item)
            esp.xu_ly_lenh(f"f|{item[2]}|{item[1]}", rng.choice("MU"))
        if esp.loi:                    # người vận hành nhấn START sau 2 s
            t_loi = t_loi or t
            if t - t_loi >= 2:
                esp.xu_ly_lenh("b|1")
                t_loi = None
        esp.tick(t)
        bang.buoc(dt, esp.bt_chay, so_toi_da=n)
        so_su_kien["max_tren_bt"] = max(so_su_kien["max_tren_bt"], len(bang.sp))
        if bang._id >= n and not bang.sp:
            break

    # Kiểm tra: mỗi sản phẩm rơi đúng ngăn theo kết quả phân loại nhận được
    mong_doi = {DO: "gat1", LUC: "gat2", LAM: "cuoi", KXD: "cuoi"}
    sai = []
    for ngan, ds in bang.ngan.items():
        for p in ds:
            kq = esp.ket_qua_sp.get(p["id"])
            if kq is None or mong_doi[kq] != ngan:
                sai.append((p["id"], TEN[p["mau"]], None if kq is None else TEN[kq], ngan))
    tong = sum(len(v) for v in bang.ngan.values())
    dem = esp.sl
    print(f"Mô phỏng {t / 60:.1f} phút, {tong}/{n} sản phẩm ra khỏi băng tải")
    print(f"  Ngăn: gạt 1 = {len(bang.ngan['gat1'])}, gạt 2 = {len(bang.ngan['gat2'])}, cuối = {len(bang.ngan['cuoi'])}")
    print(f"  Bộ đếm ESP32: ĐỎ {dem[DO]}, LỤC {dem[LUC]}, LAM {dem[LAM]}, KXĐ {dem[KXD]}")
    print(f"  Yêu cầu chụp đã gửi: {so_su_kien['capture']}, dừng vì hết giờ chờ: {so_su_kien['het_gio']}, "
          f"nhiều nhất {so_su_kien['max_tren_bt']} sản phẩm cùng lúc trên băng tải")
    dem_ok = (dem[DO] == len(bang.ngan["gat1"]) and dem[LUC] == len(bang.ngan["gat2"])
              and dem[LAM] + dem[KXD] == len(bang.ngan["cuoi"]))
    if sai:
        print(f"  SAI NGĂN: {len(sai)} sản phẩm, vd. {sai[:5]}")
    if not dem_ok:
        print("  BỘ ĐẾM KHÔNG KHỚP số sản phẩm trong ngăn")
    ok = not sai and dem_ok and tong == n
    print("KẾT QUẢ:", "ĐẠT" if ok else "KHÔNG ĐẠT")
    return ok


# ---------------------------------------------------------------- chạy qua MQTT
def run_mqtt(args):
    import paho.mqtt.client as mqtt

    topic = args.topic.strip().rstrip("/")
    lenh = queue.Queue()
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"csort-sim-{random.randrange(1 << 24):06x}")
    if cfg.MQTT_USERNAME:
        c.username_pw_set(cfg.MQTT_USERNAME, cfg.MQTT_PASSWORD or None)
    c.will_set(f"{topic}/status", "offline", qos=1, retain=True)

    def on_connect(client, userdata, flags, rc, props):
        if rc.is_failure:
            log.error("Broker từ chối: %s", rc)
            return
        client.subscribe(f"{topic}/cmd", 1)
        client.publish(f"{topic}/status", "online", qos=1, retain=True)
        client.publish(f"{topic}/event", "boot|POWERON")
        log.info("ESP32 ảo đã vào broker %s, topic %s/#", args.broker, topic)

    c.on_connect = on_connect
    c.on_message = lambda cl, u, msg: lenh.put(msg.payload.decode(errors="ignore"))
    c.connect_async(args.broker, args.mqtt_port, keepalive=15)
    c.loop_start()

    rng = random.Random()
    bang = BangTaiAo(rng, toc_do=args.speed, cach=args.interval)

    def gui(name, text):
        c.publish(f"{topic}/{name}", text, qos=1 if name != "state" else 0)
        if name == "event":
            log.info("-> event %s", text)

    esp = Esp32Ao(bang, gui, ma_dau=rng.randrange(100000))
    da_bao = set()
    t0 = time.time()
    last = t0
    try:
        while True:
            now = time.time()
            while not lenh.empty():
                esp.xu_ly_lenh(lenh.get(), "M")
            esp.tick(now - t0)
            bang.buoc(now - last, esp.bt_chay)
            last = now
            for ngan, ds in bang.ngan.items():
                for p in ds:
                    if p["id"] not in da_bao:
                        da_bao.add(p["id"])
                        kq = esp.ket_qua_sp.get(p["id"])
                        log.info("Sản phẩm #%d màu thật %s, kết quả %s -> ngăn %s", p["id"], TEN[p["mau"]],
                                 TEN.get(kq, "?"), ngan)
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    finally:
        c.publish(f"{topic}/status", "offline", qos=1, retain=True).wait_for_publish(2)
        c.disconnect()
        c.loop_stop()


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="Mô phỏng ESP32 + băng tải")
    p.add_argument("--self-test", type=int, metavar="N", help="tự kiểm tra thuật toán với N sản phẩm (không cần MQTT)")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--broker", default=cfg.MQTT_BROKER)
    p.add_argument("--mqtt-port", type=int, default=cfg.MQTT_PORT)
    p.add_argument("--topic", default="csort/sim", help="nên khác topic của ESP32 thật")
    p.add_argument("--interval", type=float, default=4.0, help="giây giữa 2 sản phẩm")
    p.add_argument("--speed", type=float, default=8.0, help="tốc độ băng tải ảo (cm/s)")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s", datefmt="%H:%M:%S")
    if args.self_test:
        ok = True
        for seed in range(args.seed, args.seed + 5):
            print(f"--- seed {seed}")
            ok = self_test(args.self_test, seed) and ok
        sys.exit(0 if ok else 1)
    run_mqtt(args)


if __name__ == "__main__":
    main()
