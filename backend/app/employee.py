"""Employee activity monitoring: posture, movement, idle and workstation presence."""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .behaviour_flags import BehaviourFlagDetector
from .employees import initials, short_name
from .zones import PixelZones

ACTIVITIES = ("sitting", "standing", "walking", "idle")
LABEL = {"sitting": "Sitting", "standing": "Standing", "walking": "Walking", "idle": "Idle"}

# COCO keypoint indices
NOSE, L_SH, R_SH, L_EL, R_EL, L_WR, R_WR = 0, 5, 6, 7, 8, 9, 10
L_HIP, R_HIP, L_KNEE, R_KNEE, L_ANK, R_ANK = 11, 12, 13, 14, 15, 16
KP_CONF = 0.35
KP_LEG = 0.50
MOTION_KPTS = (NOSE, L_SH, R_SH, L_WR, R_WR, L_EL, R_EL)


def _angle(a, b, c) -> float:
    """Angle ABC in degrees."""
    ba, bc = a - b, c - b
    n = np.linalg.norm(ba) * np.linalg.norm(bc)
    if n < 1e-6:
        return 180.0
    return math.degrees(math.acos(float(np.clip(np.dot(ba, bc) / n, -1.0, 1.0))))


@dataclass
class PersonTrack:
    id: int
    first_seen: float
    last_seen: float
    box: np.ndarray
    kpts: np.ndarray | None = None
    hist: deque = field(default_factory=lambda: deque(maxlen=900))      # (t, cx, cy, h, rel_kpts)
    raw: deque = field(default_factory=lambda: deque(maxlen=60))        # (t, posture)
    geo: deque = field(default_factory=lambda: deque(maxlen=120))       # (t, top, h, cx, bottom, feet_visible)
    scale: float = 0.0                              # estimated standing body height in pixels
    body: str | None = None                         # sitting | standing, held until evidence changes it
    body_since: float = 0.0
    move_since: float | None = None                 # moving fast enough to walk since
    stop_since: float | None = None                 # slow enough to stop walking since
    posture: str = "standing"
    posture_since: float = 0.0
    activity: str = "standing"
    activity_since: float = 0.0
    idle_since: float | None = None
    durations: dict = field(default_factory=lambda: {a: 0.0 for a in ACTIVITIES})
    zone: str | None = None
    zone_counts: dict = field(default_factory=dict)
    zone_time: dict = field(default_factory=dict)   # seconds spent in each workstation zone
    employee: str | None = None                     # employee id once identified at a desk
    seat_time: float = 0.0                          # seconds spent in the usual seat of that desk's employee
    restricted_seen: set = field(default_factory=set)
    speed: float = 0.0
    still_cache: tuple | None = None                # (t, margin, result) of the last stillness check


@dataclass
class EmpStats:
    """Everything known about one employee during the session."""
    id: str
    code: str
    name: str
    role: str
    department: str
    desk_id: str
    desk_name: str
    durations: dict = field(default_factory=lambda: {a: 0.0 for a in ACTIVITIES})
    act_segments: list = field(default_factory=list)   # [start, end, activity]
    first_seen: float | None = None
    last_seen: float | None = None
    track: int | None = None
    seat: tuple | None = None      # usual position at the desk: (cx, cy, box height), learned slowly
    swap_time: float = 0.0         # how long another person has matched the seat better


@dataclass
class DeskState:
    id: str
    name: str
    employee_id: str | None = None
    state: str = "unknown"        # unknown | present | away
    since: float = 0.0
    occupied_since: float | None = None
    empty_since: float | None = None
    occupant: int | None = None
    present_total: float = 0.0
    away_total: float = 0.0
    idle_total: float = 0.0
    breaks: int = 0
    ever_present: bool = False    # the employee has been at this desk at least once
    segments: list = field(default_factory=list)  # [start, end, "present"|"away"|"idle"]


IDENTIFY_AFTER = 1.5   # seconds at a workstation before a person takes that desk's employee name
STILL_BIN = 0.5        # seconds: positions are averaged per step before checking for movement
IDLE_EXIT_MARGIN = 1.5  # an idle person must move 1.5x the idle threshold to become active again
SWAP_AFTER = 0.6       # seconds before a name moves to the person who now sits in the employee's seat
SEAT_MATCH = 0.35      # box distance (in box heights) that counts as "in the usual seat"
SEAT_LEFT = 0.50       # box distance at which the named person has clearly left the seat
SEAT_MEMORY = 20.0     # seconds after the employee was last seen during which only the seat gives the name

# reaction times (seconds of video): shorter reacts sooner, longer flickers less
POSTURE_WINDOW = 0.8   # recent evidence considered for a sitting / standing change
POSTURE_HOLD = 0.1     # the new posture must be seen for at least this long
POSTURE_SHARE = 0.4    # ... in at least this share of the recent frames
RISE_GAP = 1.0         # standing up / sitting down: compare with the position this long ago
RISE_NOW = 0.3         # ... using the last this-many seconds
SPEED_SPAN = (0.8, 1.3)  # walking speed: movement since this long ago
PEER_RISE = 0.75       # head this many shoulder widths above a seated person in the same row -> standing
PEER_ROW = 0.7         # same row: box bottoms (desk / partition edge) within this many shoulder widths
GAIT_RANGE = 0.06      # stepping: the distance between the feet changes this much (body heights) within 1 s
GAIT_SPEED = 0.35      # ... then a slow walk counts from this share of the walking speed
WALK_START = 0.15      # fast enough for this long -> walking
WALK_STOP = 0.15       # slow enough for this long -> no longer walking
# (tuned on the labelled demo frames: shorter measuring windows than RISE_GAP / SPEED_SPAN cost accuracy)


