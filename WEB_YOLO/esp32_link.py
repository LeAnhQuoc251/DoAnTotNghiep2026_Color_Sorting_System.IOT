"""
Kết nối máy tính với ESP32 qua 2 kênh chạy song song:
    - MQTT qua WiFi (mqtt_link.py): kênh chính
    - UART qua cáp USB (uart_link.py): kênh dự phòng

ESP32 gửi trạng thái và yêu cầu chụp ra cả 2 kênh. Máy tính nhận từ kênh nào
cũng được; một yêu cầu chụp (cùng mã) chỉ được phân loại 1 lần.

Chế độ kênh (chọn trên web hoặc CHANNEL_MODE trong config.py):
    auto = dùng cả 2 kênh, MQTT ưu tiên, UART dự phòng
    mqtt / uart = chỉ dùng 1 kênh; dữ liệu đến từ kênh kia bị bỏ qua
                  (chỉ dùng để hiển thị kênh đó còn sống hay không)

Gửi lệnh:
    - Lệnh điều khiển (chế độ, START, gạt, băng tải) chỉ gửi qua 1 kênh:
      MQTT nếu ESP32 còn gửi trạng thái qua MQTT trong STALE_AFTER giây gần nhất,
      nếu không thì UART. Gửi trùng qua 2 kênh có thể đến ESP32 lệch thứ tự
      (vd. lệnh đổi chế độ đến sau START sẽ xoá START).
    - Kết quả phân loại gửi qua mọi kênh đang dùng: ESP32 chỉ nhận bản đầu tiên đúng mã.
    - STOP luôn gửi qua mọi kênh còn mở, kể cả kênh không được chọn (an toàn).

Nội dung trạng thái:  mode|st|chup|sl_do|sl_luc|sl_lam|g1|g2|bt|rssi|mat_wifi|sl_kxd|loi|tren_bt
    mode: 0 = AUTO, 1 = MANUAL    st: 0 = chờ, 1 = START, 2 = STOP
    chup = 1: đang chờ kết quả phân loại     g1|g2|bt: gạt 1, gạt 2, băng tải
    rssi: độ mạnh WiFi của ESP32 (dBm, 0 = chưa có WiFi)   mat_wifi: số lần mất WiFi từ lúc khởi động
    sl_kxd: số sản phẩm KHÔNG XÁC ĐỊNH    tren_bt: số sản phẩm đã phân loại đang trên băng tải
    loi: 0 = không lỗi, 1 = hết giờ chờ kết quả phân loại, 2 = hàng đợi đầy (ESP32 đã dừng băng tải)
Sự kiện:
    "reset"                        ESP32 sắp khởi động lại
    "boot|<lý do>"                 vừa khởi động: POWERON, SW, BROWNOUT, PANIC, WDT...
    "kq|<mã>|<loại>|<ms>|<kênh>"   ESP32 đã nhận kết quả: ms = từ lúc gửi yêu cầu đầu tiên tới lúc
                                   nhận kết quả (đo trên ESP32), kênh = M (MQTT) / U (UART)
    "loi|<mã lỗi>|<mã yêu cầu>"    ESP32 dừng băng tải vì lỗi
Lệnh:  <lệnh>|<giá trị>[|<mã yêu cầu>]
    a = chế độ, b = start(1)/stop(2), c = gạt 1, d = gạt 2, e = băng tải,
    f = kết quả phân loại (1 = ĐỎ, 2 = LỤC, 0 = LAM, 3 = KHÔNG XÁC ĐỊNH) kèm mã yêu cầu,
    g = 1: xoá bộ đếm
"""
import logging
import threading
import time

from mqtt_link import MqttTransport
from uart_link import UartTransport

log = logging.getLogger("esp32")

STALE_AFTER = 5.0    # giây không nhận được trạng thái trên một kênh thì coi kênh đó mất ESP32
EVENT_DEDUP = 5.0    # giây: cùng một sự kiện đến qua cả 2 kênh chỉ xử lý 1 lần

