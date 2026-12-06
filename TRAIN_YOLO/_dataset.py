"""Tiện ích dùng chung cho train.py / danh_gia.py."""
import os
import tempfile

import yaml


def data_yaml_tuyet_doi(path):
    """
    Ultralytics hiểu 'path' tương đối trong data.yaml theo thư mục đang chạy lệnh, không theo
    vị trí file data.yaml. Hàm này tạo bản sao data.yaml với 'path' tuyệt đối (tính từ thư mục
    chứa data.yaml) để chạy từ đâu cũng được.
    """
    path = os.path.abspath(path)
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    goc = data.get("path") or "."
    if not os.path.isabs(goc):
        data["path"] = os.path.normpath(os.path.join(os.path.dirname(path), goc))
    fd, tmp = tempfile.mkstemp(suffix="_data.yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
    return tmp
