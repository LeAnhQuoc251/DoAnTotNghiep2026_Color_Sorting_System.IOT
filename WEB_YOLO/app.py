"""
HỆ THỐNG PHÂN LOẠI SẢN PHẨM THEO MÀU SẮC – YOLO11 + ESP32 + WEB

Chạy:  py -3.12 app.py            (hoặc nhấp đúp run.bat)
Mở:    http://localhost:5000      (máy khác trong LAN: http://<IP-máy-này>:5000)

Tuỳ chọn:  --broker 192.168.1.10   --topic csort/abc   --serial-port COM8   --camera 1   --web-port 8080
           --channel auto | mqtt | uart   (kênh truyền lúc khởi động, đổi được trên web)
           (--broker none / --serial-port none để tắt hẳn kênh MQTT / UART)

ESP32 kết nối qua 2 kênh song song (xem esp32_link.py): WiFi + MQTT là kênh chính,
UART qua cáp USB là kênh dự phòng.

Mỗi lần chạy ghi nhật ký vào logs/<ngày_giờ>/ (xem nhat_ky.py).
"""
import argparse
import functools
import hmac
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime

from flask import Flask, Response, jsonify, request, send_from_directory

import config as cfg
from esp32_link import ESP32Link
from nhat_ky import NhatKy
from tim_broker import TimBroker, la_broker_noi_bo
from vision import Vision

STATIC_DIR = os.path.join(cfg.BASE_DIR, "static")
app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="/static")
log = logging.getLogger("app")

vision: Vision = None
esp: ESP32Link = None
nk: NhatKy = None

history = deque(maxlen=cfg.HISTORY_SIZE)   # bảng lịch sử trên web; toàn bộ phiên nằm trong nhật ký CSV
last_result = None
_seq = 0
_classify_lock = threading.Lock()
_busy = False


# ------------------------------------------------------------------ phân loại
def run_classification(send_to_esp, req_id=None):
    """
    send_to_esp=True : ESP32 yêu cầu -> luôn chờ tới lượt (không được bỏ qua,
                       nếu không ESP32 sẽ treo chờ kết quả).
    send_to_esp=False: nút "Nhận diện thử" trên web -> bỏ qua nếu đang bận.
    """
    global last_result, _seq, _busy
    if not _classify_lock.acquire(blocking=send_to_esp):
        return None
    _busy = True
    try:
        t0 = time.time()
        res = vision.classify()
        ms = int((time.time() - t0) * 1000)        # thời gian phân loại trên máy tính
        sent = esp.send_result(res["loai"], req_id) if send_to_esp else False
        info = cfg.LOAI_INFO[res["loai"]]
        _seq += 1
        res.update(
            id=_seq,
            time=datetime.now().strftime("%H:%M:%S"),
            color=info["key"], color_name=info["name"], hex=info["hex"],
            test=not send_to_esp, sent=sent, ms=ms, req_id=req_id,
        )
        nk.add_result(res, req_id, vision.snapshot_jpeg)
        last_result = res
        history.appendleft(res)
        log.info("Kết quả #%d: %s (%s, conf=%s)%s", _seq, info["name"], res["method"],
                 res["conf"], " -> đã gửi ESP32" if sent else "")
        return res
    finally:
        _busy = False
        _classify_lock.release()


def on_capture_request(req_id):
    threading.Thread(target=run_classification, args=(True, req_id), daemon=True).start()


def on_esp_event(kind, data):
    """Sự kiện từ ESP32 / kênh truyền: ghi nhật ký."""
    if kind == "kq":
        nk.set_rtt(data["req_id"], data["rtt_ms"], data["via"])
        return                             # đã nằm trong ket_qua.csv, không ghi su_kien.csv
    if kind == "kenh":
        name = {"mqtt": "MQTT", "uart": "UART", None: "không có"}
        detail = f'{name.get(data["from"], data["from"])} -> {name.get(data["to"], data["to"])}'
    elif kind == "loi":
        detail = f'{data["text"]} (yêu cầu #{data["req_id"]}, mã lỗi {data["code"]})'
    elif kind == "boot":
        detail = data["reason"] + (f' ({data["abnormal"]})' if data["abnormal"] else "")
    else:
        detail = f'qua {data.get("channel", "").upper()}'
    nk.event(kind, detail)


# ------------------------------------------------------------------ mã PIN
def require_pin(f):
    """Các lệnh điều khiển cần mã PIN nếu đặt WEB_PIN trong config.py (gửi trong header X-PIN)."""
    @functools.wraps(f)
    def wrapper(*a, **kw):
        if cfg.WEB_PIN and not hmac.compare_digest(request.headers.get("X-PIN", ""), cfg.WEB_PIN):
            return jsonify(ok=False, error="Cần mã PIN", need_pin=True), 401
        return f(*a, **kw)
    return wrapper


