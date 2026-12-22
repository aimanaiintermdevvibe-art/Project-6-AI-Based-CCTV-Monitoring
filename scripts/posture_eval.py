"""Score posture / walking accuracy of the real pipeline against hand labels.

Ground truth: tests/posture_gt.json, a list of {video, t, box, label} where label
is sitting | standing | walking | upright (standing or walking both accepted) |
ignore. Each video is run through the real Session pipeline (detector, tracker,
zones); the analyzer inputs are cached, so changes to the posture logic can be
re-scored in seconds with the same detections (--cache DIR).

Usage: python scripts/posture_eval.py --model models/person_pose_480.onnx [--fps 10]
       [--cache DIR] [--videos s_xxx ...] [--set key=value ...] [--errors]
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import shutil
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REAL_DATA = ROOT / "data"
TMP = Path(tempfile.gettempdir()) / f"cctv_eval_data_{os.getpid()}"
os.environ["CCTV_DATA"] = str(TMP)
TMP.mkdir(parents=True, exist_ok=True)
shutil.copytree(REAL_DATA / "zones", TMP / "zones", dirs_exist_ok=True)
if (REAL_DATA / "employees.json").exists():
    shutil.copy(REAL_DATA / "employees.json", TMP / "employees.json")
sys.path.insert(0, str(ROOT / "backend"))

import numpy as np  # noqa: E402

from app import config, employee  # noqa: E402
from app import employees as employees_mod  # noqa: E402
from app import zones as zones_mod  # noqa: E402
from app.db import get_db  # noqa: E402
from app.models import _Locked, hub  # noqa: E402
from app.sessions import Session  # noqa: E402

GT_PATH = ROOT / "tests" / "posture_gt.json"


def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


class EvalSession(Session):
    def _publish(self, msg, jpg):
        pass

    def _broadcast(self, text=None, jpg=None):
        pass


def video_meta(vid):
    meta = json.loads((REAL_DATA / "videos" / vid / "meta.json").read_text(encoding="utf-8"))
    return {**meta, "id": vid, "path": str(REAL_DATA / "videos" / vid / "video.mp4")}


def record(vid: str, settings: dict) -> dict:
    """Run the full pipeline once and keep every analyzer input."""
    video = video_meta(vid)
    sid = f"eval-{vid}-{int(time.time() * 1000)}"
    get_db().create_session({"id": sid, "module": "employee", "source_type": "file", "video_id": vid,
                             "video_name": video.get("name"), "status": "starting", "created_at": time.time()})
    s = EvalSession(sid, "employee", "file", video, settings, vid)
    frames = []
    orig = employee.EmployeeAnalyzer.update

    def update(self, t, xyxy, ids, kpts):
        frames.append((t, np.array(xyxy, np.float32), np.array(ids), None if kpts is None else np.array(kpts)))
        return orig(self, t, xyxy, ids, kpts)

    employee.EmployeeAnalyzer.update = update
    try:
        s._run_analysis()
    finally:
        employee.EmployeeAnalyzer.update = orig
    if s.status == "error":
        raise RuntimeError(s.error)
    return {"frames": frames, "size": (s.width, s.height)}


def replay(vid: str, rec: dict, settings: dict, stride: int = 1) -> list:
    """Feed cached detections through a fresh EmployeeAnalyzer (current code).

    stride > 1 uses only every n-th frame, like a slow PC that has to skip frames."""
    pw, ph = rec["size"]
    zones_cfg = zones_mod.load(vid)
    pz = zones_mod.to_pixels(zones_cfg, pw, ph)
    roster = employees_mod.load()
    desk_emp = employees_mod.desk_assignments(zones_cfg.get("workstations", []), roster)
    ana = employee.EmployeeAnalyzer(pz, settings, (pw, ph), roster, desk_emp)
    W = int(video_meta(vid).get("width") or pw)
    scale = W / pw
    log = []
    for t, xyxy, ids, kpts in rec["frames"][::stride]:
        ana.update(t, xyxy, ids, kpts)
        rows = []
        for i, tid in enumerate(ids.tolist()):
            tr = ana.tracks[tid]
            rows.append({"id": tid, "box": [float(v) * scale for v in xyxy[i]], "posture": tr.posture,
                         "activity": tr.activity, "raw": tr.raw[-1][1] if tr.raw else None,
                         "speed": round(tr.speed, 3), "zone": tr.zone,
                         "kp": None if kpts is None else kpts[i],
                         "pbox": xyxy[i]})
        log.append((t, rows))
    return log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="ONNX pose model")
    ap.add_argument("--fps", type=float, default=None)
    ap.add_argument("--cache", default=None, help="folder for cached detections")
    ap.add_argument("--videos", nargs="*", default=None)
    ap.add_argument("--set", nargs="*", default=[])
    ap.add_argument("--errors", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--stride", type=int, default=1, help="use every n-th frame (simulates a slower PC)")
    ap.add_argument("--shift", type=float, default=0.0, help="compare labels this many seconds later (lag test)")
    a = ap.parse_args()

    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    overrides = {"realtime": False}
    if a.fps:
        overrides["analysis_fps"] = a.fps
    for kv in a.set:
        k, v = kv.split("=", 1)
        overrides[k] = json.loads(v) if v[:1] in "0123456789-[{tf\"" else v
    settings = config.merged_settings(overrides)
    cache = Path(a.cache) if a.cache else None
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
    loaded = False

    by_vid = defaultdict(list)
    for g in gt:
        if (REAL_DATA / "videos" / g["video"]).exists():     # labels of removed samples are kept
            by_vid[g["video"]].append(g)
    vids = a.videos or sorted(by_vid)
    conf = Counter()
    per_vid = {}
    errors = []
    flicker = [0, 0.0]      # label changes, person-seconds
    t0 = time.time()
    tag = f"{Path(a.model).stem}_{settings['analysis_fps']:g}"
    for vid in vids:
        cf = cache / f"{tag}_{vid}.pkl" if cache else None
        if cf and cf.exists():
            rec = pickle.loads(cf.read_bytes())
        else:
            if not loaded:
                from app.inference import YoloModel
                hub.pose = _Locked(YoloModel(Path(a.model), pose=True, prefer="onnxruntime"))
                loaded = True
            rec = record(vid, settings)
            if cf:
                cf.write_bytes(pickle.dumps(rec))
        log = replay(vid, rec, settings, a.stride)
        # stability: label changes per person-minute (people seen at least 3 s)
        last, seen_t, changes = {}, defaultdict(float), 0
        prev_t = None
        for t, rows in log:
            dt = 0.0 if prev_t is None else min(1.0, t - prev_t)
            prev_t = t
            for r in rows:
                seen_t[r["id"]] += dt
                if r["id"] in last and last[r["id"]] != r["posture"]:
                    changes += 1
                last[r["id"]] = r["posture"]
        flicker[0] += changes
        flicker[1] += sum(v for v in seen_t.values() if v >= 3.0)
        times = np.array([t for t, _ in log])
        ok = n = miss = 0
        for g in by_vid[vid]:
            if g["label"] == "ignore":
                continue
            j = int(np.argmin(np.abs(times - g["t"]))) if len(times) else -1
            rows = log[j][1] if j >= 0 and abs(times[j] - g["t"]) < 0.25 else []
            best = max(rows, key=lambda r: iou(r["box"], g["box"]), default=None)
            n += 1
            if best is None or iou(best["box"], g["box"]) < 0.3:
                miss += 1
                conf[(g["label"], "missed")] += 1
                errors.append((vid, g["t"], g.get("idx"), g["label"], "missed", None))
                continue
            if a.shift:
                # the same person's label a little later (how late do labels follow?)
                k = int(np.argmin(np.abs(times - (g["t"] + a.shift))))
                later = next((r for r in log[k][1] if r["id"] == best["id"]), None)
                best = later or best
            pred = best["posture"]
            good = pred == g["label"] or (g["label"] == "upright" and pred in ("standing", "walking"))
            ok += good
            conf[(g["label"], pred)] += 1
            if not good:
                errors.append((vid, g["t"], g.get("idx"), g["label"], pred, best))
        per_vid[vid] = (ok, n, miss)
        if not a.quiet:
            print(f"{vid}: {ok}/{n} correct ({100 * ok / max(1, n):.1f}%), missed {miss}", flush=True)
    tot_ok = sum(v[0] for v in per_vid.values())
    tot_n = sum(v[1] for v in per_vid.values())
    tot_miss = sum(v[2] for v in per_vid.values())
    print(f"TOTAL {tot_ok}/{tot_n} = {100 * tot_ok / max(1, tot_n):.1f}%  (missed people: {tot_miss})"
          f"  label changes/person-min: {60 * flicker[0] / max(1.0, flicker[1]):.2f}"
          f"  [{tag}, stride {a.stride}, {time.time() - t0:.0f}s]")
    labels = ["sitting", "standing", "walking", "upright"]
    preds = ["sitting", "standing", "walking", "missed"]
    print("gt \\ pred   " + "".join(f"{p:>10}" for p in preds))
    for l in labels:
        print(f"{l:<12}" + "".join(f"{conf[(l, p)]:>10}" for p in preds))
    if a.errors:
        print("errors (video, t, idx, gt, pred, speed, zone, raw):")
        for vid, t, idx, l, p, best in errors:
            extra = f"{best['speed']:.2f} {best['zone']} {best['raw']}" if best else ""
            print(f"  {vid} t={t:5.1f} #{idx} gt={l:<9} pred={p:<9} {extra}")


if __name__ == "__main__":
    main()
