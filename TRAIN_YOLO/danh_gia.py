"""
Đánh giá model YOLO trên tập kiểm tra: Precision, Recall, mAP@0.5, mAP@0.5:0.95 từng lớp,
ma trận nhầm lẫn, đường PR và tốc độ suy luận trên máy này.

Chạy (trong thư mục TRAIN_YOLO):
    py -3.12 danh_gia.py --data dataset/data.yaml                      (model WEB_YOLO/model/best.pt)
    py -3.12 danh_gia.py --data dataset/data.yaml --split val --model runs/train/xxx/weights/best.pt

Hai phần đánh giá:
  1. Chuẩn của YOLO (ngưỡng tin cậy 0.001): Precision, Recall, mAP@0.5, mAP@0.5:0.95, đường PR.
     Ma trận nhầm lẫn ultralytics vẽ ở bước này tính cả các dự đoán rất yếu nên cột
     "background" có số lớn, KHÔNG phản ánh hệ thống chạy thật.
  2. Ở ngưỡng vận hành (mặc định 0.5 = CONF_THRESHOLD trong WEB_YOLO/config.py): ma trận nhầm
     lẫn, Precision / Recall / F1 từng lớp đúng như hệ thống chạy thật (ghép dự đoán với nhãn
     theo IoU >= 0.5).

Kết quả nằm trong runs/danh_gia/<tên>/:
    danh_gia.md                      bảng số liệu (dán được vào báo cáo)
    ma_tran_nham_lan_nguong_0.5.png  ma trận nhầm lẫn ở ngưỡng vận hành
    BoxPR_curve.png, BoxF1_curve.png, BoxP_curve.png, BoxR_curve.png
    confusion_matrix*.png            ma trận nhầm lẫn của ultralytics (ngưỡng 0.001)
    val_batch*_pred.jpg              ảnh mẫu có vẽ kết quả dự đoán
"""
import argparse
import glob
import os
import sys
from datetime import datetime

import numpy as np
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
WEB_MODEL = os.path.join(HERE, "..", "WEB_YOLO", "model", "best.pt")


def anh_cua_tap(data_yaml, split):
    """Danh sách ảnh của một tập trong dataset (xử lý kiểu '../test/images' của Roboflow)."""
    with open(data_yaml, encoding="utf-8") as f:
        d = yaml.safe_load(f)
    key = {"val": "val", "test": "test", "train": "train"}[split]
    rel = d.get(key)
    if rel is None:
        raise SystemExit(f"data.yaml không có tập {split}")
    folder = os.path.normpath(os.path.join(d["path"], rel))
    if not os.path.isdir(folder) and rel.startswith("../"):
        folder = os.path.normpath(os.path.join(d["path"], rel[3:]))
    return sorted(p for ext in ("jpg", "jpeg", "png", "bmp") for p in glob.glob(os.path.join(folder, f"*.{ext}")))


def nhan_cua_anh(img_path):
    lbl = os.path.splitext(img_path.replace(f"{os.sep}images{os.sep}", f"{os.sep}labels{os.sep}"))[0] + ".txt"
    out = []
    if os.path.isfile(lbl):
        for line in open(lbl, encoding="utf-8").read().split("\n"):
            v = line.split()
            if len(v) >= 5:
                c, x, y, w, h = int(v[0]), *map(float, v[1:5])
                out.append((c, x - w / 2, y - h / 2, x + w / 2, y + h / 2))
    return out


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def danh_gia_nguong(model, images, nc, conf, imgsz, device):
    """
    Ma trận nhầm lẫn ở ngưỡng vận hành. cm[dự đoán][thật], chỉ số nc = nền (background).
    Ghép tham lam theo IoU giảm dần (>= 0.5), không xét lớp khi ghép để thấy được nhầm màu.
    """
    cm = np.zeros((nc + 1, nc + 1), dtype=int)
    for i in range(0, len(images), 16):
        for r in model.predict(images[i:i + 16], conf=conf, imgsz=imgsz, device=device, verbose=False):
            gts = nhan_cua_anh(r.path)
            preds = [(int(c), *b) for c, b in zip(r.boxes.cls.tolist(), r.boxes.xyxyn.tolist())]
            pairs = sorted(((iou(p[1:], g[1:]), pi, gi) for pi, p in enumerate(preds) for gi, g in enumerate(gts)),
                           reverse=True)
            used_p, used_g = set(), set()
            for v, pi, gi in pairs:
                if v < 0.5:
                    break
                if pi in used_p or gi in used_g:
                    continue
                used_p.add(pi)
                used_g.add(gi)
                cm[preds[pi][0], gts[gi][0]] += 1
            for pi, p in enumerate(preds):
                if pi not in used_p:
                    cm[p[0], nc] += 1          # dự đoán thừa (nền bị nhận là vật)
            for gi, g in enumerate(gts):
                if gi not in used_g:
                    cm[nc, g[0]] += 1          # bỏ sót vật
    return cm


