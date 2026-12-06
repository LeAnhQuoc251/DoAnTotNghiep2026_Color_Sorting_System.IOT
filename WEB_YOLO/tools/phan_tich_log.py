"""
Phân tích nhật ký phiên chạy (logs/<ngày_giờ>/ket_qua.csv, su_kien.csv) để lấy số liệu
cho chương đánh giá thực nghiệm.

Chạy (trong thư mục WEB_YOLO):
    py -3.12 tools/phan_tich_log.py                    phiên mới nhất
    py -3.12 tools/phan_tich_log.py logs/20261207_0915 logs/20261207_1030   gộp nhiều phiên
    py -3.12 tools/phan_tich_log.py --all              gộp mọi phiên trong logs/

Kết quả ghi vào <phiên>/phan_tich/ (hoặc logs/phan_tich_tong_hop/ khi gộp nhiều phiên):
    tong_hop.md         bảng số liệu (dán được vào báo cáo)
    so_luong_mau.png    số sản phẩm theo kết quả phân loại
    do_tin_cay.png      phân bố độ tin cậy của YOLO
    phan_hoi.png        thời gian từ lúc ESP32 yêu cầu tới lúc nhận kết quả, theo kênh
    nang_suat.png       số sản phẩm mỗi phút theo thời gian
Chỉ tính kết quả do ESP32 yêu cầu (không tính "Nhận diện thử" trên web).
"""
import argparse
import csv
import os
import statistics
import sys
from collections import Counter, OrderedDict
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(BASE, "logs")

# Màu nhận diện của từng loại sản phẩm (giống giao diện web)
MAU = OrderedDict([("ĐỎ", "#e53935"), ("LỤC", "#2e9d48"), ("LAM", "#1e7be0"), ("KHÔNG XÁC ĐỊNH", "#7a8794")])
MAU_DON = "#5b5bd6"          # biểu đồ một chuỗi số liệu
CHU = "#18212d"
CHU_PHU = "#687384"
LUOI = "#e0e5ec"


def doc_phien(d):
    path = os.path.join(d, "ket_qua.csv")
    if not os.path.isfile(path):
        sys.exit(f"Không thấy {path}")
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["nguon"] == "ESP32"]
    for r in rows:
        r["_t"] = datetime.strptime(r["ngay_gio"], "%Y-%m-%d %H:%M:%S")
        r["_phien"] = os.path.basename(d.rstrip("/\\"))
    su_kien = []
    ep = os.path.join(d, "su_kien.csv")
    if os.path.isfile(ep):
        with open(ep, encoding="utf-8-sig", newline="") as f:
            su_kien = [dict(e, _phien=os.path.basename(d.rstrip("/\\"))) for e in csv.DictReader(f)]
    return rows, su_kien