def _seat_dist(box, seat) -> float:
    """Distance between a box and a learned seat position, in seat box heights (+ size change)."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    h = max(10.0, float(box[3] - box[1]))
    sh = max(10.0, seat[2])
    return (abs(cx - seat[0]) + abs(cy - seat[1])) / sh + abs(math.log(h / sh))


class EmployeeAnalyzer:
    def __init__(self, zones: PixelZones, settings: dict, frame_size: tuple[int, int] | None = None,
                 roster: list[dict] | None = None, desk_employees: dict[str, str] | None = None):
        self.z = zones
        self.s = settings
        self.frame_w = frame_size[0] if frame_size else None
        self.frame_h = frame_size[1] if frame_size else None
        self.t_start: float | None = None
        self.tracks: dict[int, PersonTrack] = {}
        desk_employees = desk_employees or {}
        self.desks = [DeskState(w.id, w.name, desk_employees.get(w.id)) for w in zones.workstations]
        self.desk_by_id = {d.id: d for d in self.desks}
        people = {e["id"]: e for e in (roster or [])}
        self.emps: dict[str, EmpStats] = {}
        for d in self.desks:
            e = people.get(d.employee_id)
            if e:
                self.emps[e["id"]] = EmpStats(e["id"], e.get("code", ""), e["name"], e.get("role", ""),
                                              e.get("department", ""), d.id, d.name)
        self.t_prev: float | None = None
        self.series: list[dict] = []
        self._next_sample = 0.0
        self.peak_people = 0
        self.archive: dict[int, dict] = {}   # people who left the view (for statistics)
        self._frame_ids: set = set()
        self.flags = BehaviourFlagDetector()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _vis(k, i):
        return k is not None and k[i, 2] >= KP_CONF

    def _torso(self, k):
        pts = [k[i, :2] for i in (L_SH, R_SH, L_HIP, R_HIP) if k[i, 2] >= KP_CONF]
        return np.mean(pts, axis=0) if len(pts) >= 2 else None

    # ------------------------------------------------------------------ posture
    # Sitting and standing look identical from the chest up, so a single frame only
    # decides when the legs show it. Otherwise the posture is kept, changed only by
    # the person visibly standing up / sitting down, and new people get a prior from
    # the scene (inside a workstation zone: sitting; elsewhere: standing).
    def _prior(self, box, in_desk: bool, t: float) -> str:
        if in_desk:
            return "sitting"
        if self.frame_w and self.frame_h and t - self.t_start > 1.0:
            m = 0.02
            if (box[0] <= m * self.frame_w or box[2] >= (1 - m) * self.frame_w
                    or box[1] <= m * self.frame_h or box[3] >= (1 - m) * self.frame_h):
                return "standing"    # walked into the picture
        if self.z.workstations:
            return "sitting" if self.s.get("hidden_legs", "auto") == "sitting" else "standing"
        x1, y1, x2, y2 = box
        aspect = (y2 - y1) / max(1.0, x2 - x1)
        if self.s.get("hidden_legs") in ("sitting", "standing"):
            return self.s["hidden_legs"]
        return "standing" if aspect >= 1.6 else "sitting"

    @staticmethod
    def _leg_evidence(box, k):
        """'sitting' / 'standing' when the hips and legs show it clearly, else None."""
        if k is None:
            return None
        sh = [i for i in (L_SH, R_SH) if k[i, 2] >= KP_CONF]
        hips = [i for i in (L_HIP, R_HIP) if k[i, 2] >= 0.5]
        if not sh or not hips:
            return None
        sh_mid = k[sh, :2].mean(0)
        hp_mid = k[hips, :2].mean(0)
        torso = float(np.linalg.norm(sh_mid - hp_mid))
        if torso < 4 or hp_mid[1] <= sh_mid[1]:
            return None
        s, hip, knee, ank = max(((L_SH, L_HIP, L_KNEE, L_ANK), (R_SH, R_HIP, R_KNEE, R_ANK)),
                                key=lambda q: k[q[2], 2] + k[q[3], 2])
        hip_pt = k[hip, :2] if k[hip, 2] >= 0.5 else hp_mid
        sh_pt = k[s, :2] if k[s, 2] >= KP_CONF else sh_mid
        knee_ok = k[knee, 2] >= KP_LEG
        ank_ok = knee_ok and k[ank, 2] >= KP_LEG
        thigh = (k[knee, 1] - hip_pt[1]) / torso          # knee below the hip, in torso lengths
        hip_ang = _angle(sh_pt, hip_pt, k[knee, :2])
        knee_ang = _angle(hip_pt, k[knee, :2], k[ank, :2]) if ank_ok else None
        if knee_ok:
            if thigh < 0.45 and (hip_ang < 140 or (knee_ang is not None and knee_ang < 140)):
                return "sitting"
            if (ank_ok and knee_ang >= 155 and hip_ang >= 155 and thigh >= 0.55
                    and (k[ank, 1] - hip_pt[1]) / torso >= 1.15):
                return "standing"
        # straight thighs below the hips while the lower legs are hidden (desk, counter)
        below = (box[3] - hp_mid[1]) / torso
        if (max(k[i, 2] for i in hips) >= 0.8 and below >= 0.3 and thigh >= 0.5 and hip_ang >= 155
                and (knee_ang is None or knee_ang >= 150)):
            return "standing"
        return None

    def _peer_evidence(self, tid: int, peers: list):
        """'standing' when this person's head is clearly above a seated person in the same row.

        People behind the same desk / partition line are at about the same distance
        from the camera (similar shoulder width) and their boxes end at that edge, so a
        much higher head there belongs to someone standing. Comparing across rows is
        not reliable: seated people further back look just as high (checked on the
        labelled demo frames: seated people in one row differ by at most 0.62
        shoulder widths, standing ones are 0.8 - 1.6 higher).
        """
        me = next((p for p in peers if p[0] == tid), None)
        if me is None or me[3] is None:
            return None
        for oid, top, bottom, w in peers:
            if oid == tid or w is None or not 0.7 <= me[3] / max(w, 1.0) <= 1.43:
                continue
            mw = (w + me[3]) / 2
            if abs(bottom - me[2]) > PEER_ROW * mw:
                continue
            other = self.tracks.get(oid)
            if other is not None and other.body == "sitting" and (top - me[1]) / mw >= PEER_RISE:
                return "standing"
        return None

    def _height_change(self, tr: PersonTrack, t: float):
        """'standing' / 'sitting' when the person stood up / sat down on the spot.

        Compares the last 0.3 s with the person's position 1-6 s earlier: standing
        up lifts the shoulders and the top of the box (or, seen from above, makes
        the box much taller over fixed feet); sitting down does the opposite and
        also lowers the hips, which bending over a desk does not.
        """
        if tr.body is None:
            return None
        now = [g for g in tr.geo if t - g[0] <= RISE_NOW]
        ref = [g for g in tr.geo if max(tr.body_since + 0.3, t - 6.0) <= g[0] <= t - RISE_GAP]
        if len(now) < 2 or len(ref) < 3:
            return None
        med = lambda rows, i: float(np.median([r[i] for r in rows]))  # noqa: E731
        S, h_ref, h_now = med(ref, 8), med(ref, 2), med(now, 2)
        if abs(med(now, 3) - med(ref, 3)) > 0.35 * S:
            return None                              # moved away: walking, not standing up
        d_sh = med(ref, 6) - med(now, 6)             # shoulders moved up (+) / down (-)
        d_top = med(ref, 1) - med(now, 1)
        bottom_fixed = abs(med(now, 4) - med(ref, 4)) <= 0.25 * h_ref   # a small step is normal
        hips_now = [g[7] for g in now if g[7] is not None]
        hips_ref = [g[7] for g in ref if g[7] is not None]
        if tr.body == "sitting":
            if d_sh >= 0.15 * S and d_top >= 0.12 * S and h_now >= 0.8 * h_ref:
                return "standing"
            if h_now >= 1.25 * h_ref and bottom_fixed and d_top >= 0.15 * h_ref and d_sh >= 0.06 * S:
                return "standing"
            return None
        if len(hips_now) >= 2 and len(hips_ref) >= 3 and np.median(hips_now) - np.median(hips_ref) < 0.08 * S:
            return None                              # hips stayed up: bending forward, not sitting
        if d_sh <= -0.16 * S and d_top <= -0.12 * S and h_now <= 1.05 * h_ref:
            return "sitting"
        if h_now <= 0.8 * h_ref and bottom_fixed and d_top <= -0.15 * h_ref and d_sh <= -0.06 * S:
            return "sitting"
        return None

    def _anchor(self, box, k):
        # shoulders are the most reliably visible joints at a desk; hips behind a desk
        # flicker in and out, which would make a torso-based anchor jump
        if k is not None and k[L_SH, 2] >= KP_CONF and k[R_SH, 2] >= KP_CONF:
            return (k[L_SH, :2] + k[R_SH, :2]) / 2
        c = self._torso(k) if k is not None else None
        if c is None:
            c = np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2], np.float32)
        return c

    def _rel_kpts(self, k, center, h):
        if k is None:
            return None
        rel = np.full((len(MOTION_KPTS), 3), np.nan, np.float32)
        for j, i in enumerate(MOTION_KPTS):
            if k[i, 2] >= KP_CONF:
                rel[j, 0] = (k[i, 0] - center[0]) / h
                rel[j, 1] = (k[i, 1] - center[1]) / h
                rel[j, 2] = 1.0
        return rel

    @staticmethod
    def _body_scale(box, k, sitting: bool) -> float:
        """Standing body height in pixels, also when the legs are hidden behind a desk."""
        h = float(box[3] - box[1])
        s = h
        if k is None:
            return 2.0 * h if sitting else h
        sh_ok = min(k[L_SH, 2], k[R_SH, 2]) >= 0.5
        if sh_ok:
            s = max(s, abs(float(k[L_SH, 0] - k[R_SH, 0])) / 0.28)    # shoulder width (front view)
        if sh_ok and min(k[L_HIP, 2], k[R_HIP, 2]) >= 0.5:
            torso = float(np.linalg.norm((k[L_SH, :2] + k[R_SH, :2]) / 2 - (k[L_HIP, :2] + k[R_HIP, :2]) / 2))
            s = max(s, torso / 0.30)
        elif sitting:
            s = max(s, 2.0 * h)          # head to desk is about half the standing height
        return s

    @staticmethod
    def _stepping(tr: PersonTrack, t: float):
        """True when the feet visibly alternate (a stride), False when visible and still,
        None when the feet are not seen well enough to tell."""
        gaps = [g[9] for g in tr.geo if t - g[0] <= 1.0 and g[9] is not None]
        if len(gaps) < 3 or tr.scale <= 0:
            return None
        return (max(gaps) - min(gaps)) / tr.scale >= GAIT_RANGE

    def _speed(self, tr: PersonTrack, t: float) -> float:
        """Movement over the ground in body heights per second (about the last second).

        Sideways movement of the shoulders, plus forward / backward movement of the
        feet when they are visible. Up / down movement of the upper body (sitting
        down, standing up, leaning) is not walking.
        """
        if tr.scale <= 0:
            return 0.0
        now = [g for g in tr.geo if t - g[0] <= 0.3]
        old = [g for g in tr.geo if SPEED_SPAN[0] <= t - g[0] <= SPEED_SPAN[1]]
        if not old:
            old = [g for g in tr.geo if t - g[0] >= min(0.4, SPEED_SPAN[0])][:3]
        if not now or not old:
            return tr.speed
        dt = float(np.mean([g[0] for g in now]) - np.mean([g[0] for g in old]))
        if dt < 0.25:
            return tr.speed
        dx = float(np.median([g[3] for g in now]) - np.median([g[3] for g in old]))
        dy = 0.0
        if all(g[5] for g in now) and all(g[5] for g in old):
            dy = float(np.median([g[4] for g in now]) - np.median([g[4] for g in old]))
        return math.hypot(dx, dy) / tr.scale / dt

    def _is_still(self, tr: PersonTrack, t: float, window: float, margin: float = 1.0) -> bool:
        """True when the body and key joints barely moved during `window` seconds.

        Positions are first averaged per STILL_BIN step, so frame-to-frame keypoint
        jitter (e.g. arms folded under the head) does not count as movement, while
        real movement (writing, typing, turning) still does.
        """
        if t - tr.first_seen < window:
            return False
        if tr.still_cache is not None and t - tr.still_cache[0] < 0.25 and tr.still_cache[1] == margin:
            return tr.still_cache[2]
        val = self._still(tr, t, window, margin)
        tr.still_cache = (t, margin, val)
        return val

    def _still(self, tr: PersonTrack, t: float, window: float, margin: float = 1.0) -> bool:
        items = [it for it in tr.hist if t - it[0] <= window]
        if len(items) < 3 or items[0][0] > t - window * 0.9:
            return False
        thr = self.s["idle_motion"] * margin
        ts = np.array([it[0] for it in items])
        h = float(np.median([it[3] for it in items]))
        step = ((ts - ts[0]) / STILL_BIN).astype(int)
        nb = int(step[-1]) + 1
        if nb < 3:
            return False
        onehot = np.zeros((len(items), nb), np.float32)
        onehot[np.arange(len(items)), step] = 1.0

        def spread(v):   # robust range over the steps (ignores a single odd step)
            return float(np.percentile(v, 95) - np.percentile(v, 5)) if len(v) >= 3 else 0.0

        cnt = onehot.sum(0)
        has = cnt > 0
        cs = (onehot.T @ np.array([[it[1], it[2]] for it in items], np.float32))[has] / cnt[has, None]
        if spread(cs[:, 0]) / h > thr * 1.6 or spread(cs[:, 1]) / h > thr * 1.6:
            return False
        rel_idx = [i for i, it in enumerate(items) if it[4] is not None]
        if len(rel_idx) >= 3:
            arr = np.stack([items[i][4] for i in rel_idx])           # (n, K, 3)
            oh = onehot[rel_idx]                                       # (n, steps)
            vis = (arr[:, :, 2] > 0.5).astype(np.float32)              # (n, K)
            n_vis = oh.T @ vis                                         # (steps, K)
            sx = oh.T @ (np.nan_to_num(arr[:, :, 0]) * vis)
            sy = oh.T @ (np.nan_to_num(arr[:, :, 1]) * vis)
            steps_with = (oh.sum(0) > 0).sum()
            for j in range(arr.shape[1]):
                ok = n_vis[:, j] > 0
                if ok.sum() < max(3, 0.4 * steps_with):
                    continue
                if spread(sx[ok, j] / n_vis[ok, j]) > thr or spread(sy[ok, j] / n_vis[ok, j]) > thr:
                    return False
        return True

    def view_changed(self, t: float) -> None:
        """The camera view changed: forget positions so the jump is not seen as movement."""
        for tr in self.tracks.values():
            tr.hist.clear()
            tr.geo.clear()
            tr.raw.clear()
            tr.speed = 0.0
        for e in self.emps.values():
            e.seat = None

    # ------------------------------------------------------------------- update
    def update(self, t: float, xyxy: np.ndarray, ids: np.ndarray, kpts: np.ndarray | None) -> list[dict]:
        events: list[dict] = []
        dt = 0.0 if self.t_prev is None else max(0.0, min(1.0, t - self.t_prev))
        self.t_prev = t
        if self.t_start is None:
            self.t_start = t
        seen = set()
        self._frame_ids = set(ids.tolist())   # everyone detected in this frame
        peers = []                            # (id, box top, box bottom, shoulder width)
        for i, tid in enumerate(ids.tolist()):
            k = kpts[i] if kpts is not None and len(kpts) > i else None
            w = (abs(float(k[L_SH, 0] - k[R_SH, 0]))
                 if k is not None and min(k[L_SH, 2], k[R_SH, 2]) >= 0.5 else None)
            peers.append((tid, float(xyxy[i][1]), float(xyxy[i][3]), w))

        for i, tid in enumerate(ids.tolist()):
            box = xyxy[i]
            k = kpts[i] if kpts is not None and len(kpts) > i else None
            tr = self.tracks.get(tid)
            if tr is None:
                tr = PersonTrack(tid, t, t, box, k, posture_since=t, activity_since=t)
                self.tracks[tid] = tr
            tr.last_seen, tr.box, tr.kpts = t, box, k
            seen.add(tid)

            h = float(box[3] - box[1])
            center = self._anchor(box, k)
            tr.hist.append((t, float(center[0]), float(center[1]), h, self._rel_kpts(k, center, max(h, 10.0))))
            feet = (k is not None and max(k[L_ANK, 2], k[R_ANK, 2]) >= KP_LEG
                    and max(k[L_ANK, 1], k[R_ANK, 1]) >= box[3] - 0.1 * h)
            hips = [k[i, 1] for i in (L_HIP, R_HIP) if k is not None and k[i, 2] >= 0.5]
            s_now = self._body_scale(box, k, tr.body == "sitting")
            # a person does not get shorter by sitting down: the scale grows at once but
            # shrinks only while standing / walking (moving away from the camera)
            if tr.scale <= 0:
                tr.scale = s_now
            elif tr.body == "sitting" and tr.posture != "walking":
                tr.scale = max(s_now, tr.scale)
            else:
                tr.scale = max(s_now, tr.scale * math.exp(-0.25 * dt))
            feet_gap = (float(np.hypot(k[L_ANK, 0] - k[R_ANK, 0], k[L_ANK, 1] - k[R_ANK, 1]))
                        if k is not None and min(k[L_ANK, 2], k[R_ANK, 2]) >= KP_LEG else None)
            tr.geo.append((t, float(box[1]), h, float(center[0]), float(box[3]), bool(feet), float(center[1]),
                           float(np.mean(hips)) if hips else None, s_now, feet_gap))

            # which workstation is this person at?
            bx, by = (box[0] + box[2]) / 2, box[3]
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            tr.zone = None
            for w in self.z.workstations:
                if w.contains(bx, by) or w.contains(cx, cy):
                    tr.zone = w.id
                    tr.zone_counts[w.id] = tr.zone_counts.get(w.id, 0) + 1
                    tr.zone_time[w.id] = tr.zone_time.get(w.id, 0.0) + dt
                    break
            self._identify(tr, dt)
            for rz in self.z.restricted:
                if rz.id not in tr.restricted_seen and (rz.contains(bx, by) or rz.contains(cx, cy)):
                    tr.restricted_seen.add(rz.id)
                    who = self._who(tr)
                    events.append(self._event(t, "restricted", "alert", who, rz.name,
                                              f"{who} entered restricted area {rz.name}"))

            # sitting / standing: clear evidence changes it, otherwise it is kept
            tr.speed = self._speed(tr, t)
            at_desk = tr.zone is not None
            ev = self._leg_evidence(box, k) or self._height_change(tr, t) or self._peer_evidence(tid, peers)
            if tr.body is None:
                tr.body, tr.body_since = ev or self._prior(box, at_desk, t), t
            tr.raw.append((t, ev))
            window = [(tt, e) for (tt, e) in tr.raw if t - tt <= POSTURE_WINDOW]
            recent = [(tt, e) for (tt, e) in window if e is not None]
            other = [(tt, e) for (tt, e) in recent if e != tr.body]
            thr = self.s["walk_speed"] * (1.5 if at_desk and tr.body == "sitting" else 1.0)
            striding = tr.posture == "walking" and tr.speed >= thr   # legs often look bent mid-stride
            if (other and t - other[0][0] >= POSTURE_HOLD and len(other) >= max(2, POSTURE_SHARE * len(window))
                    and len(other) >= 0.6 * len(recent) and not striding):
                tr.body, tr.body_since = other[-1][1], t

            # walking: sustained movement over the ground (a rolling chair is slower). A slow walk
            # of someone standing also counts when the feet visibly step.
            stepping = self._stepping(tr, t)
            moving = tr.speed > thr or (stepping is True and tr.body == "standing" and tr.speed > GAIT_SPEED * thr)
            still = tr.speed < 0.6 * thr and stepping is not True
            if tr.posture != "walking":
                if moving and (ev != "sitting" or tr.speed > 1.5 * thr):
                    tr.move_since = t if tr.move_since is None else tr.move_since
                    if t - tr.move_since >= WALK_START:
                        tr.posture, tr.posture_since = "walking", t
                        tr.body, tr.body_since = "standing", t
                        tr.stop_since = None
                else:
                    tr.move_since = None
            elif tr.body == "sitting":
                tr.posture, tr.posture_since = "sitting", t      # sat down at the end of the walk
                tr.move_since = tr.stop_since = None
            elif still:
                tr.stop_since = t if tr.stop_since is None else tr.stop_since
                if t - tr.stop_since >= WALK_STOP:
                    tr.posture, tr.posture_since = tr.body, t
                    tr.move_since = None
            else:
                tr.stop_since = None
            if tr.posture != "walking" and tr.posture != tr.body:
                tr.posture, tr.posture_since = tr.body, t

            # idle on top of sitting / standing
            activity = tr.posture
            # hysteresis: someone who is idle needs clearly more movement to count as active again
            margin = IDLE_EXIT_MARGIN if tr.activity == "idle" else 1.0
            if tr.posture != "walking" and self._is_still(tr, t, self.s["idle_seconds"], margin):
                activity = "idle"
                if tr.idle_since is None:
                    tr.idle_since = t - self.s["idle_seconds"]
            else:
                tr.idle_since = None
            if activity != tr.activity:
                if t - tr.first_seen >= 1.0:
                    who = self._who(tr)
                    msg = (f"{who} became idle" if activity == "idle"
                           else f"{who}: {LABEL[tr.activity]} → {LABEL[activity]}")
                    events.append(self._event(
                        t, "activity", "info", who, self._zone_name(tr.zone), msg,
                        level="warning" if activity == "idle" else "info"))
                tr.activity, tr.activity_since = activity, t
            tr.durations[tr.activity] += dt
            if tr.employee:
                self._record_employee(self.emps[tr.employee], t, dt, tr.activity)

        self._check_seats(dt, seen)

        # drop tracks that disappeared (their statistics are kept)
        for tid in [tid for tid, tr in self.tracks.items() if tid not in seen and t - tr.last_seen > 3.0]:
            tr = self.tracks.pop(tid)
            if tr.employee and self.emps[tr.employee].track == tid:
                self.emps[tr.employee].track = None
            if sum(tr.durations.values()) >= 1.0:
                self.archive[tid] = self._person_row(tr)

        events.extend(self._update_desks(t, dt, seen))
        visible = [self.tracks[i] for i in seen]
        self.peak_people = max(self.peak_people, len(visible))
        # behaviour flags (phone use, head down, hand raised)
        flag_people = [{"id": tr.id, "kpts": tr.kpts, "box": tr.box,
                        "label": self._who(tr)} for tr in visible]
        events.extend(self.flags.update(t, flag_people))
        if t >= self._next_sample:
            self._next_sample = t + 1.0
            counts = {a: 0 for a in ACTIVITIES}
            for tr in visible:
                counts[tr.activity] += 1
            self.series.append({"t": round(t, 1), "people": len(visible), **counts,
                                "present": sum(1 for d in self.desks if d.state == "present")})
        return events

    def _zone_name(self, zid):
        for w in self.z.workstations:
            if w.id == zid:
                return w.name
        return None

    # ------------------------------------------------------------- identity
    def _identify(self, tr: PersonTrack, dt: float) -> None:
        """Give a person the name of the employee assigned to the desk they settle at."""
        if tr.employee or not tr.zone:
            tr.seat_time = 0.0
            return
        desk = self.desk_by_id.get(tr.zone)
        if not desk or desk.employee_id not in self.emps:
            return
        emp = self.emps[desk.employee_id]
        if emp.seat is not None and _seat_dist(tr.box, emp.seat) < SEAT_MATCH:
            tr.seat_time += dt
        else:
            tr.seat_time = max(0.0, tr.seat_time - dt)
        if tr.zone_time.get(tr.zone, 0.0) < IDENTIFY_AFTER:
            return
        holder = self.tracks.get(emp.track) if emp.track is not None else None
        if holder is not None and holder.id != tr.id and holder.id in self._frame_ids:
            return              # the employee is in view: this is someone else
        recently_seen = emp.last_seen is not None and self.t_prev - emp.last_seen < SEAT_MEMORY
        if emp.seat is not None and recently_seen and tr.seat_time < IDENTIFY_AFTER:
            # the employee was only hidden for a moment (e.g. by a colleague standing
            # behind them): only someone settled in the employee's usual seat takes the name
            return
        if holder is not None and holder.id != tr.id:
            holder.employee = None
        tr.employee = emp.id
        emp.track = tr.id

    def _check_seats(self, dt: float, seen: set) -> None:
        """Correct tracker ID switches between people who overlap at a desk.

        When two people overlap (e.g. a colleague standing behind a seated
        employee) the tracker can swap their IDs, which would move the name to
        the wrong person. Each employee's usual seat position is learned; if the
        named track moves off the seat while an unnamed person settles exactly
        there, the name goes back to the person in the seat.
        """
        for e in self.emps.values():
            holder = self.tracks.get(e.track) if e.track is not None else None
            if holder is None or holder.id not in seen or holder.zone != e.desk_id:
                e.swap_time = 0.0
                continue
            b = holder.box
            cur = (float(b[0] + b[2]) / 2, float(b[1] + b[3]) / 2, float(b[3] - b[1]))
            others = [self.tracks[i] for i in seen
                      if i != holder.id and self.tracks[i].zone == e.desk_id and not self.tracks[i].employee]
            if e.seat is None:
                e.seat = cur
                continue
            d_holder = _seat_dist(b, e.seat)
            if not others:
                # alone at the desk: the seat follows the employee (sitting down, moving the chair)
                e.seat = tuple(0.9 * s + 0.1 * c for s, c in zip(e.seat, cur))
                e.swap_time = 0.0
                continue
            if d_holder < SEAT_MATCH:
                e.seat = tuple(0.97 * s + 0.03 * c for s, c in zip(e.seat, cur))
                e.swap_time = max(0.0, e.swap_time - dt)
                continue
            best = min(others, key=lambda o: _seat_dist(o.box, e.seat))
            if d_holder > SEAT_LEFT and _seat_dist(best.box, e.seat) < SEAT_MATCH:
                e.swap_time += dt
                if e.swap_time >= SWAP_AFTER:
                    holder.employee = None
                    best.employee = e.id
                    e.track = best.id
                    e.swap_time = 0.0
            else:
                e.swap_time = max(0.0, e.swap_time - dt)

    def _who(self, tr: PersonTrack) -> str:
        return self.emps[tr.employee].name if tr.employee else f"Person {tr.id}"

    def _desk_who(self, desk: DeskState) -> str:
        e = self.emps.get(desk.employee_id)
        return e.name if e else "Employee"

    @staticmethod
    def _record_employee(e: EmpStats, t: float, dt: float, activity: str) -> None:
        e.durations[activity] += dt
        e.first_seen = t if e.first_seen is None else e.first_seen
        e.last_seen = t
        seg = e.act_segments[-1] if e.act_segments else None
        if seg and seg[2] == activity and t - seg[1] < 2.0:
            seg[1] = t
        else:
            e.act_segments.append([t, t, activity])

    def _event(self, t, typ, category_level, subject, zone, msg, level=None):
        return {"t": t, "category": "employee", "type": typ, "subject": subject, "zone": zone,
                "level": level or ("alert" if category_level == "alert" else "info"), "message": msg}

    def _update_desks(self, t: float, dt: float, seen: set) -> list[dict]:
        events = []
        for desk, zone in zip(self.desks, self.z.workstations):
            occupants = [self.tracks[i] for i in seen if self.tracks[i].zone == zone.id]
            occupied = bool(occupants)
            if occupied:
                desk.empty_since = None
                desk.occupied_since = desk.occupied_since if desk.occupied_since is not None else t
                desk.occupant = occupants[0].id
                if desk.state != "present" and t - desk.occupied_since >= self.s["present_after"]:
                    who = self._desk_who(desk)
                    if desk.state == "away" and desk.ever_present:
                        away = t - desk.since
                        events.append(self._event(t, "desk_return", "info", who, desk.name,
                                                  f"{who} returned to {desk.name} (away {_fmt_dur(away)})"))
                    elif desk.state == "away":
                        events.append(self._event(t, "desk_present", "info", who, desk.name,
                                                  f"{who} arrived at {desk.name}"))
                    else:
                        events.append(self._event(t, "desk_present", "info", who, desk.name,
                                                  f"{who} at {desk.name}"))
                    desk.state, desk.since = "present", desk.occupied_since
                    desk.ever_present = True
            else:
                desk.occupied_since = None
                desk.occupant = None
                desk.empty_since = desk.empty_since if desk.empty_since is not None else t
                if desk.state != "away" and t - desk.empty_since >= self.s["away_after"]:
                    who = self._desk_who(desk)
                    if desk.state == "present":
                        desk.breaks += 1
                        events.append(self._event(t, "desk_left", "warning", who, desk.name,
                                                  f"{who} left {desk.name}", level="warning"))
                    else:
                        events.append(self._event(t, "desk_vacant", "info", who, desk.name,
                                                  f"{desk.name} vacant ({who} not at desk)"))
                    desk.state, desk.since = "away", desk.empty_since
            # totals + timeline
            idle = desk.state == "present" and any(o.activity == "idle" for o in occupants)
            label = "idle" if idle else desk.state
            if desk.state == "present":
                desk.present_total += dt
                if idle:
                    desk.idle_total += dt
            elif desk.state == "away":
                desk.away_total += dt
            if label in ("present", "away", "idle"):
                if desk.segments and desk.segments[-1][2] == label and t - desk.segments[-1][1] < 2.0:
                    desk.segments[-1][1] = t
                else:
                    desk.segments.append([t, t, label])
        return events

    # --------------------------------------------------------------- reporting
    def people(self) -> list[dict]:
        out = []
        for tr in self.tracks.values():
            if tr.last_seen == self.t_prev:
                label = short_name(self.emps[tr.employee].name) if tr.employee else f"Person {tr.id}"
                out.append({"id": tr.id, "activity": tr.activity, "zone": self._zone_name(tr.zone),
                            "box": tr.box, "kpts": tr.kpts, "label": label,
                            "flags": self.flags.active_flags_for(tr.id)})
        return out

    def employees_report(self, t: float) -> list[dict]:
        """Per-employee statistics for the dashboard and the employee profiles."""
        out = []
        for e in self.emps.values():
            d = self.desk_by_id[e.desk_id]
            tr = self.tracks.get(e.track) if e.track is not None else None
            visible = tr is not None and tr.last_seen == self.t_prev
            last_label = d.segments[-1][2] if d.segments and t - d.segments[-1][1] < 1.0 else None
            if d.state == "present":
                status = "idle" if last_label == "idle" else "working"
            elif visible:
                status = "walking" if tr.activity == "walking" else "away"
            elif d.state == "away":
                status = "away"
            else:
                status = "not_seen"
            working = max(0.0, d.present_total - d.idle_total)
            total = working + d.idle_total + d.away_total
            # breaks: away periods that follow a period at the desk
            breaks, seen_present = [], False
            for a, b, s in d.segments:
                if s in ("present", "idle"):
                    seen_present = True
                elif s == "away" and seen_present:
                    breaks.append(b - a)
            arrival = next((a for a, _, s in d.segments if s in ("present", "idle")), None)
            seen_times = [x for x in (arrival, e.first_seen) if x is not None]
            first = min(seen_times) if seen_times else None
            last_times = [x for x in (e.last_seen, t if d.state == "present" else None) if x is not None]
            last = max(last_times) if last_times else None
            out.append({
                "id": e.id, "code": e.code, "name": e.name, "initials": initials(e.name), "role": e.role,
                "department": e.department, "desk_id": d.id, "desk": d.name,
                "status": status, "activity": tr.activity if visible else None,
                "working": round(working, 1), "idle": round(d.idle_total, 1), "away": round(d.away_total, 1),
                "walking": round(e.durations["walking"], 1),
                "activity_seconds": {a: round(v, 1) for a, v in e.durations.items()},
                "breaks": d.breaks, "longest_break": round(max(breaks), 1) if breaks else 0.0,
                "utilisation": round(100 * working / total, 1) if total > 0 else 0.0,
                "first_seen": round(first, 1) if first is not None else None,
                "last_seen": round(last, 1) if last is not None else None,
                "status_segments": [[round(a, 1), round(b, 1), {"present": "working", "idle": "idle", "away": "away"}[s]]
                                    for a, b, s in d.segments],
                "activity_segments": [[round(a, 1), round(b, 1), s] for a, b, s in e.act_segments],
            })
        return out

    def _person_row(self, tr: PersonTrack) -> dict:
        desk = max(tr.zone_counts, key=tr.zone_counts.get) if tr.zone_counts else None
        row = {"id": tr.id, "desk": self._zone_name(desk), "live": tr.last_seen == self.t_prev}
        row.update({a: round(tr.durations[a], 1) for a in ACTIVITIES})
        row["total"] = round(sum(tr.durations.values()), 1)
        return row

    def people_stats(self, limit: int = 8) -> list[dict]:
        """Time per activity for each person (current and recently seen), longest first."""
        rows = {pid: dict(r, live=False) for pid, r in self.archive.items()}
        for tr in self.tracks.values():
            if sum(tr.durations.values()) >= 1.0:
                rows[tr.id] = self._person_row(tr)
        return sorted(rows.values(), key=lambda r: -r["total"])[:limit]

    def kpis(self) -> dict:
        visible = [tr for tr in self.tracks.values() if tr.last_seen == self.t_prev]
        counts = {a: 0 for a in ACTIVITIES}
        for tr in visible:
            counts[tr.activity] += 1
        share = {a: 0.0 for a in ACTIVITIES}
        for src in list(self.tracks.values()):
            for a in ACTIVITIES:
                share[a] += src.durations[a]
        for r in self.archive.values():
            for a in ACTIVITIES:
                share[a] += r[a]
        total = sum(share.values())
        share = {a: round(v, 1) for a, v in share.items()}
        return {
            "people": len(visible),
            "peak_people": self.peak_people,
            "desks_total": len(self.desks),
            "desks_present": sum(1 for d in self.desks if d.state == "present"),
            "counts": counts,
            "activity_seconds": share,
            "active_pct": round(100.0 * (total - share["idle"]) / total, 1) if total > 0 else None,
            "breaks": sum(d.breaks for d in self.desks),
            "tracked": len(self.archive) + sum(1 for tr in self.tracks.values() if sum(tr.durations.values()) >= 1.0),
            "flag_types": self.flags.flags_summary(),
            "flags_total": sum(self.flags.flag_counts.values()),
        }

    def desks_report(self, t: float) -> list[dict]:
        out = []
        for d in self.desks:
            total = d.present_total + d.away_total
            out.append({
                "id": d.id, "name": d.name, "state": d.state,
                "since": round(d.since, 1), "for": round(max(0.0, t - d.since), 1) if d.state != "unknown" else 0,
                "present_total": round(d.present_total, 1), "away_total": round(d.away_total, 1),
                "idle_total": round(d.idle_total, 1), "breaks": d.breaks,
                "utilisation": round(100 * d.present_total / total, 1) if total > 0 else 0.0,
                "occupant": d.occupant,
                "employee_id": d.employee_id if d.employee_id in self.emps else None,
                "employee": self.emps[d.employee_id].name if d.employee_id in self.emps else None,
            })
        return out

    def timeline(self) -> list[dict]:
        return [{"id": d.id, "name": d.name,
                 "employee_id": d.employee_id if d.employee_id in self.emps else None,
                 "employee": self.emps[d.employee_id].name if d.employee_id in self.emps else None,
                 "segments": [[round(a, 1), round(b, 1), s] for a, b, s in d.segments]} for d in self.desks]


def _fmt_dur(sec: float) -> str:
    sec = int(round(sec))
    if sec < 60:
        return f"{sec}s"
    m, s = divmod(sec, 60)
    if m < 60:
        return f"{m}m {s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m"