def ve_ma_tran(cm, labels, conf, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(5.2, 4.4), dpi=150)
    ax.imshow(cm, cmap="Blues")
    n = len(labels)
    ax.set_xticks(range(n), labels)
    ax.set_yticks(range(n), labels)
    ax.set_xlabel("Lớp thật")
    ax.set_ylabel("Lớp dự đoán")
    ax.set_title(f"Ma trận nhầm lẫn (ngưỡng tin cậy {conf})", loc="left", fontweight="bold")
    top = cm.max() or 1
    for i in range(n):
        for j in range(n):
            ax.text(j, i, cm[i, j], ha="center", va="center", color="white" if cm[i, j] > top * 0.55 else "#18212d")
    for s in ax.spines.values():
        s.set_visible(False)
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def tuong_doi(path):
    """Đường dẫn tính từ thư mục gốc dự án (để bảng số liệu không chứa đường dẫn máy cá nhân)."""
    goc = os.path.dirname(HERE)
    p = os.path.abspath(path)
    try:
        r = os.path.relpath(p, goc)
    except ValueError:
        return p
    return p if r.startswith("..") else r.replace(os.sep, "/")


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Đánh giá model YOLO")
    ap.add_argument("--data", required=True, help="đường dẫn data.yaml của dataset")
    ap.add_argument("--model", default=WEB_MODEL)
    ap.add_argument("--split", default="test", choices=["test", "val", "train"],
                    help="tập dùng để đánh giá (dataset không có test thì dùng val)")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--conf", type=float, default=0.001,
                    help="ngưỡng tin cậy khi tính mAP (giữ 0.001 theo chuẩn)")
    ap.add_argument("--conf-van-hanh", type=float, default=0.5,
                    help="ngưỡng tin cậy hệ thống chạy thật (CONF_THRESHOLD trong WEB_YOLO/config.py)")
    ap.add_argument("--device", default=None)
    ap.add_argument("--name", default=None)
    args = ap.parse_args()

    from ultralytics import YOLO

    from _dataset import data_yaml_tuyet_doi

    name = args.name or datetime.now().strftime("%Y%m%d_%H%M")
    model = YOLO(os.path.abspath(args.model))
    data_yaml = data_yaml_tuyet_doi(args.data)
    m = model.val(data=data_yaml, split=args.split, imgsz=args.imgsz, conf=args.conf,
                  device=args.device, plots=True, project=os.path.join(HERE, "runs", "danh_gia"), name=name)
    box = m.box
    names = m.names
    sp = {k: m.speed.get(k, 0.0) for k in ("preprocess", "inference", "postprocess")}

    rows = []
    for i, c in enumerate(box.ap_class_index):
        p, r, ap50, ap = box.class_result(i)
        rows.append([names[int(c)], f"{p:.3f}", f"{r:.3f}", f"{ap50:.3f}", f"{ap:.3f}"])
    rows.append(["**Tất cả**", f"{box.mp:.3f}", f"{box.mr:.3f}", f"{box.map50:.3f}", f"{box.map:.3f}"])

    def table(header, data):
        out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
        return "\n".join(out + ["| " + " | ".join(r) + " |" for r in data])

    # Ngưỡng vận hành
    nc = len(names)
    labels = [names[i] for i in range(nc)] + ["Nền"]
    images = anh_cua_tap(data_yaml, args.split)
    cm = danh_gia_nguong(model, images, nc, args.conf_van_hanh, args.imgsz, args.device)
    cm_png = f"ma_tran_nham_lan_nguong_{args.conf_van_hanh}.png"
    ve_ma_tran(cm, labels, args.conf_van_hanh, os.path.join(str(m.save_dir), cm_png))
    prf = []
    for c in range(nc):
        tp = cm[c, c]
        fp = cm[c, :].sum() - tp
        fn = cm[:, c].sum() - tp
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        prf.append([names[c], str(tp), str(fp), str(fn), f"{p:.3f}", f"{r:.3f}", f"{f1:.3f}"])
    n_obj = int(cm[:, :nc].sum())
    dung = int(np.trace(cm[:nc, :nc]))
    nham_mau = int(cm[:nc, :nc].sum() - dung)

    md = [
        "# Đánh giá model YOLO", "",
        f"- Model: `{tuong_doi(args.model)}`",
        f"- Dữ liệu: `{tuong_doi(args.data)}`, tập **{args.split}**",
        f"- Kích thước ảnh: {args.imgsz}, thiết bị: {args.device or 'tự chọn'}", "",
        "## Độ chính xác từng lớp", "",
        table(["Lớp", "Precision", "Recall", "mAP@0.5", "mAP@0.5:0.95"], rows), "",
        f"## Ở ngưỡng vận hành (độ tin cậy ≥ {args.conf_van_hanh}, ghép theo IoU ≥ 0.5)", "",
        f"{len(images)} ảnh, {n_obj} vật: nhận đúng màu **{dung}** ({dung / max(n_obj, 1) * 100:.1f}%), "
        f"nhầm màu {nham_mau}, bỏ sót {int(cm[nc, :nc].sum())}, nhận nhầm nền thành vật {int(cm[:nc, nc].sum())}.", "",
        "Ma trận nhầm lẫn (hàng = dự đoán, cột = thật):", "",
        table(["Dự đoán \\ Thật", *labels], [[labels[i], *[str(v) for v in cm[i]]] for i in range(nc + 1)]), "",
        table(["Lớp", "TP", "FP", "FN", "Precision", "Recall", "F1"], prf), "",
        f"Hình: `{cm_png}`", "",
        "## Tốc độ suy luận (mỗi ảnh)", "",
        table(["Tiền xử lý (ms)", "Suy luận (ms)", "Hậu xử lý (ms)", "Tổng (ms)", "≈ FPS"],
              [[f"{sp['preprocess']:.1f}", f"{sp['inference']:.1f}", f"{sp['postprocess']:.1f}",
                f"{sum(sp.values()):.1f}", f"{1000 / max(sum(sp.values()), 1e-6):.0f}"]]), "",
        "Ghi chú: `confusion_matrix.png` của ultralytics tính ở ngưỡng 0.001 (để tính mAP) nên cột "
        "background có số lớn; dùng hình ma trận nhầm lẫn ở ngưỡng vận hành phía trên cho báo cáo.",
    ]
    out_md = os.path.join(str(m.save_dir), "danh_gia.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    print(f"\nĐã ghi vào {m.save_dir}")


if __name__ == "__main__":
    main()
