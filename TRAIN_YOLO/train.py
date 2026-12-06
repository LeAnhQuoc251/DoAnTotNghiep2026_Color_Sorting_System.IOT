"""
Huấn luyện YOLO11 nhận diện sản phẩm theo màu (3 lớp: Blue, Green, Red).

Chạy (trong thư mục TRAIN_YOLO):
    py -3.12 train.py --data dataset/data.yaml
    py -3.12 train.py --data dataset/data.yaml --epochs 150 --model yolo11s.pt --device 0   (GPU)

Kết quả nằm trong runs/train/<tên>/: weights/best.pt, results.csv, results.png (đường loss,
mAP theo epoch), confusion_matrix.png, BoxPR_curve.png, BoxF1_curve.png...
Thêm --copy để chép best.pt sang WEB_YOLO/model/best.pt (bản cũ được đổi tên thành best_<ngày>.pt).

Cấu trúc dataset (định dạng YOLO, vd. xuất từ Roboflow):
    dataset/
      data.yaml          (xem data.yaml mẫu trong thư mục này)
      train/images, train/labels
      valid/images, valid/labels
      test/images,  test/labels    (không bắt buộc, dùng cho danh_gia.py)
"""
import argparse
import os
import shutil
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
WEB_MODEL = os.path.join(HERE, "..", "WEB_YOLO", "model", "best.pt")


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Huấn luyện YOLO11 phân loại màu sản phẩm")
    ap.add_argument("--data", required=True, help="đường dẫn data.yaml của dataset")
    ap.add_argument("--model", default="yolo11n.pt", help="model gốc (yolo11n.pt nhẹ nhất, chạy tốt trên CPU)")
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--imgsz", type=int, default=640, help="phải trùng IMG_SIZE trong WEB_YOLO/config.py")
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--device", default=None, help="cpu, 0 (GPU đầu tiên)...; bỏ trống để tự chọn")
    ap.add_argument("--name", default=None, help="tên lần huấn luyện (mặc định: ngày giờ)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--copy", action="store_true", help="chép best.pt sang WEB_YOLO/model/")
    args = ap.parse_args()

    from ultralytics import YOLO

    from _dataset import data_yaml_tuyet_doi

    name = args.name or datetime.now().strftime("%Y%m%d_%H%M")
    model = YOLO(args.model)
    model.train(
        data=data_yaml_tuyet_doi(args.data), epochs=args.epochs, imgsz=args.imgsz, batch=args.batch,
        device=args.device, project=os.path.join(HERE, "runs", "train"), name=name,
        seed=args.seed, deterministic=True, plots=True, patience=30,
        # Không đổi màu khi tăng cường dữ liệu: màu sắc chính là thứ cần phân loại
        hsv_h=0.0, hsv_s=0.3, hsv_v=0.3,
    )
    best = os.path.join(str(model.trainer.save_dir), "weights", "best.pt")
    print(f"\nXong. Model tốt nhất: {best}")
    print(f"Đánh giá: py -3.12 danh_gia.py --model \"{best}\" --data \"{args.data}\"")
    if args.copy:
        target = os.path.abspath(WEB_MODEL)
        if os.path.exists(target):
            backup = target.replace("best.pt", f"best_{datetime.now():%Y%m%d_%H%M}.pt")
            os.replace(target, backup)
            print(f"Đã đổi tên model cũ thành {backup}")
        shutil.copy2(best, target)
        print(f"Đã chép sang {target}")


if __name__ == "__main__":
    main()
