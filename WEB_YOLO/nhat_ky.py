"""
Nhật ký phiên chạy: ghi kết quả phân loại và sự kiện ra file CSV, lưu ảnh chụp,
tính số liệu thống kê cho web. Không dùng cơ sở dữ liệu.

Mỗi lần chạy app.py tạo thư mục logs/<YYYYmmdd_HHMMSS>/:
    ket_qua.csv   mỗi lần phân loại một dòng
    su_kien.csv   chuyển kênh, ESP32 khởi động lại, lỗi...
    anh/          ảnh chụp lúc phân loại, tên <id>_<màu>.jpg

CSV ghi bằng UTF-8 có BOM để Excel hiển thị đúng tiếng Việt.
ket_qua.csv được ghi lại toàn bộ khi một dòng thay đổi (nhận được thời gian phản hồi từ
ESP32, người vận hành đánh dấu kết quả sai); mỗi phiên vài nghìn dòng nên vẫn rất nhanh.
"""
import csv
import logging
import os
import statistics
import threading
import time
from datetime import datetime

log = logging.getLogger("nhat_ky")

RESULT_FIELDS = [
    ("id", "id"),
    ("ngay_gio", "datetime"),
    ("nguon", "source"),           # ESP32 / Thử
    ("ma_yeu_cau", "req_id"),
    ("mau", "color_name"),
    ("ma_loai", "loai"),
    ("do_tin_cay", "conf"),
    ("phuong_phap", "method"),
    ("so_khung", "frames"),
    ("xu_ly_ms", "ms"),             # thời gian máy tính phân loại
    ("gui_esp32", "sent"),
    ("phan_hoi_ms", "rtt_ms"),      # ESP32 đo: từ lúc gửi yêu cầu tới lúc nhận kết quả
    ("kenh_nhan_kq", "via"),        # kênh mang kết quả tới ESP32: mqtt / uart
    ("danh_dau_sai", "wrong"),
    ("anh", "image"),
]
EVENT_FIELDS = ["ngay_gio", "loai", "chi_tiet"]

THROUGHPUT_MINUTES = 15            # biểu đồ năng suất: số phút gần nhất


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    return v


def _pct(values, q):
    if not values:
        return None
    s = sorted(values)
    k = min(len(s) - 1, max(0, round(q / 100 * (len(s) - 1))))
    return s[k]


