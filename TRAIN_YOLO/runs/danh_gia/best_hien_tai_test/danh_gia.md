# Đánh giá model YOLO

- Model: `WEB_YOLO/model/best.pt`
- Dữ liệu: `TRAIN_YOLO/dataset/PLMS.03/data.yaml`, tập **test**
- Kích thước ảnh: 640, thiết bị: cpu

## Độ chính xác từng lớp

| Lớp | Precision | Recall | mAP@0.5 | mAP@0.5:0.95 |
|---|---|---|---|---|
| Blue | 0.999 | 1.000 | 0.995 | 0.988 |
| Green | 0.996 | 1.000 | 0.995 | 0.995 |
| Red | 0.996 | 1.000 | 0.995 | 0.991 |
| **Tất cả** | 0.997 | 1.000 | 0.995 | 0.991 |

## Ở ngưỡng vận hành (độ tin cậy ≥ 0.5, ghép theo IoU ≥ 0.5)

93 ảnh, 94 vật: nhận đúng màu **94** (100.0%), nhầm màu 0, bỏ sót 0, nhận nhầm nền thành vật 3.

Ma trận nhầm lẫn (hàng = dự đoán, cột = thật):

| Dự đoán \ Thật | Blue | Green | Red | Nền |
|---|---|---|---|---|
| Blue | 32 | 0 | 0 | 1 |
| Green | 0 | 31 | 0 | 2 |
| Red | 0 | 0 | 31 | 0 |
| Nền | 0 | 0 | 0 | 0 |

| Lớp | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| Blue | 32 | 1 | 0 | 0.970 | 1.000 | 0.985 |
| Green | 31 | 2 | 0 | 0.939 | 1.000 | 0.969 |
| Red | 31 | 0 | 0 | 1.000 | 1.000 | 1.000 |

Hình: `ma_tran_nham_lan_nguong_0.5.png`

## Tốc độ suy luận (mỗi ảnh)

| Tiền xử lý (ms) | Suy luận (ms) | Hậu xử lý (ms) | Tổng (ms) | ≈ FPS |
|---|---|---|---|---|
| 1.8 | 58.3 | 0.4 | 60.5 | 17 |

Ghi chú: `confusion_matrix.png` của ultralytics tính ở ngưỡng 0.001 (để tính mAP) nên cột background có số lớn; dùng hình ma trận nhầm lẫn ở ngưỡng vận hành phía trên cho báo cáo.
