"""Pictures for the dashboard's demo mode and Overview fallback, from the latest recordings.

For every sample video: frontend/public/samples/<id>.jpg (camera picture) and
<id>_ai.jpg (a frame of the newest completed analysis). Also prints the
counts each recording found (people at once / vehicles seen) for demoData.js.

Usage: python scripts/make_demo_images.py
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "frontend" / "public" / "samples"
WIDTH = 640


def save(img, path: Path):
    h, w = img.shape[:2]
    img = cv2.resize(img, (WIDTH, int(round(h * WIDTH / w))), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 80])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DATA / "cctv.db")
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT * FROM sessions WHERE status='completed' AND has_replay=1 AND source_type='file' "
                       "ORDER BY finished_at DESC").fetchall()
    newest = {}
    for r in rows:
        newest.setdefault(r["video_id"], r)
    for meta_p in sorted((DATA / "videos").glob("s_*/meta.json")):
        vid = meta_p.parent.name
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        thumb = cv2.imread(str(meta_p.parent / "thumb.jpg"))
        if thumb is not None:
            save(thumb, OUT / f"{vid}.jpg")
        r = newest.get(vid)
        if r is None:
            print(f"{vid}: no recording")
            continue
        cap = cv2.VideoCapture(str(DATA / "sessions" / r["id"] / "annotated.mp4"))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * 0.4))
        ok, frame = cap.read()
        cap.release()
        if ok:
            save(frame, OUT / f"{vid}_ai.jpg")
        k = (json.loads(r["summary_json"] or "{}").get("kpis") or {})
        count = sum((k.get("types") or {}).values()) if meta["module"] == "parking" else k.get("peak_people")
        print(f"{vid} {meta['module']:8} count={count}  {meta['name']}")


if __name__ == "__main__":
    main()
