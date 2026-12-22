"""Build a labelling set for posture accuracy: person crops from the employee demo videos.

Frames are sampled every --every seconds, people are detected with a strong
reference pose model at high resolution, and every person is tiled into
numbered contact sheets. Labels are then written to tests/posture_gt.json
(see scripts/posture_eval.py) and every pipeline variant is scored on them.

Usage: python scripts/posture_gt.py --weights models/candidates/yolo26m-pose.pt --out <dir>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VIDEOS = ROOT / "data" / "videos"
CELL_W, CELL_H, COLS, ROWS = 200, 260, 8, 4


def employee_videos():
    for d in sorted(VIDEOS.iterdir()):
        meta = d / "meta.json"
        if meta.exists():
            m = json.loads(meta.read_text(encoding="utf-8"))
            if m.get("module") == "employee":
                yield d.name, d / "video.mp4", m


def read_at(cap, t):
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
    ok, f = cap.read()
    return f if ok else None


def cell(frame, box, idx):
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    cx1, cy1 = int(max(0, x1 - 0.25 * bw)), int(max(0, y1 - 0.12 * bh))
    cx2, cy2 = int(min(W, x2 + 0.25 * bw)), int(min(H, y2 + 0.12 * bh))
    crop = frame[cy1:cy2, cx1:cx2].copy()
    cv2.rectangle(crop, (int(x1 - cx1), int(y1 - cy1)), (int(x2 - cx1), int(y2 - cy1)), (0, 255, 0), 2)
    ch, cw = crop.shape[:2]
    r = min((CELL_W - 4) / cw, (CELL_H - 24) / ch)
    crop = cv2.resize(crop, (max(1, int(cw * r)), max(1, int(ch * r))), interpolation=cv2.INTER_AREA)
    out = np.full((CELL_H, CELL_W, 3), 40, np.uint8)
    ox = (CELL_W - crop.shape[1]) // 2
    out[22:22 + crop.shape[0], ox:ox + crop.shape[1]] = crop
    cv2.putText(out, str(idx), (4, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 255), 2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", required=True)
    ap.add_argument("--imgsz", type=int, default=1280)
    ap.add_argument("--every", type=float, default=2.0)
    ap.add_argument("--conf", type=float, default=0.35)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    from ultralytics import YOLO

    model = YOLO(a.weights)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    items, cells = [], []
    for vid, path, meta in employee_videos():
        cap = cv2.VideoCapture(str(path))
        dur = float(meta.get("duration") or 0)
        t = a.every / 2
        first = True
        while t < dur - 0.2:
            f = read_at(cap, t)
            if f is None:
                break
            r = model.predict(f, imgsz=a.imgsz, conf=a.conf, verbose=False)[0]
            boxes = r.boxes.xyxy.cpu().numpy() if r.boxes is not None else np.zeros((0, 4))
            confs = r.boxes.conf.cpu().numpy() if r.boxes is not None else np.zeros((0,))
            if first:
                vis = f.copy()
                for b in boxes:
                    cv2.rectangle(vis, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (0, 255, 0), 2)
                s = 1400 / vis.shape[1]
                cv2.imwrite(str(out / f"scene_{vid}.jpg"), cv2.resize(vis, None, fx=s, fy=s))
                first = False
            for b, c in zip(boxes, confs):
                idx = len(items)
                items.append({"idx": idx, "video": vid, "t": round(t, 2),
                              "box": [round(float(v), 1) for v in b], "conf": round(float(c), 3),
                              "W": f.shape[1], "H": f.shape[0]})
                cells.append(cell(f, b, idx))
            t += a.every
        cap.release()
        print(vid, meta.get("name"), "people so far:", len(items), flush=True)
    per = COLS * ROWS
    for s in range(0, len(cells), per):
        chunk = cells[s:s + per]
        while len(chunk) < per:
            chunk.append(np.full((CELL_H, CELL_W, 3), 40, np.uint8))
        rows = [np.hstack(chunk[r * COLS:(r + 1) * COLS]) for r in range(ROWS)]
        cv2.imwrite(str(out / f"sheet_{s // per:03d}.jpg"), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 88])
    (out / "items.json").write_text(json.dumps(items, indent=1), encoding="utf-8")
    print("items:", len(items), "sheets:", (len(cells) + per - 1) // per, "->", out)


if __name__ == "__main__":
    main()