# Lý do khởi động bất thường của ESP32 (các lý do khác: cấp nguồn, nút reset, lưu cài đặt)
ABNORMAL_BOOT = {"BROWNOUT": "sụt áp nguồn", "PANIC": "lỗi chương trình", "WDT": "treo (watchdog)"}

ERRORS = {1: "máy tính không trả kết quả phân loại kịp", 2: "quá nhiều sản phẩm trên băng tải"}
KENH = {"M": "mqtt", "U": "uart"}


class ESP32Link:
    def __init__(self, mqtt_host, mqtt_port, topic, serial_port=None, baud=115200,
                 on_capture=None, channel_mode="auto", mqtt_username="", mqtt_password="",
                 on_event=None):
        """
        mqtt_host / serial_port = None để tắt kênh tương ứng.
        on_capture(mã yêu cầu): ESP32 yêu cầu phân loại.
        on_event(loại, dữ liệu): sự kiện để ghi nhật ký (kq, loi, boot, reset, kenh, offline).
        """
        self.on_capture = on_capture
        self.on_event = on_event
        self.topic = topic.strip().rstrip("/")

        self.state = {"mode": 0, "st": 0, "chup": 0, "sl_do": 0, "sl_luc": 0, "sl_lam": 0,
                      "sl_kxd": 0, "loi": 0, "tren_bt": 0}
        self.outputs = {"g1": 0, "g2": 0, "bt": 0}
        self.outputs_from_esp = False
        self.wifi = {"rssi": None, "drops": None}   # chẩn đoán WiFi do ESP32 gửi kèm trạng thái
        self.boot = None                  # {"reason", "time"} lần khởi động gần nhất của ESP32
        self._boot_at = 0.0

        self._lock = threading.Lock()      # bảo vệ state/outputs
        self._req_lock = threading.Lock()  # bảo vệ mã yêu cầu chụp ảnh
        self._req_id = None
        self._req_result = None
        self._rx = {"mqtt": 0.0, "uart": 0.0}   # lần cuối nhận trạng thái trên từng kênh
        self._seen = {}                         # sự kiện đã xử lý gần đây -> thời điểm
        self.last_error = None                  # lỗi gần nhất ESP32 báo {"code", "text", "time"}
        self._active_name = None
        self.channel_mode = "auto"

        # Thứ tự trong danh sách = thứ tự ưu tiên khi gửi lệnh
        self.channels = []
        if mqtt_host:
            self.channels.append(MqttTransport(mqtt_host, mqtt_port, self.topic, self._on_message,
                                               mqtt_username, mqtt_password))
        if serial_port:
            self.channels.append(UartTransport(serial_port, baud, self._on_message))

        if channel_mode != "auto":
            ok, error = self.set_channel_mode(channel_mode, require_alive=False)
            if not ok:
                log.warning("CHANNEL_MODE = %r không dùng được (%s), dùng chế độ tự động",
                            channel_mode, error)

    # ------------------------------------------------------------ chọn kênh
    @property
    def channel_modes(self):
        return ["auto"] + [ch.name for ch in self.channels]

    def _channel(self, name):
        return next((ch for ch in self.channels if ch.name == name), None)

    def _usable(self, name):
        """Kênh được phép dùng theo chế độ kênh hiện tại."""
        return self.channel_mode == "auto" or self.channel_mode == name

    def _alive(self, ch):
        return ch.ok and time.time() - self._rx[ch.name] < STALE_AFTER

    def set_channel_mode(self, mode, require_alive=True):
        """Trả về (ok, lỗi). Chỉ cho chọn 1 kênh cố định khi kênh đó đang liên lạc được với ESP32."""
        if mode not in self.channel_modes:
            return False, f"Kênh {mode!r} không có hoặc đã tắt"
        if mode != "auto" and require_alive:
            ch = self._channel(mode)
            if not self._alive(ch):
                why = ch.error if not ch.ok else "chưa nhận được dữ liệu từ ESP32"
                return False, f"{ch.label} chưa liên lạc được với ESP32 ({why})"
        if mode != self.channel_mode:
            self.channel_mode = mode
            label = "tự động (MQTT ưu tiên, UART dự phòng)" if mode == "auto" else \
                f"chỉ dùng {self._channel(mode).label}"
            log.info("Chế độ kênh: %s", label)
        return True, None

    def _active(self):
        """Kênh dùng để gửi lệnh: kênh ưu tiên nhất (trong các kênh được dùng) mà ESP32 còn gửi trạng thái."""
        active = next((ch for ch in self.channels if self._usable(ch.name) and self._alive(ch)), None)
        name = active.name if active else None
        if name != self._active_name:
            prev = self._channel(self._active_name)
            self._emit("kenh", {"from": self._active_name, "to": name})
            if active is None:
                log.warning("Mất liên lạc với ESP32 trên %s",
                            "mọi kênh" if self.channel_mode == "auto" else f"kênh {self.channel_mode.upper()}")
            elif active is self.channels[0] or self.channel_mode != "auto":
                log.info("Liên lạc với ESP32 qua %s", active.label)
            elif prev is None:            # lúc khởi động / sau khi mất hết: chưa có kênh nào trước đó
                log.info("Liên lạc với ESP32 qua %s (dự phòng)", active.label)
            else:
                log.warning("Mất %s, chuyển sang kênh dự phòng %s", prev.label, active.label)
            self._active_name = name
        return active

    @property
    def connected(self):
        """Liên lạc được với ESP32 qua kênh đang được chọn."""
        return self._active() is not None

    @property
    def reachable(self):
        """Liên lạc được với ESP32 qua bất kỳ kênh nào (dùng cho nút STOP)."""
        return any(self._alive(ch) for ch in self.channels)

    @property
    def port(self):
        """Chuỗi hiển thị trên web, vd. "MQTT + UART COM8", "UART COM8 (dự phòng)", "UART COM8 (chọn tay)"."""
        usable = [ch for ch in self.channels if self._usable(ch.name)]
        alive = [ch for ch in usable if self._alive(ch)]
        if not alive:
            return " / ".join(ch.label for ch in usable) or "chưa cấu hình kênh"
        text = " + ".join(ch.label for ch in alive)
        if self.channel_mode != "auto":
            text += " (chọn tay)"
        elif alive[0] is not self.channels[0]:
            text += " (dự phòng)"
        return text

    def _error_text(self):
        parts = []
        for ch in self.channels:
            if self._usable(ch.name):
                parts.append(f"{ch.label}: {ch.error if not ch.ok else 'chờ ESP32'}")
        return " · ".join(parts) or "chưa cấu hình kênh"

    # ------------------------------------------------------------ nhận dữ liệu
    def _emit(self, kind, data):
        if self.on_event:
            try:
                self.on_event(kind, data)
            except Exception:
                log.exception("Lỗi khi xử lý sự kiện %s", kind)

    def _first_time(self, text):
        """True nếu sự kiện này chưa đến trong EVENT_DEDUP giây gần nhất (ESP32 gửi qua cả 2 kênh)."""
        now = time.time()
        with self._req_lock:
            for k in [k for k, t in self._seen.items() if now - t > EVENT_DEDUP]:
                del self._seen[k]
            if text in self._seen:
                return False
            self._seen[text] = now
            return True

    def _on_message(self, channel, name, text):
        if name == "state":
            self._handle_state(channel, text)
        elif name == "event" and text.startswith(("kq|", "loi|")):
            if self._first_time(text):
                self._handle_event(channel, text)
        elif name == "event" and text == "reset":
            if self._first_time(text):
                self._emit("reset", {"channel": channel})
            log.warning("ESP32 báo RESET (qua %s), đang khởi động lại", channel.upper())
            for k in self._rx:
                self._rx[k] = 0.0
            with self._lock:
                self.state["chup"] = 0
            with self._req_lock:
                self._req_id = self._req_result = None
        elif name == "event" and text.startswith("boot"):
            self._handle_boot(channel, text.partition("|")[2].strip() or "?")
        elif name == "status" and text != "online":
            log.info("ESP32 báo %s qua %s", text, channel.upper())
            if self._rx[channel]:
                self._emit("offline", {"channel": channel})
            self._rx[channel] = 0.0
        elif not self._usable(channel):
            return                         # kênh không được chọn: bỏ qua yêu cầu chụp, online
        elif name == "capture":
            self._handle_capture(channel, text)
        elif name == "status":
            log.info("ESP32 báo online qua %s", channel.upper())
            # ESP32 vừa khởi động hoặc vừa vào lại broker. Nếu nó đang chờ kết quả
            # thì giữ mã yêu cầu để gửi lại đúng kết quả cũ, không phân loại lại.
            with self._req_lock:
                if not self.state["chup"]:
                    self._req_id = self._req_result = None

    def _handle_state(self, channel, text):
        parts = text.split("|")
        if len(parts) < 6:
            return
        try:
            vals = [int(p) for p in parts]
        except ValueError:
            return
        self._rx[channel] = time.time()    # ghi nhận kênh còn sống, kể cả kênh không được chọn
        if len(vals) >= 11:
            self.wifi = {"rssi": vals[9], "drops": vals[10]}
        if not self._usable(channel):
            return
        mode, st, chup, sl_do, sl_luc, sl_lam = vals[:6]
        with self._lock:
            self.state.update(mode=mode, st=st, chup=chup, sl_do=sl_do, sl_luc=sl_luc, sl_lam=sl_lam)
            if len(vals) >= 14:
                self.state.update(sl_kxd=vals[11], loi=vals[12], tren_bt=vals[13])
            if len(vals) >= 9:
                self.outputs.update(g1=vals[6], g2=vals[7], bt=vals[8])
                self.outputs_from_esp = True

    def _handle_event(self, channel, text):
        parts = text.split("|")
        try:
            if parts[0] == "kq" and len(parts) >= 5:
                data = {"req_id": int(parts[1]), "loai": int(parts[2]), "rtt_ms": int(parts[3]),
                        "via": KENH.get(parts[4], parts[4]), "channel": channel}
                self._emit("kq", data)
            elif parts[0] == "loi" and len(parts) >= 3:
                code, rid = int(parts[1]), int(parts[2])
                text_vi = ERRORS.get(code, f"lỗi {code}")
                self.last_error = {"code": code, "text": text_vi, "time": time.strftime("%H:%M:%S")}
                log.warning("ESP32 DỪNG BĂNG TẢI: %s (yêu cầu #%d). Nhấn START để chạy tiếp.", text_vi, rid)
                self._emit("loi", {"code": code, "text": text_vi, "req_id": rid, "channel": channel})
        except ValueError:
            log.warning("Sự kiện không hợp lệ từ ESP32: %r", text)

    def _handle_boot(self, channel, reason):
        """ESP32 vừa khởi động (báo qua UART ngay, qua MQTT khi vào được broker)."""
        with self._req_lock:
            self._req_id = self._req_result = None
        now = time.time()
        if now - self._boot_at < 60 and self.boot and self.boot["reason"] == reason:
            return                         # cùng một lần khởi động, báo lần 2 qua kênh kia
        self._boot_at = now
        self.boot = {"reason": reason, "time": time.strftime("%H:%M:%S")}
        self.last_error = None
        self._emit("boot", {"reason": reason, "abnormal": ABNORMAL_BOOT.get(reason), "channel": channel})
        if reason in ABNORMAL_BOOT:
            log.warning("ESP32 vừa khởi động lại do %s (%s), qua %s",
                        ABNORMAL_BOOT[reason], reason, channel.upper())
        else:
            log.info("ESP32 vừa khởi động (lý do %s, qua %s)", reason, channel.upper())

    def _handle_capture(self, channel, text):
        try:
            rid = int(text)
        except ValueError:
            return
        with self._req_lock:
            repeat = rid == self._req_id
            result = self._req_result
            if not repeat:
                self._req_id, self._req_result = rid, None
        if not repeat:
            log.info("ESP32 yêu cầu chụp ảnh phân loại (#%d, qua %s)", rid, channel.upper())
            if self.on_capture:
                self.on_capture(rid)
        elif result is not None:
            log.info("ESP32 gửi lại yêu cầu #%d (qua %s), gửi lại kết quả", rid, channel.upper())
            self.send("f", result, rid, to="usable")
        # Cùng mã đến từ kênh thứ 2, hoặc đang phân loại yêu cầu này: bỏ qua,
        # kết quả sẽ được gửi khi phân loại xong.

    # -------------------------------------------------------------- gửi lệnh
    def send(self, key, value, req_id=None, to="active"):
        """
        to="active": 1 kênh (kênh đang dùng, nếu gửi không được mới thử kênh khác được dùng)
        to="usable": mọi kênh được dùng theo chế độ kênh
        to="all"   : mọi kênh đang mở, bỏ qua chế độ kênh (chỉ dùng cho STOP)
        """
        payload = f"{key}|{value}" if req_id is None else f"{key}|{value}|{req_id}"
        if to in ("usable", "all"):
            ok = False
            for ch in self.channels:
                if ch.ok and (to == "all" or self._usable(ch.name)):
                    ok = ch.send(payload) or ok
            return ok
        active = self._active()
        usable = [ch for ch in self.channels if self._usable(ch.name)]
        cands = [active] if active else []
        cands += [ch for ch in usable if ch is not active and self._alive(ch)]
        if not cands:
            cands = [ch for ch in usable if ch.ok]
        for ch in cands:
            if ch.send(payload):
                return True
        return False

    def toggle_mode(self):
        new = 0 if self.state["mode"] == 1 else 1
        ok = self.send("a", new)
        if ok:
            with self._lock:      # ESP32 reset st, gạt, băng tải khi đổi chế độ
                self.state.update(mode=new, st=0)
                self.outputs.update(g1=0, g2=0, bt=0)
        return ok

    def start(self):
        ok = self.send("b", 1)
        if ok:
            with self._lock:
                self.state.update(st=1, loi=0)
            self.last_error = None
        return ok

    def stop(self):
        ok = self.send("b", 2, to="all")
        if ok:
            with self._lock:
                self.state["st"] = 2
        return ok

    def toggle_output(self, name):
        key = {"g1": "c", "g2": "d", "bt": "e"}[name]
        new = 0 if self.outputs[name] == 1 else 1
        ok = self.send(key, new)
        if ok:
            with self._lock:
                self.outputs[name] = new
        return ok

    def reset_counts(self):
        ok = self.send("g", 1)
        if ok:
            with self._lock:
                self.state.update(sl_do=0, sl_luc=0, sl_lam=0, sl_kxd=0)
        return ok

    def send_result(self, loai, req_id):
        with self._req_lock:
            if req_id == self._req_id:
                self._req_result = loai      # để gửi lại nếu ESP32 hỏi lại
        return self.send("f", loai, req_id, to="usable")

    def snapshot(self):
        active = self._active()
        port = self.port
        error = "" if active else self._error_text()
        last = max(self._rx.values())
        with self._lock:
            return {
                "connected": active is not None,
                "reachable": self.reachable,
                "port": port,
                "error": error,
                "channel": active.name if active else None,
                "channel_mode": self.channel_mode,
                "channels": [{"name": ch.name, "label": ch.label, "ok": ch.ok,
                              "alive": self._alive(ch), "error": ch.error} for ch in self.channels],
                "topic": self.topic,
                "wifi": dict(self.wifi),
                "boot": dict(self.boot, abnormal=ABNORMAL_BOOT.get(self.boot["reason"]))
                        if self.boot else None,
                "last_rx_ago": round(time.time() - last, 1) if last else None,
                "last_error": dict(self.last_error) if self.last_error else None,
                **self.state,
                "outputs": dict(self.outputs),
                "outputs_from_esp": self.outputs_from_esp,
            }

    def close(self):
        for ch in self.channels:
            try:
                ch.close()
            except Exception:
                log.exception("Lỗi khi đóng kênh %s", ch.name)