# ---------------------------------------------------------------------- routes
@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/video_feed")
def video_feed():
    def gen():
        last = -1
        delay = 1.0 / cfg.STREAM_FPS
        while True:
            last, jpg = vision.wait_jpeg(last)
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
            time.sleep(delay)

    return Response(gen(), mimetype="multipart/x-mixed-replace; boundary=frame",
                    headers={"Cache-Control": "no-store"})


@app.route("/snapshot.jpg")
def snapshot():
    if not vision.snapshot_jpeg:
        return Response(status=204)
    return Response(vision.snapshot_jpeg, mimetype="image/jpeg",
                    headers={"Cache-Control": "no-store"})


@app.route("/api/status")
def api_status():
    return jsonify(
        esp=esp.snapshot(),
        camera={"ok": vision.camera_ok, "fps": round(vision.fps, 1), "source": str(vision.source)},
        model={"names": vision.names, "conf": cfg.CONF_THRESHOLD},
        busy=_busy,
        last=last_result,
        history=[dict(r, wrong=nk.is_wrong(r["id"])) for r in list(history)],
        server_time=datetime.now().strftime("%H:%M:%S"),
        pin_required=bool(cfg.WEB_PIN),
    )


@app.route("/api/stats")
def api_stats():
    return jsonify(nk.stats())


@app.route("/api/log/<name>")
def api_log(name):
    """Tải file nhật ký của phiên đang chạy."""
    if name not in ("ket_qua.csv", "su_kien.csv") or not nk.ok:
        return Response(status=404)
    return send_from_directory(nk.dir, name, as_attachment=True,
                               download_name=f"{nk.session}_{name}", max_age=0)


@app.route("/api/auth", methods=["POST"])
@require_pin
def api_auth():
    return jsonify(ok=True)


@app.route("/api/mark/<int:rid>", methods=["POST"])
@require_pin
def api_mark(rid):
    """Người vận hành đánh dấu / bỏ đánh dấu một kết quả phân loại sai (để tính độ chính xác)."""
    wrong = nk.toggle_wrong(rid)
    if wrong is None:
        return jsonify(ok=False, error="Không tìm thấy kết quả"), 404
    nk.event("danh_dau", f'#{rid} {"sai" if wrong else "bỏ đánh dấu sai"}')
    return jsonify(ok=True, wrong=wrong)


@app.route("/api/cmd/<name>", methods=["POST"])
@require_pin
def api_cmd(name):
    actions = {
        "mode": esp.toggle_mode,
        "start": esp.start,
        "stop": esp.stop,
        "gate1": lambda: esp.toggle_output("g1"),
        "gate2": lambda: esp.toggle_output("g2"),
        "conveyor": lambda: esp.toggle_output("bt"),
        "reset_count": esp.reset_counts,
    }
    if name not in actions:
        return jsonify(ok=False, error="Lệnh không hợp lệ"), 404
    # STOP được phép khi còn bất kỳ kênh nào liên lạc được, kể cả kênh không được chọn
    if not esp.connected and not (name == "stop" and esp.reachable):
        return jsonify(ok=False, error=f"Chưa kết nối ESP32 ({esp.snapshot()['error'] or esp.port})"), 503
    ok = actions[name]()
    return jsonify(ok=ok, error=None if ok else "Gửi lệnh tới ESP32 thất bại")


@app.route("/api/channel/<mode>", methods=["POST"])
@require_pin
def api_channel(mode):
    """Chọn kênh truyền với ESP32: auto (MQTT ưu tiên, UART dự phòng), mqtt hoặc uart."""
    if mode not in esp.channel_modes:
        return jsonify(ok=False, error="Kênh không hợp lệ hoặc đã tắt"), 404
    ok, error = esp.set_channel_mode(mode)
    return jsonify(ok=ok, error=error, mode=esp.channel_mode), (200 if ok else 409)


@app.route("/api/detect", methods=["POST"])
@require_pin
def api_detect():
    if not vision.camera_ok:
        return jsonify(ok=False, error="Camera chưa sẵn sàng"), 503
    res = run_classification(send_to_esp=False)
    if res is None:
        return jsonify(ok=False, error="Đang phân loại, thử lại sau"), 409
    return jsonify(ok=True, result=res)


@app.route("/api/exit", methods=["POST"])
@require_pin
def api_exit():
    if esp.reachable:
        esp.stop()                     # dừng băng tải trước khi thoát cho an toàn (gửi qua mọi kênh)
    threading.Timer(0.8, shutdown).start()
    return jsonify(ok=True)


