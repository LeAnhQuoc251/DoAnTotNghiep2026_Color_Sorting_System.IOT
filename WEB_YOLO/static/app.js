// Giao diện web điều khiển hệ thống phân loại màu sắc.
// Toàn bộ dữ liệu lấy từ máy chủ Python qua /api/status (không dùng CSDL).
const $ = (id) => document.getElementById(id);
const POLL_MS = 400;
const STATS_MS = 2000;
const SVG_NS = "http://www.w3.org/2000/svg";
const ERR_TEXT = { 1: "Máy tính không trả kết quả phân loại kịp (mất kết nối hoặc chương trình bị treo).", 2: "Quá nhiều sản phẩm trên băng tải (hàng đợi đầy)." };
const ST_TEXT = { 0: "CHỜ", 1: "ĐANG CHẠY", 2: "ĐÃ DỪNG" };

let lastResultId = null;
let historyKey = "";
let counts = { do: null, luc: null, lam: null, kxd: null };
let offline = false;
let everConnected = false;
let shutDown = false;

// ------------------------------------------------------------------ tiện ích
let toastTimer;
function toast(msg, type = "error") {
  const t = $("toast");
  t.textContent = msg;
  t.className = `toast show ${type}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), 2600);
}

// Lệnh điều khiển. Nếu máy chủ đặt mã PIN (WEB_PIN trong config.py) thì hỏi PIN một lần
// và nhớ trong trình duyệt này.
async function post(url, retry = true) {
  try {
    const pin = localStorage.getItem("pin") || "";
    const r = await fetch(url, { method: "POST", headers: { "X-PIN": pin } });
    const j = await r.json().catch(() => ({}));
    if (r.status === 401 && j.need_pin && retry) {
      const entered = prompt(pin ? "Mã PIN không đúng. Nhập lại mã PIN:" : "Nhập mã PIN để điều khiển hệ thống:");
      if (entered === null) return null;
      localStorage.setItem("pin", entered.trim());
      return post(url, true);
    }
    if (!r.ok || j.ok === false) {
      toast(j.error || `Lỗi máy chủ (${r.status})`);
      return null;
    }
    return j;
  } catch {
    toast("Không kết nối được máy chủ");
    return null;
  }
}

function setPill(el, ok, text) {
  el.classList.toggle("ok", ok);
  el.classList.toggle("bad", !ok);
  el.querySelector("span").textContent = text;
}

function showOverlay(show, title, text) {
  $("overlay").hidden = !show;
  if (title) $("overlay-title").textContent = title;
  if (text) $("overlay-text").textContent = text;
}

function reloadVideo() {
  $("video").src = `/video_feed?t=${Date.now()}`;
}

// ------------------------------------------------------------------ hiển thị
function renderResult(r) {
  $("res-swatch").style.background = r.hex;
  $("res-swatch").classList.add("filled");
  $("res-color").textContent = r.color_name;
  $("res-color").style.color = r.hex;
  $("res-color").classList.toggle("long", r.color_name.length > 6);
  $("res-meta").textContent = `Lúc ${r.time}${r.test ? " · nhận diện thử" : ""}`;

  const pct = r.conf == null ? 0 : Math.round(r.conf * 100);
  $("conf-text").textContent = r.conf == null ? "—" : `${pct}%`;
  $("conf-fill").style.width = `${pct}%`;
  $("conf-fill").style.background = r.hex;

  $("res-method").textContent = r.method;
  $("res-ms").textContent = `${r.ms} ms`;
  $("res-sent").textContent = r.test ? "Không (thử)" : r.sent ? "Đã gửi" : "Lỗi gửi";

  const img = $("snapshot");
  img.onload = () => { img.hidden = false; $("snapshot-empty").hidden = true; };
  img.src = `/snapshot.jpg?id=${r.id}`;
}

function renderHistory(list) {
  const key = list.length ? list.map((r) => `${r.id}${r.wrong ? "x" : ""}`).join(",") : "empty";
  if (key === historyKey) return;
  historyKey = key;
  const body = $("history");
  body.replaceChildren();
  if (!list.length) {
    body.innerHTML = '<tr class="empty-row"><td colspan="6">Chưa có dữ liệu</td></tr>';
    return;
  }
  for (const r of list) {
    const tr = document.createElement("tr");
    tr.classList.toggle("wrong", !!r.wrong);
    const cells = [
      [r.time, "num"],
      null,
      [r.conf == null ? "—" : `${Math.round(r.conf * 100)}%`, "num"],
      [r.method, ""],
      null,
    ];
    cells.forEach((c, i) => {
      const td = document.createElement("td");
      if (i === 1) {
        const tag = document.createElement("span");
        tag.className = "tag";
        tag.style.color = r.hex;
        const dot = document.createElement("i");
        dot.style.background = r.hex;
        tag.append(dot, r.color_name);
        td.append(tag);
      } else if (i === 4) {
        const s = document.createElement("span");
        s.className = r.test ? "src" : "src esp";
        s.textContent = r.test ? "Thử" : "ESP32";
        td.append(s);
      } else {
        td.textContent = c[0];
        if (c[1]) td.className = c[1];
      }
      tr.append(td);
    });
    // Đánh dấu kết quả sai (chỉ kết quả ESP32 yêu cầu mới tính vào độ chính xác)
    const td = document.createElement("td");
    if (!r.test) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = r.wrong ? "mark on" : "mark";
      b.textContent = "✗";
      b.title = r.wrong ? "Đã đánh dấu SAI, bấm để bỏ" : "Đánh dấu kết quả này là SAI";
      b.setAttribute("aria-pressed", String(!!r.wrong));
      b.onclick = async () => {
        const j = await post(`/api/mark/${r.id}`);
        if (j) { historyKey = ""; loadStats(); }
      };
      td.append(b);
    }
    tr.append(td);
    body.append(tr);
  }
}

// Kênh truyền: chấm xanh = đang liên lạc với ESP32, cam = cổng/broker mở nhưng chưa
// nghe thấy ESP32, đỏ = lỗi kênh, xám = kênh đã tắt trong cấu hình.
function channelPhrase(c) {
  return c.alive ? "đang liên lạc" : c.ok ? "chờ ESP32" : c.error || "lỗi";
}

function renderChannels(e) {
  const chans = Object.fromEntries((e.channels || []).map((c) => [c.name, c]));
  for (const btn of document.querySelectorAll("#chan-seg .seg-btn")) {
    const m = btn.dataset.chan;
    const sel = e.channel_mode === m;
    btn.classList.toggle("active", sel);
    btn.setAttribute("aria-checked", String(sel));
    if (m === "auto") {
      btn.dataset.st = e.connected ? "ok" : "bad";
      btn.title = "Dùng cả 2 kênh: MQTT ưu tiên, UART dự phòng";
      btn.disabled = shutDown;
    } else {
      const c = chans[m];
      btn.dataset.st = !c ? "off" : c.alive ? "ok" : c.ok ? "wait" : "bad";
      btn.title = c ? `Chỉ dùng ${c.label}: ${channelPhrase(c)}` : "Kênh này đã tắt trong cấu hình";
      btn.disabled = shutDown || !c;
    }
  }
  const status = (e.channels || []).map((c) => `${c.label}: ${channelPhrase(c)}`).join(" · ");
  const forced = chans[e.channel_mode];
  $("chan-hint").textContent = forced
    ? `Chỉ dùng ${forced.label}, nút STOP vẫn gửi qua mọi kênh. ${status}`
    : status;
  renderDiag(e);
}

// Chẩn đoán WiFi của ESP32: độ mạnh sóng, số lần mất WiFi, lý do khởi động lại bất thường
function rssiText(r) {
  return r >= -60 ? "mạnh" : r >= -70 ? "khá" : r >= -80 ? "yếu" : "rất yếu";
}

// Số vạch sóng: 4 = mạnh (≥ -60 dBm), 3 = khá, 2 = yếu, 1 = rất yếu, 0 = ESP32 chưa có WiFi
function rssiLevel(r) {
  return !r ? 0 : r >= -60 ? 4 : r >= -70 ? 3 : r >= -80 ? 2 : 1;
}

function renderWifi(e) {
  const pill = $("pill-wifi");
  const r = e.connected ? (e.wifi || {}).rssi : null;   // mất liên lạc ESP32 thì số cũ không còn đúng
  let text;
  if (r == null) {
    delete pill.dataset.lv;
    text = "WiFi ESP32 · —";
  } else {
    pill.dataset.lv = rssiLevel(r);
    text = r ? `WiFi ESP32 · ${r} dBm · ${rssiText(r)}` : "WiFi ESP32 · chưa kết nối";
  }
  pill.querySelector("span").textContent = text;
  pill.setAttribute("aria-label", text);
}

function renderDiag(e) {
  const w = e.wifi || {};
  const parts = [];
  if (w.rssi != null) {
    parts.push(w.rssi ? `WiFi ESP32: ${w.rssi} dBm (${rssiText(w.rssi)})` : "WiFi ESP32: chưa kết nối");
    parts.push(`mất WiFi ${w.drops} lần từ lúc khởi động`);
  }
  const b = e.boot;
  let warn = !!(b && b.abnormal);
  if (warn) parts.push(`ESP32 khởi động lại lúc ${b.time} do ${b.abnormal}`);
  // ESP32 có WiFi (báo qua UART) mà kênh MQTT vẫn chưa nghe thấy: ESP32 đang dùng broker khác
  const mq = (e.channels || []).find((c) => c.name === "mqtt");
  if (e.connected && w.rssi && mq && mq.ok && !mq.alive) {
    warn = true;
    parts.push("ESP32 đã có WiFi nhưng chưa vào broker của máy này: kiểm tra laptop và ESP32 cùng mạng WiFi, "
      + "ô MQTT broker trên trang cài đặt ESP32 là auto");
  }
  $("chan-diag").textContent = parts.join(" · ");
  $("chan-diag").classList.toggle("warn", warn);
}

function setCount(id, key, value) {
  const el = $(id);
  if (counts[key] !== null && value !== counts[key]) {
    const box = el.parentElement;
    box.classList.remove("bump");
    void box.offsetWidth; // khởi động lại hiệu ứng
    box.classList.add("bump");
  }
  counts[key] = value;
  el.textContent = value;
}

function render(s) {
  const e = s.esp;
  setPill($("pill-esp"), e.connected,
    e.connected ? `ESP32 · ${e.port}` : `ESP32 · ${e.error || "chưa kết nối"}`);
  setPill($("pill-cam"), s.camera.ok,
    s.camera.ok ? `Camera · ${s.camera.fps} FPS` : "Camera · không có tín hiệu");
  $("clock").textContent = s.server_time;

  // Chế độ + trạng thái chạy/dừng
  const manual = e.mode === 1;
  const bm = $("btn-mode");
  bm.textContent = manual ? "CHẾ ĐỘ: MANUAL" : "CHẾ ĐỘ: AUTO";
  bm.classList.toggle("manual", manual);
  $("status-light").dataset.st = e.st;
  $("status-text").textContent = ST_TEXT[e.st] ?? "—";
  for (const id of ["btn-mode", "btn-start"]) $(id).disabled = !e.connected;
  $("btn-stop").disabled = !(e.connected || e.reachable);   // STOP gửi qua mọi kênh còn sống
  renderChannels(e);
  renderWifi(e);

  // Bộ đếm (do ESP32 đếm sau khi gạt sản phẩm)
  setCount("cnt-do", "do", e.sl_do);
  setCount("cnt-luc", "luc", e.sl_luc);
  setCount("cnt-lam", "lam", e.sl_lam);
  setCount("cnt-kxd", "kxd", e.sl_kxd);
  $("cnt-total").textContent = e.sl_do + e.sl_luc + e.sl_lam + e.sl_kxd;
  $("on-belt").textContent = `Trên băng tải: ${e.tren_bt} sản phẩm đã phân loại`;
  $("btn-reset-count").disabled = !e.connected;

  // ESP32 dừng băng tải vì lỗi
  $("alarm").hidden = !e.loi;
  if (e.loi) {
    const at = e.last_error ? ` (lúc ${e.last_error.time})` : "";
    $("alarm-text").textContent = (ERR_TEXT[e.loi] || `Mã lỗi ${e.loi}.`) + at;
  }

  // Điều khiển tay
  const pairs = [["btn-g1", "g1"], ["btn-g2", "g2"], ["btn-bt", "bt"]];
  for (const [id, key] of pairs) {
    const btn = $(id);
    const on = e.outputs[key] === 1;
    btn.classList.toggle("on", on);
    btn.querySelector("em").textContent = on ? "BẬT" : "TẮT";
    btn.disabled = !e.connected || !manual;
  }
  $("manual-hint").textContent = !e.connected
    ? "Chưa kết nối ESP32."
    : !manual
      ? "Chuyển sang chế độ MANUAL để dùng các nút này."
      : e.st !== 1
        ? "Nhấn START để kích hoạt điều khiển tay."
        : "";

  // Kết quả phân loại
  $("btn-detect").disabled = !s.camera.ok || s.busy;
  $("res-card").classList.toggle("busy", s.busy);
  if (s.last && s.last.id !== lastResultId) {
    lastResultId = s.last.id;
    renderResult(s.last);
  }
  renderHistory(s.history);
}

// --------------------------------------------------------------- thống kê
function fmt(v, unit = "") {
  return v == null ? "—" : `${v}${unit}`;
}

const CHAN_NAME = { mqtt: "MQTT", uart: "UART" };

function renderStats(st) {
  $("stats-session").textContent = `Phiên ${st.session}`;
  $("st-total").textContent = st.total;
  $("st-rate").textContent = fmt(st.rate_per_min);
  $("st-acc").textContent = fmt(st.accuracy, "%");
  $("st-wrong").textContent = st.total ? `${st.wrong} kết quả bị đánh dấu sai` : "chưa có dữ liệu";
  $("st-conf").textContent = st.conf_mean == null ? "—" : `${Math.round(st.conf_mean * 100)}%`;
  $("st-conf-min").textContent = st.conf_min == null ? "\u00a0" : `thấp nhất ${Math.round(st.conf_min * 100)}%`;
  $("st-ms").textContent = fmt(st.ms_mean);
  $("st-rtt").textContent = fmt(st.rtt_mean);
  $("st-rtt-p95").textContent = st.rtt_p95 == null ? "ms trung bình" : `ms TB · 95%: ${st.rtt_p95} ms`;
  const ch = Object.entries(st.rtt_by_channel || {})
    .map(([k, v]) => `${CHAN_NAME[k] || k}: ${v.n} lần, TB ${v.mean} ms`).join(" · ");
  $("st-channels").textContent = ch ? `Kết quả tới ESP32 qua — ${ch}` : "";
  renderChart(st.throughput);
}

// Biểu đồ cột: số sản phẩm mỗi phút. Một chuỗi số liệu nên không cần chú thích.
let chartKey = "";
function renderChart(tp) {
  const key = tp.labels.join() + tp.values.join();
  if (key === chartKey) return;
  chartKey = key;
  const box = $("chart");
  const W = box.clientWidth || 400, H = box.clientHeight || 150;
  const padL = 26, padB = 20, padT = 6;
  const n = tp.values.length;
  const max = Math.max(4, ...tp.values);
  const step = Math.max(1, Math.ceil(max / 4));
  const top = step * 4;
  const plotH = H - padB - padT, plotW = W - padL;
  const slot = plotW / n, barW = Math.max(4, Math.min(28, slot - 2));
  const y = (v) => padT + plotH - (v / top) * plotH;

  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const add = (tag, attrs, text) => {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (text != null) el.textContent = text;
    svg.append(el);
    return el;
  };
  for (let v = 0; v <= top; v += step) {
    add("line", { class: "grid-line", x1: padL, x2: W, y1: y(v), y2: y(v) });
    add("text", { class: "axis-text", x: padL - 6, y: y(v) + 4, "text-anchor": "end" }, v);
  }
  const tip = $("chart-tip");
  tp.values.forEach((v, i) => {
    const cx = padL + slot * i + slot / 2;
    const x = cx - barW / 2;
    let bar = null;
    if (v > 0) {
      // cột bo tròn 4px ở đầu, chân cột vuông nằm trên đường 0
      const h = Math.max(2, y(0) - y(v)), r = Math.min(4, barW / 2, h);
      const d = `M${x},${y(0)} V${y(0) - h + r} Q${x},${y(0) - h} ${x + r},${y(0) - h} ` +
        `H${x + barW - r} Q${x + barW},${y(0) - h} ${x + barW},${y(0) - h + r} V${y(0)} Z`;
      bar = add("path", { class: "bar", d });
    }
    if ((n - 1 - i) % 3 === 0) {            // nhãn giờ mỗi 3 phút, luôn có phút mới nhất
      add("text", { class: "axis-text", x: cx, y: H - 4, "text-anchor": "middle" }, tp.labels[i]);
    }
    const hit = add("rect", { class: "hit", x: padL + slot * i, y: padT, width: slot, height: plotH });
    hit.addEventListener("mouseenter", () => {
      tip.textContent = `${tp.labels[i]} · ${v} sản phẩm`;
      tip.style.left = `${(cx / W) * box.clientWidth}px`;
      tip.style.top = `${box.offsetTop + (y(v) / H) * box.clientHeight - 6}px`;
      tip.hidden = false;
      bar?.classList.add("hover");
    });
    hit.addEventListener("mouseleave", () => {
      tip.hidden = true;
      bar?.classList.remove("hover");
    });
  });
  box.replaceChildren(svg);

  const rows = $("chart-rows");
  rows.replaceChildren(...tp.labels.map((l, i) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td class="num"></td><td class="num"></td>`;
    tr.children[0].textContent = l;
    tr.children[1].textContent = tp.values[i];
    return tr;
  }));
}