def so(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def pct(values, q):
    s = sorted(values)
    return s[min(len(s) - 1, max(0, round(q / 100 * (len(s) - 1))))]


def mo_ta(values, nd=0):
    """(n, TB, trung vị, p95, min, max) dạng chuỗi."""
    if not values:
        return ["0", "—", "—", "—", "—", "—"]
    f = (lambda x: f"{x:.{nd}f}")
    return [str(len(values)), f(statistics.fmean(values)), f(statistics.median(values)),
            f(pct(values, 95)), f(min(values)), f(max(values))]


def bang_md(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


# ---------------------------------------------------------------- biểu đồ
def ve(rows, out_dir):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("Chưa cài matplotlib, bỏ qua phần biểu đồ")
        return []
    plt.rcParams.update({
        "font.family": "Segoe UI", "font.size": 10, "axes.edgecolor": LUOI, "axes.labelcolor": CHU_PHU,
        "xtick.color": CHU_PHU, "ytick.color": CHU_PHU, "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "axes.grid.axis": "y", "grid.color": LUOI, "grid.linewidth": 0.8,
        "axes.axisbelow": True, "axes.titleweight": "bold", "axes.titlesize": 12, "axes.titlecolor": CHU,
        "axes.titlelocation": "left", "figure.dpi": 150,
    })
    files = []

    def luu(fig, name):
        p = os.path.join(out_dir, name)
        fig.tight_layout()
        fig.savefig(p, facecolor="white")
        plt.close(fig)
        files.append(p)

    # 1. Số lượng theo kết quả phân loại: tên loại ghi trên trục, số ghi trên cột
    dem = Counter(r["mau"] for r in rows)
    ten = [k for k in MAU if dem.get(k)] + [k for k in dem if k not in MAU]
    if ten:
        fig, ax = plt.subplots(figsize=(6, 3.4))
        bars = ax.bar(ten, [dem[k] for k in ten], width=0.55, color=[MAU.get(k, MAU_DON) for k in ten])
        ax.bar_label(bars, padding=3, color=CHU)
        ax.set_title(f"Số sản phẩm theo kết quả phân loại (tổng {len(rows)})")
        ax.set_ylabel("Sản phẩm")
        ax.margins(y=0.15)
        luu(fig, "so_luong_mau.png")

    # 2. Độ tin cậy YOLO
    conf = [so(r["do_tin_cay"]) for r in rows if so(r["do_tin_cay"]) is not None]
    if conf:
        fig, ax = plt.subplots(figsize=(6, 3.4))
        lo = max(0.0, int(min(conf) * 20) / 20 - 0.05)      # trục bắt đầu gần giá trị nhỏ nhất
        ax.hist(conf, bins=max(5, round((1.0 - lo) / 0.01)), range=(lo, 1.0), color=MAU_DON, rwidth=0.85)
        tb = statistics.fmean(conf)
        top = ax.get_ylim()[1] * 1.18
        ax.set_ylim(0, top)
        ax.axvline(tb, color=CHU, linewidth=1, linestyle="--", ymax=0.86)
        ax.text(tb, top * 0.9, f"TB {tb:.3f}", ha="center", va="bottom", color=CHU)
        ax.set_xlim(lo, 1.0)
        ax.yaxis.get_major_locator().set_params(integer=True)
        ax.set_title(f"Độ tin cậy của YOLO ({len(conf)} lần nhận diện được vật)")
        ax.set_xlabel("Độ tin cậy")
        ax.set_ylabel("Số lần")
        luu(fig, "do_tin_cay.png")

    # 3. Thời gian phản hồi theo kênh (biểu đồ hộp, tên kênh trên trục)
    kenh = OrderedDict()
    for r in rows:
        v = so(r["phan_hoi_ms"])
        if v is not None and r["kenh_nhan_kq"]:
            kenh.setdefault(r["kenh_nhan_kq"].upper(), []).append(v)
    if kenh:
        fig, ax = plt.subplots(figsize=(6, 3.4))
        names = list(kenh)
        bp = ax.boxplot([kenh[k] for k in names], vert=False, widths=0.45, patch_artist=True,
                        medianprops={"color": CHU, "linewidth": 1.5},
                        flierprops={"marker": "o", "markersize": 4, "markerfacecolor": MAU_DON,
                                    "markeredgecolor": "white"})
        for b in bp["boxes"]:
            b.set(facecolor="#dcdcf8", edgecolor=MAU_DON)
        ax.set_yticks(range(1, len(names) + 1), [f"{k}\n({len(kenh[k])} lần)" for k in names])
        ax.grid(axis="x")
        ax.grid(axis="y", visible=False)
        ax.set_title("Thời gian từ lúc ESP32 yêu cầu tới lúc nhận kết quả")
        ax.set_xlabel("ms (đo trên ESP32, gồm cả thời gian phân loại)")
        luu(fig, "phan_hoi.png")

    # 4. Năng suất theo thời gian (mỗi phiên vẽ riêng nếu gộp nhiều phiên)
    if len(rows) >= 2:
        phien = OrderedDict()
        for r in rows:
            phien.setdefault(r["_phien"], []).append(r)
        fig, axes = plt.subplots(len(phien), 1, figsize=(7, 2.6 * len(phien)), squeeze=False)
        for ax, (ten_phien, rs) in zip(axes[:, 0], phien.items()):
            t0 = rs[0]["_t"]
            phut = Counter(int((r["_t"] - t0).total_seconds() // 60) for r in rs)
            n = max(phut) + 1
            ax.bar(range(n), [phut.get(i, 0) for i in range(n)], width=0.8, color=MAU_DON)
            ax.set_title(f"Sản phẩm mỗi phút · phiên {ten_phien}")
            ax.set_xlabel(f"Phút thứ (từ {t0:%H:%M})")
            ax.set_ylabel("Sản phẩm")
            ax.yaxis.get_major_locator().set_params(integer=True)
            ax.margins(y=0.12)
        luu(fig, "nang_suat.png")
    return files


# ---------------------------------------------------------------- tổng hợp
def tong_hop(rows, su_kien, nguon):
    n = len(rows)
    sai = sum(1 for r in rows if r["danh_dau_sai"] == "1")
    dem = Counter(r["mau"] for r in rows)
    kxd = dem.get("KHÔNG XÁC ĐỊNH", 0)
    conf = [so(r["do_tin_cay"]) for r in rows if so(r["do_tin_cay"]) is not None]
    xu_ly = [so(r["xu_ly_ms"]) for r in rows if so(r["xu_ly_ms"]) is not None]
    rtt = [so(r["phan_hoi_ms"]) for r in rows if so(r["phan_hoi_ms"]) is not None]
    gui_loi = sum(1 for r in rows if r["gui_esp32"] != "1")

    # năng suất theo từng phiên: (số sản phẩm - 1) / thời gian giữa sản phẩm đầu và cuối
    nang_suat = []
    for ph in OrderedDict.fromkeys(r["_phien"] for r in rows):
        rs = [r for r in rows if r["_phien"] == ph]
        span = (rs[-1]["_t"] - rs[0]["_t"]).total_seconds()
        if len(rs) >= 2 and span >= 30:
            nang_suat.append((ph, len(rs), span / 60, (len(rs) - 1) / span * 60))

    md = [f"# Tổng hợp thực nghiệm", "", f"Nguồn: {', '.join(nguon)}", ""]
    md += ["## Phân loại", "", bang_md(["Chỉ số", "Giá trị"], [
        ["Tổng sản phẩm (ESP32 yêu cầu)", n],
        *[[f"Kết quả {k}", f"{dem[k]} ({dem[k] / n * 100:.1f}%)" if n else 0] for k in MAU if dem.get(k)],
        ["Bị đánh dấu sai", sai],
        ["Độ chính xác (không bị đánh dấu sai)", f"{(n - sai) / n * 100:.2f}%" if n else "—"],
        ["Tỉ lệ không xác định", f"{kxd / n * 100:.2f}%" if n else "—"],
        ["Gửi kết quả tới ESP32 thất bại", gui_loi],
    ]), ""]
    md += ["## Thời gian", "", bang_md(["Đại lượng", "n", "TB", "Trung vị", "P95", "Min", "Max"], [
        ["Độ tin cậy YOLO", *mo_ta(conf, 3)],
        ["Xử lý trên PC (ms)", *mo_ta(xu_ly)],
        ["Phản hồi đo trên ESP32 (ms)", *mo_ta(rtt)],
        *[[f"  qua {k.upper()} (ms)", *mo_ta([so(r["phan_hoi_ms"]) for r in rows
                                              if r["kenh_nhan_kq"] == k and so(r["phan_hoi_ms"]) is not None])]
          for k in ("mqtt", "uart") if any(r["kenh_nhan_kq"] == k for r in rows)],
    ]), ""]
    if nang_suat:
        md += ["## Năng suất", "", bang_md(["Phiên", "Sản phẩm", "Thời gian (phút)", "Sản phẩm/phút"],
                                           [[p, c, f"{m:.1f}", f"{r:.2f}"] for p, c, m, r in nang_suat]), ""]
    loai_sk = Counter(e["loai"] for e in su_kien)
    if su_kien:
        md += ["## Sự kiện", "", bang_md(["Loại", "Số lần"], sorted(loai_sk.items())), ""]
        dac_biet = [e for e in su_kien if e["loai"] in ("kenh", "loi", "boot", "reset", "offline")]
        if dac_biet:
            md += ["Chi tiết:", "", bang_md(["Thời điểm", "Loại", "Chi tiết"],
                                             [[e["ngay_gio"], e["loai"], e["chi_tiet"]] for e in dac_biet[:100]]), ""]
    return "\n".join(md)


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Phân tích nhật ký phiên chạy")
    ap.add_argument("dirs", nargs="*", help="thư mục phiên (mặc định: phiên mới nhất)")
    ap.add_argument("--all", action="store_true", help="gộp mọi phiên trong logs/")
    args = ap.parse_args()

    if args.all or not args.dirs:
        if not os.path.isdir(LOG_DIR):
            sys.exit(f"Chưa có thư mục {LOG_DIR}")
        phien = sorted(d for d in os.listdir(LOG_DIR)
                       if os.path.isfile(os.path.join(LOG_DIR, d, "ket_qua.csv")))
        if not phien:
            sys.exit("Chưa có phiên nào trong logs/")
        dirs = [os.path.join(LOG_DIR, d) for d in (phien if args.all else phien[-1:])]
    else:
        dirs = args.dirs

    rows, su_kien = [], []
    for d in dirs:
        r, e = doc_phien(d)
        rows += r
        su_kien += e
    out = os.path.join(dirs[0], "phan_tich") if len(dirs) == 1 else os.path.join(LOG_DIR, "phan_tich_tong_hop")
    os.makedirs(out, exist_ok=True)

    md = tong_hop(rows, su_kien, [os.path.basename(d.rstrip("/\\")) for d in dirs])
    with open(os.path.join(out, "tong_hop.md"), "w", encoding="utf-8") as f:
        f.write(md)
    print(md)
    files = ve(rows, out) if rows else []
    print(f"\nĐã ghi vào {out}: tong_hop.md" + "".join(f", {os.path.basename(p)}" for p in files))


if __name__ == "__main__":
    main()