def shutdown():
    log.info("Đang tắt hệ thống...")
    try:
        vision.close()
        esp.close()
    finally:
        os._exit(0)


# ------------------------------------------------------------------------ main
def lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))     # không gửi gói tin nào, chỉ để chọn card mạng
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main():
    global vision, esp, nk
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="Phân loại sản phẩm theo màu sắc - YOLO11 + ESP32")
    parser.add_argument("--broker", default=cfg.MQTT_BROKER, help="địa chỉ MQTT broker")
    parser.add_argument("--mqtt-port", type=int, default=cfg.MQTT_PORT)
    parser.add_argument("--topic", default=cfg.MQTT_TOPIC, help="tiền tố topic MQTT (trùng với ESP32)")
    parser.add_argument("--serial-port", default=cfg.SERIAL_PORT,
                        help="cổng COM nối ESP32 (kênh UART dự phòng): COM8, auto hoặc none")
    parser.add_argument("--baud", type=int, default=cfg.SERIAL_BAUD)
    parser.add_argument("--channel", default=cfg.CHANNEL_MODE, choices=["auto", "mqtt", "uart"],
                        help="kênh truyền lúc khởi động (đổi được trên web)")
    parser.add_argument("--camera", default=str(cfg.CAMERA_SOURCE), help="chỉ số webcam / file video / URL")
    parser.add_argument("--web-port", type=int, default=cfg.WEB_PORT)
    parser.add_argument("--open", action="store_true", help="tự mở trình duyệt khi server sẵn sàng")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    source = int(args.camera) if args.camera.lstrip("-").isdigit() else args.camera
    nk = NhatKy(cfg.LOG_DIR, cfg.SAVE_SNAPSHOTS)
    if nk.ok:   # ghi cả log cửa sổ run.bat (kể cả log WiFi của ESP32 qua UART) ra logs/<phiên>/app.log
        fh = logging.FileHandler(os.path.join(nk.dir, "app.log"), encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(name)s] %(levelname)s %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(fh)
    vision = Vision(source)
    off = ("", "none", "off")
    broker = None if args.broker.strip().lower() in off else args.broker
    serial_port = None if str(args.serial_port).strip().lower() in off else args.serial_port
    esp = ESP32Link(broker, args.mqtt_port, args.topic, serial_port, args.baud,
                    on_capture=on_capture_request, channel_mode=args.channel,
                    mqtt_username=cfg.MQTT_USERNAME, mqtt_password=cfg.MQTT_PASSWORD,
                    on_event=on_esp_event)
    nk.event("khoi_dong", f"MQTT {broker or 'tắt'}, UART {serial_port or 'tắt'}, kênh {args.channel}")
    tim = None
    if la_broker_noi_bo(broker):        # broker chạy trên máy này: giúp ESP32 ("auto") tìm thấy
        try:
            tim = TimBroker(cfg.DISCOVERY_PORT, args.topic, args.mqtt_port)
        except OSError as e:
            log.warning("Không mở được cổng UDP %d để ESP32 tìm broker: %s", cfg.DISCOVERY_PORT, e)

    print("\n" + "=" * 60)
    print("  WEB ĐIỀU KHIỂN ĐÃ SẴN SÀNG")
    print(f"  Trên máy này : http://localhost:{args.web_port}")
    print(f"  Trong mạng LAN: http://{lan_ip()}:{args.web_port}")
    print(f"  ESP32 (MQTT) : {f'{broker}:{args.mqtt_port}, topic {args.topic}/#' if broker else 'tắt'}")
    if tim:
        print(f"                 ESP32 đặt broker \"auto\" sẽ tự tìm máy này (UDP {cfg.DISCOVERY_PORT}),"
              f" hoặc nhập IP {lan_ip()}")
    print(f"  ESP32 (UART) : {f'{serial_port} @ {args.baud} baud (dự phòng)' if serial_port else 'tắt'}")
    print(f"  Nhật ký      : {nk.dir}")
    if cfg.WEB_PIN:
        print("  Nút điều khiển trên web cần mã PIN (WEB_PIN trong config_rieng.py)")
    print("  Nhấn Ctrl+C để thoát")
    print("=" * 60 + "\n")

    if args.open:   # model và camera đã sẵn sàng -> mở trình duyệt ngay sau khi server chạy
        url = f"http://localhost:{args.web_port}"
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()

    try:
        app.run(host=cfg.WEB_HOST, port=args.web_port, threaded=True, use_reloader=False)
    finally:
        if tim:
            tim.close()
        vision.close()
        esp.close()


if __name__ == "__main__":
    main()
