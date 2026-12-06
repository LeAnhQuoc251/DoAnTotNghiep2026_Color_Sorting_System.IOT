"""
Giúp ESP32 tự tìm broker MQTT trong mạng LAN (ô MQTT broker trên ESP32 đặt là "auto").

ESP32 gửi gói UDP broadcast "CSORT?|<topic>" tới cổng DISCOVERY_PORT. Máy tính này trả
lời "CSORT!|<cổng MQTT>" nếu topic trùng; ESP32 lấy địa chỉ IP người gửi làm broker.
Nhờ vậy đổi mạng WiFi (laptop đổi IP) không cần cài đặt lại ESP32.

Chỉ bật khi broker chạy trên chính máy này (MQTT_BROKER = localhost / IP của máy).
"""
import logging
import socket
import threading

log = logging.getLogger("tim_broker")

LOCAL_NAMES = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def la_broker_noi_bo(host):
    """Broker có chạy trên chính máy này không."""
    if host is None:
        return False
    h = host.strip().lower()
    if h in LOCAL_NAMES or h == socket.gethostname().lower():
        return True
    try:
        mine = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
        return socket.gethostbyname(h) in mine
    except OSError:
        return False


class TimBroker:
    def __init__(self, port, topic, mqtt_port):
        self.topic = topic.strip().rstrip("/")
        self.reply = f"CSORT!|{mqtt_port}".encode()
        self._running = True
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("0.0.0.0", port))
        self._sock.settimeout(1.0)
        self._last = None
        threading.Thread(target=self._loop, daemon=True, name="tim_broker").start()
        log.info("Trả lời ESP32 tìm broker trên cổng UDP %d", port)

    def _loop(self):
        while self._running:
            try:
                data, addr = self._sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                if self._running:
                    log.exception("Lỗi cổng tìm broker")
                return
            text = data.decode("utf-8", errors="ignore").strip()
            if not text.startswith("CSORT?|"):
                continue
            if text[7:].strip().rstrip("/") != self.topic:
                continue                    # ESP32 của hệ thống khác (topic khác)
            try:
                self._sock.sendto(self.reply, addr)
            except OSError:
                continue
            if addr[0] != self._last:       # chỉ ghi log khi ESP32 mới / đổi IP
                self._last = addr[0]
                log.info("ESP32 %s tìm broker, đã trả lời", addr[0])

    def close(self):
        self._running = False
        try:
            self._sock.close()
        except OSError:
            pass