class NhatKy:
    def __init__(self, root, save_images=True):
        self.session = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.dir = os.path.join(root, self.session)
        self.img_dir = os.path.join(self.dir, "anh")
        self.result_path = os.path.join(self.dir, "ket_qua.csv")
        self.event_path = os.path.join(self.dir, "su_kien.csv")
        self.save_images = save_images
        self.started = time.time()
        self.records = []              # mọi kết quả trong phiên (dict)
        self._by_id = {}
        self._lock = threading.Lock()
        self.ok = True
        try:
            os.makedirs(self.img_dir if save_images else self.dir, exist_ok=True)
            with open(self.event_path, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f).writerow(EVENT_FIELDS)
            self._write_results()
            log.info("Nhật ký phiên chạy: %s", self.dir)
        except OSError as e:
            self.ok = False
            log.error("Không tạo được thư mục nhật ký %s: %s (vẫn chạy, không ghi file)", self.dir, e)

    # ------------------------------------------------------------ ghi file
    def _write_results(self):
        tmp = self.result_path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow([h for h, _ in RESULT_FIELDS])
            for r in self.records:
                w.writerow([_cell(r.get(k)) for _, k in RESULT_FIELDS])
        for _ in range(5):             # Excel đang mở file thì Windows không cho thay: thử lại
            try:
                os.replace(tmp, self.result_path)
                return
            except PermissionError:
                time.sleep(0.2)
        log.warning("Không ghi được %s (file đang mở trong Excel?)", self.result_path)

    def _save(self):
        if not self.ok:
            return
        try:
            self._write_results()
        except OSError as e:
            log.warning("Lỗi ghi nhật ký: %s", e)

    # ------------------------------------------------------------ dùng ngoài
    def add_result(self, res, req_id, jpeg=None):
        """res: dict kết quả từ app.run_classification (đã có id, color_name, conf...)."""
        rec = {
            "id": res["id"],
            "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "t": time.time(),
            "source": "Thử" if res.get("test") else "ESP32",
            "req_id": req_id,
            "color_name": res["color_name"],
            "color": res["color"],
            "loai": res["loai"],
            "conf": res.get("conf"),
            "method": res.get("method"),
            "frames": res.get("frames"),
            "ms": res.get("ms"),
            "sent": res.get("sent"),
            "rtt_ms": None,
            "via": None,
            "wrong": False,
            "image": None,
        }
        if self.ok and self.save_images and jpeg:
            name = f'{rec["id"]:05d}_{rec["color"]}.jpg'
            try:
                with open(os.path.join(self.img_dir, name), "wb") as f:
                    f.write(jpeg)
                rec["image"] = f"anh/{name}"
            except OSError as e:
                log.warning("Không lưu được ảnh: %s", e)
        with self._lock:
            self.records.append(rec)
            self._by_id[rec["id"]] = rec
            self._save()
        return rec

    def set_rtt(self, req_id, rtt_ms, via):
        """ESP32 báo đã nhận kết quả của yêu cầu req_id sau rtt_ms (qua kênh via)."""
        with self._lock:
            rec = next((r for r in reversed(self.records)
                        if r["req_id"] == req_id and r["source"] == "ESP32"), None)
            if rec is None or rec["rtt_ms"] is not None:
                return None
            rec["rtt_ms"], rec["via"] = rtt_ms, via
            self._save()
            return rec

    def toggle_wrong(self, rid):
        with self._lock:
            rec = self._by_id.get(rid)
            if rec is None:
                return None
            rec["wrong"] = not rec["wrong"]
            self._save()
            return rec["wrong"]

    def is_wrong(self, rid):
        rec = self._by_id.get(rid)
        return bool(rec and rec["wrong"])

    def event(self, kind, detail=""):
        if not self.ok:
            return
        with self._lock:
            try:
                with open(self.event_path, "a", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), kind, detail])
            except OSError as e:
                log.warning("Lỗi ghi sự kiện: %s", e)

    # ------------------------------------------------------------ thống kê
    def stats(self):
        """Số liệu phiên chạy cho web (chỉ tính kết quả do ESP32 yêu cầu, không tính nhận diện thử)."""
        now = time.time()
        with self._lock:
            recs = [r for r in self.records if r["source"] == "ESP32"]
        by_color = {}
        for r in recs:
            by_color[r["color"]] = by_color.get(r["color"], 0) + 1
        confs = [r["conf"] for r in recs if r["conf"] is not None]
        ms = [r["ms"] for r in recs if r["ms"] is not None]
        rtts = [r["rtt_ms"] for r in recs if r["rtt_ms"] is not None]
        wrong = sum(1 for r in recs if r["wrong"])

        # Năng suất: số sản phẩm mỗi phút trong THROUGHPUT_MINUTES phút gần nhất
        minute_now = int(now // 60)
        bins = [0] * THROUGHPUT_MINUTES
        for r in recs:
            k = minute_now - int(r["t"] // 60)
            if 0 <= k < THROUGHPUT_MINUTES:
                bins[THROUGHPUT_MINUTES - 1 - k] += 1
        labels = [time.strftime("%H:%M", time.localtime((minute_now - THROUGHPUT_MINUTES + 1 + i) * 60))
                  for i in range(THROUGHPUT_MINUTES)]
        # Năng suất trung bình (sản phẩm/phút) = số khoảng giữa các sản phẩm ÷ thời gian từ
        # sản phẩm đầu tới sản phẩm cuối. Cần ít nhất 30 s dữ liệu để con số có ý nghĩa.
        rate = None
        if len(recs) >= 2:
            span = recs[-1]["t"] - recs[0]["t"]
            if span >= 30:
                rate = round((len(recs) - 1) / span * 60, 1)

        def mean(v, nd=0):
            if not v:
                return None
            m = statistics.fmean(v)
            return round(m, nd) if nd else round(m)

        rtt_by = {}
        for r in recs:
            if r["rtt_ms"] is not None and r["via"]:
                rtt_by.setdefault(r["via"], []).append(r["rtt_ms"])
        return {
            "session": self.session,
            "dir": self.dir,
            "uptime_s": int(now - self.started),
            "total": len(recs),
            "by_color": by_color,
            "wrong": wrong,
            "accuracy": round((len(recs) - wrong) / len(recs) * 100, 1) if recs else None,
            "conf_mean": mean(confs, 3),
            "conf_min": round(min(confs), 3) if confs else None,
            "ms_mean": mean(ms),
            "rtt_mean": mean(rtts),
            "rtt_p95": _pct(rtts, 95),
            "rtt_max": max(rtts) if rtts else None,
            "rtt_by_channel": {k: {"n": len(v), "mean": round(statistics.fmean(v))} for k, v in rtt_by.items()},
            "rate_per_min": rate,
            "throughput": {"labels": labels, "values": bins},
        }
