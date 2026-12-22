"""Behaviour flag detection from COCO pose keypoints.

Detects phone use, head-down and hand-raised behaviours using geometric
rules on the existing YOLOv8-pose keypoints. No additional model needed.
"""
from __future__ import annotations

import math

import numpy as np

# COCO keypoint indices
NOSE = 0
L_EYE, R_EYE = 1, 2
L_EAR, R_EAR = 3, 4
L_SH, R_SH = 5, 6
L_EL, R_EL = 7, 8
L_WR, R_WR = 9, 10
L_HIP, R_HIP = 11, 12

KP_CONF = 0.35

FLAG_TYPES = {
    "phone_ear":  {"label": "Phone at ear",      "experimental": False, "level": "warning"},
    "phone_use":  {"label": "Possible phone use", "experimental": True,  "level": "info"},
    "head_down":  {"label": "Head down",          "experimental": False, "level": "info"},
    "hand_raised": {"label": "Hand raised",       "experimental": True,  "level": "info"},
}

MIN_FRAMES = 4
MIN_DURATION = 1.0


def _vis(k, i):
    return k is not None and k[i, 2] >= KP_CONF


def _head_size(k, box):
    if k is not None and _vis(k, L_EAR) and _vis(k, R_EAR):
        return max(10.0, abs(float(k[L_EAR, 0] - k[R_EAR, 0])))
    if k is not None and _vis(k, L_EYE) and _vis(k, R_EYE):
        return max(10.0, abs(float(k[L_EYE, 0] - k[R_EYE, 0])) * 2.5)
    return max(10.0, float(box[3] - box[1]) * 0.15)


def _shoulder_y(k):
    if _vis(k, L_SH) and _vis(k, R_SH):
        return float(k[L_SH, 1] + k[R_SH, 1]) / 2
    if _vis(k, L_SH):
        return float(k[L_SH, 1])
    if _vis(k, R_SH):
        return float(k[R_SH, 1])
    return None


def detect_flags(k, box) -> set[str]:
    """Return the set of active flag types for one person."""
    if k is None:
        return set()
    flags: set[str] = set()
    hs = _head_size(k, box)
    sh_y = _shoulder_y(k)

    # --- phone at ear: wrist near the same-side ear ---
    for wrist, ear in ((L_WR, L_EAR), (R_WR, R_EAR)):
        if _vis(k, wrist) and _vis(k, ear):
            d = math.hypot(float(k[wrist, 0] - k[ear, 0]),
                           float(k[wrist, 1] - k[ear, 1]))
            if d < hs * 0.9:
                flags.add("phone_ear")

    # --- possible phone use: hand near face but not at ear ---
    if "phone_ear" not in flags and sh_y is not None:
        nose_y = float(k[NOSE, 1]) if _vis(k, NOSE) else None
        cx = float(box[0] + box[2]) / 2
        for wrist in (L_WR, R_WR):
            if _vis(k, wrist) and nose_y is not None:
                wy = float(k[wrist, 1])
                wx = float(k[wrist, 0])
                if wy < sh_y and wy > nose_y - hs * 0.5:
                    if abs(wx - cx) < hs * 1.8:
                        flags.add("phone_use")

    # --- head down: nose at or below shoulder level ---
    if _vis(k, NOSE) and sh_y is not None:
        nose_y = float(k[NOSE, 1])
        if nose_y > sh_y - hs * 0.2:
            flags.add("head_down")

    # --- hand raised: wrist clearly above head ---
    top_y = float(k[NOSE, 1]) if _vis(k, NOSE) else float(box[1] + (box[3] - box[1]) * 0.1)
    for wrist in (L_WR, R_WR):
        if _vis(k, wrist):
            if float(k[wrist, 1]) < top_y - hs * 0.6:
                flags.add("hand_raised")

    return flags


class _PersonState:
    __slots__ = ("active",)

    def __init__(self):
        self.active: dict[str, dict] = {}


class BehaviourFlagDetector:
    def __init__(self):
        self._ps: dict[int, _PersonState] = {}
        self.all_flags: list[dict] = []
        self.flag_counts: dict[str, int] = {k: 0 for k in FLAG_TYPES}

    def update(self, t: float, people: list[dict]) -> list[dict]:
        """Check all tracked people for behaviour flags.

        *people*: list of dicts with keys ``id``, ``kpts``, ``box``, ``label``.
        Returns a list of new flag events (compatible with the event system).
        """
        events: list[dict] = []
        seen: set[int] = set()

        for p in people:
            tid = p["id"]
            seen.add(tid)
            if tid not in self._ps:
                self._ps[tid] = _PersonState()
            ps = self._ps[tid]
            current = detect_flags(p.get("kpts"), p["box"])
            who = p.get("label", f"Person {tid}")

            for ftype, info in FLAG_TYPES.items():
                if ftype in current:
                    if ftype not in ps.active:
                        ps.active[ftype] = {"start": t, "frames": 1, "emitted": False, "who": who}
                    else:
                        ps.active[ftype]["frames"] += 1
                        ps.active[ftype]["who"] = who
                    st = ps.active[ftype]
                    dur = t - st["start"]
                    if not st["emitted"] and st["frames"] >= MIN_FRAMES and dur >= MIN_DURATION:
                        st["emitted"] = True
                        self.flag_counts[ftype] += 1
                        events.append({
                            "t": t, "category": "behaviour", "type": "behaviour_flag",
                            "subject": who, "zone": None, "level": info["level"],
                            "message": f"{who}: {info['label']}",
                            "flag_type": ftype, "flag_label": info["label"],
                            "experimental": info["experimental"], "person_id": tid,
                        })
                else:
                    self._close_flag(ps, ftype, t)

            # update label for active flags
            for st in ps.active.values():
                st["who"] = who

        for tid in list(self._ps):
            if tid not in seen:
                ps = self._ps.pop(tid)
                for ftype in list(ps.active):
                    self._close_flag(ps, ftype, t)

        return events

    def _close_flag(self, ps: _PersonState, ftype: str, t: float):
        st = ps.active.pop(ftype, None)
        if st is None:
            return
        if st["emitted"]:
            info = FLAG_TYPES[ftype]
            self.all_flags.append({
                "id": f"f_{id(st)}_{int(st['start'] * 100)}",
                "start": round(st["start"], 2),
                "end": round(t, 2),
                "person": st["who"],
                "type": info["label"],
                "flag_type": ftype,
                "experimental": info["experimental"],
            })

    def active_flags_for(self, tid: int) -> list[str]:
        """Labels of currently active (emitted) flags for a person."""
        ps = self._ps.get(tid)
        if ps is None:
            return []
        return [FLAG_TYPES[ft]["label"] for ft, st in ps.active.items() if st["emitted"]]

    def flags_summary(self) -> list[dict]:
        return [{"key": k, "label": v["label"], "count": self.flag_counts[k],
                 "experimental": v["experimental"]} for k, v in FLAG_TYPES.items()]

    def completed_flags(self) -> list[dict]:
        return list(self.all_flags)
