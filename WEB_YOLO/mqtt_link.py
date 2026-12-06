"""
Kênh MQTT (WiFi) nối máy tính với ESP32. Đây là kênh chính; esp32_link.py ghép
kênh này với kênh UART dự phòng (uart_link.py).

Tiền tố topic <p> = MQTT_TOPIC trong config.py (phải trùng với ESP32):
    <p>/state    ESP32 -> PC  trạng thái mỗi 500 ms (xem esp32_link.py)
    <p>/capture  ESP32 -> PC  mã yêu cầu chụp ảnh (sản phẩm đã tới CB1), gửi lại mỗi 2 s
    <p>/status   ESP32 -> PC  "online" / "offline" (retained, LWT của broker)
    <p>/event    ESP32 -> PC  "reset", "boot|<lý do>", "kq|...", "loi|..."
    <p>/cmd      PC -> ESP32  "<lệnh>|<giá trị>[|<mã yêu cầu>]"
"""
import logging
import uuid

import paho.mqtt.client as mqtt

log = logging.getLogger("mqtt")

TOPICS = ("state", "capture", "status", "event")


class MqttTransport:
    name = "mqtt"

    def __init__(self, host, port, topic, on_message, username="", password=""):
        """on_message(kênh, tên, nội dung) được gọi từ luồng nền của paho.
        username/password: tài khoản broker, để trống nếu broker không yêu cầu."""
        self.host = host
        self.port = port
        self.topic = topic.strip().rstrip("/")
        self.on_message = on_message
        self.label = "MQTT"
        self.error = "đang kết nối broker"
        self.ok = False                    # đã vào broker

        self._c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                              client_id=f"csort-pc-{uuid.uuid4().hex[:8]}")
        self._c.on_connect = self._on_connect
        self._c.on_connect_fail = self._on_connect_fail
        self._c.on_disconnect = self._on_disconnect
        self._c.on_message = self._on_message
        self._c.reconnect_delay_set(1, 10)
        if username:
            self._c.username_pw_set(username, password or None)
        self._c.connect_async(host, port, keepalive=15)
        self._c.loop_start()               # luồng nền, tự kết nối lại khi mất mạng

    def _t(self, name):
        return f"{self.topic}/{name}"

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.error = f"broker từ chối: {reason_code}"
            if reason_code in ("Bad user name or password", "Not authorized"):
                self.error = "sai tài khoản MQTT (MQTT_USERNAME / MQTT_PASSWORD)"
            log.warning("MQTT broker %s từ chối kết nối: %s", self.host, reason_code)
            return
        self.ok = True
        self.error = ""
        client.subscribe([(self._t("state"), 0), (self._t("capture"), 1),
                          (self._t("status"), 1), (self._t("event"), 1)])
        log.info("Đã kết nối MQTT broker %s:%d, topic %s/#", self.host, self.port, self.topic)

    def _on_connect_fail(self, client, userdata):
        self.error = "không vào được broker"
        log.warning("Không kết nối được MQTT broker %s:%d. Sẽ tự thử lại.", self.host, self.port)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        if self.ok:
            log.warning("Mất kết nối MQTT broker (%s)", reason_code)
        self.ok = False
        self.error = "mất kết nối broker"

    def _on_message(self, client, userdata, msg):
        name = msg.topic[len(self.topic) + 1:]
        if name in TOPICS:
            text = msg.payload.decode("utf-8", errors="ignore").strip()
            self.on_message(self.name, name, text)

    def send(self, payload):
        if not self.ok:
            return False
        info = self._c.publish(self._t("cmd"), payload, qos=1)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def close(self):
        self.ok = False                    # tắt chủ động, không cảnh báo mất kết nối
        try:
            self._c.disconnect()
        finally:
            self._c.loop_stop()