async function loadStats() {
  try {
    const r = await fetch("/api/stats", { cache: "no-store" });
    if (r.ok) renderStats(await r.json());
  } catch { /* máy chủ mất kết nối: vòng poll() đã báo */ }
}

window.addEventListener("resize", () => { chartKey = ""; loadStats(); });

// -------------------------------------------------------------- vòng cập nhật
async function poll() {
  if (shutDown) return;
  try {
    const r = await fetch("/api/status", { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    render(await r.json());
    everConnected = true;
    if (offline) {
      offline = false;
      showOverlay(false);
      reloadVideo();
    }
  } catch {
    if (!offline) {
      offline = true;
      if (everConnected) {
        showOverlay(true, "Mất kết nối tới máy chủ", "Kiểm tra cửa sổ run.bat trên máy tính. Đang thử kết nối lại...");
      } else {
        showOverlay(true, "Đang khởi động hệ thống", "Đang tải model YOLO và camera, vui lòng chờ vài giây...");
      }
    }
  } finally {
    setTimeout(poll, POLL_MS);
  }
}

// ------------------------------------------------------------------ sự kiện
$("btn-mode").onclick = () => post("/api/cmd/mode");
$("btn-reset-count").onclick = () => {
  if (confirm("Xoá bộ đếm sản phẩm trên ESP32?\n(Nhật ký và thống kê phiên chạy vẫn giữ nguyên.)")) post("/api/cmd/reset_count");
};
$("btn-start").onclick = () => post("/api/cmd/start");
$("btn-stop").onclick = () => post("/api/cmd/stop");
for (const id of ["btn-g1", "btn-g2", "btn-bt"]) {
  $(id).onclick = () => post(`/api/cmd/${$(id).dataset.cmd}`);
}

const CHAN_TEXT = { auto: "Tự động (MQTT ưu tiên, UART dự phòng)", mqtt: "chỉ MQTT", uart: "chỉ UART" };
for (const btn of document.querySelectorAll("#chan-seg .seg-btn")) {
  btn.onclick = async () => {
    if (btn.classList.contains("active")) return;
    const j = await post(`/api/channel/${btn.dataset.chan}`);
    if (j) toast(`Kênh truyền: ${CHAN_TEXT[j.mode] || j.mode}`, "ok");
  };
}

$("btn-detect").onclick = async () => {
  $("btn-detect").disabled = true;
  const j = await post("/api/detect");
  if (j) toast(`Nhận diện: ${j.result.color_name} (${j.result.method})`, "ok");
};

$("btn-exit").onclick = async () => {
  if (!confirm("Thoát hệ thống?\nBăng tải sẽ dừng và chương trình Python trên máy tính sẽ tắt.")) return;
  const j = await post("/api/exit");
  if (!j) return;
  shutDown = true;
  $("video").removeAttribute("src");
  showOverlay(true, "Hệ thống đã tắt", "Chạy lại run.bat trên máy tính để khởi động lại.");
};

$("video").onerror = () => {
  if (!shutDown) setTimeout(reloadVideo, 2000);
};

poll();
loadStats();
setInterval(() => { if (!shutDown && !offline) loadStats(); }, STATS_MS);
