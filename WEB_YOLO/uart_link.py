"""
Kênh UART (cáp USB) nối máy tính với ESP32, dùng làm dự phòng cho kênh MQTT.

ESP32 -> PC, mỗi dòng:  <tên>|<nội dung>   (cùng nội dung với topic MQTT cùng tên)
    state|<trạng thái>          capture|<mã yêu cầu>        status|online
    event|reset, event|boot|<lý do>, event|kq|..., event|loi|...   (xem esp32_link.py)
    Dòng bắt đầu bằng '#' là log gỡ lỗi của ESP32, chỉ ghi ra log.
PC -> ESP32, mỗi dòng:  <lệnh>|<giá trị>[|<mã yêu cầu>]   (giống payload <p>/cmd)
"""
import logging
import threading
import time

import serial
from serial.tools import list_ports

log = logging.getLogger("uart")

NAMES = ("state", "capture", "status", "event")
_USB_UART_KEYWORDS = ("cp210", "ch340", "ch910", "ft232", "usb serial", "usb-serial", "uart")


class UartTransport:
    name = "uart"

    def __init__(self, port, baud, on_message):
        """
        port: "COM8", "auto" (tự dò cổng USB-UART) hoặc URL của pyserial (vd. "loop://").
        on_message(kênh, tên, nội dung) được gọi từ luồng đọc cổng COM.
        """
        self.port_cfg = port
        self.baud = baud
        self.on_message = on_message
        self.port = None
        self.error = "đang mở cổng"
        self._ser = None
        self._wlock = threading.Lock()
        self._running = True
        threading.Thread(target=self._loop, daemon=True, name="uart").start()

    @property
    def ok(self):
        """Cổng COM đang mở."""
        return self._ser is not None

    @property
    def label(self):
        return f"UART {self.port or self.port_cfg}"

    # ------------------------------------------------------------ kết nối
    def _resolve_port(self):
        if str(self.port_cfg).lower() != "auto":
            return self.port_cfg
        for p in list_ports.comports():
            text = f"{p.description} {p.hwid}".lower()
            if any(k in text for k in _USB_UART_KEYWORDS):
                return p.device
        return None

    def _open(self, port):
        # Không bật DTR/RTS khi mở cổng: trên ESP32 DevKit hai chân này nối mạch
        # tự reset (EN/IO0), bật lên sẽ làm ESP32 khởi động lại hoặc vào chế độ nạp.
        ser = serial.serial_for_url(port, self.baud, timeout=0.1, do_not_open=True)
        ser.dtr = False
        ser.rts = False
        ser.open()
        ser.reset_input_buffer()
        return ser

    def _close(self, reason=None):
        with self._wlock:
            ser, self._ser = self._ser, None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
            if reason:
                self.error = reason
                log.warning("Mất cổng %s: %s", self.port, reason)

    def _loop(self):
        buf = b""
        warned = False
        while self._running:
            if self._ser is None:
                port = self._resolve_port()
                try:
                    if not port:
                        raise serial.SerialException("không tìm thấy cổng USB-UART")
                    ser = self._open(port)
                    self.port, self.error, buf, warned = port, "", b"", False
                    with self._wlock:
                        self._ser = ser
                    log.info("Đã mở cổng %s @ %d baud (kênh dự phòng)", port, self.baud)
                except (serial.SerialException, ValueError, OSError) as e:
                    self.port = port
                    self.error = "không mở được cổng" if port else "không tìm thấy cổng"
                    if not warned:
                        log.warning("Chưa mở được cổng UART %s: %s. Sẽ tự thử lại.", port, e)
                        warned = True
                    time.sleep(2)
                    continue
            try:
                data = self._ser.read(self._ser.in_waiting or 1)
            except (serial.SerialException, OSError, AttributeError, TypeError):
                self._close("đã rút cáp hoặc cổng bị lỗi")
                continue
            if not data:
                continue
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self._handle_line(line)
            if len(buf) > 512:            # rác (vd. log khởi động của ESP32)
                buf = b""

    def _handle_line(self, raw):
        text = raw.decode("utf-8", errors="ignore").strip()
        if not text:
            return
        if text.startswith("#"):
            msg = text[1:].strip()
            # "MAT KET NOI" (mất WiFi / broker) in dạng cảnh báo cho dễ thấy trong cửa sổ run.bat
            log.log(logging.WARNING if "MAT " in msg.upper() else logging.INFO, "ESP32: %s", msg)
            return
        name, sep, rest = text.partition("|")
        if sep and name in NAMES:
            self.on_message(self.name, name, rest.strip())

    # -------------------------------------------------------------- gửi lệnh
    def send(self, payload):
        msg = f"{payload}\n".encode()
        with self._wlock:
            ser = self._ser
            if ser is None:
                return False
            try:
                ser.write(msg)
                ser.flush()
            except (serial.SerialException, OSError):
                ok = False
            else:
                ok = True
        if not ok:
            self._close("gửi dữ liệu thất bại")
        return ok

    def close(self):
        self._running = False
        self._close()
