"""Model hub: loads AI models once, picks the best setup for this PC, thread safe.

On the first start the hub measures each detector with OpenVINO and ONNX
Runtime at 640 px and 480 px input size and keeps the most accurate model
the computer can run in real time: the larger "_s" model when it is fast
enough, else 640 px, else 480 px. The decision is cached in
data/runtime_profile.json so later starts are instant.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import threading
import time

from . import config
from .inference import YoloModel

log = logging.getLogger("cctv.models")
PROFILE = config.DATA_DIR / "runtime_profile.json"
FAST_ENOUGH_MS = 140.0   # use 640 px input when one inference is at most this slow
LARGE_MODEL_MS = 85.0    # use the larger, more accurate "_s" model when it is at most this slow


class _Locked:
    """Serialise calls to a model (one inference request per model)."""

    def __init__(self, model):
        self._m = model
        self._lock = threading.Lock()

    def __call__(self, *a, **kw):
        with self._lock:
            return self._m(*a, **kw)

    def __getattr__(self, item):
        return getattr(self._m, item)


def _machine_key() -> str:
    return f"{platform.processor()}|{os.cpu_count()}"


def _load_profile() -> dict:
    try:
        data = json.loads(PROFILE.read_text(encoding="utf-8"))
        if data.get("machine") == _machine_key():
            return data
    except (OSError, ValueError):
        pass
    return {"machine": _machine_key(), "models": {}}


def _save_profile(p: dict) -> None:
    try:
        PROFILE.write_text(json.dumps(p, indent=2), encoding="utf-8")
    except OSError:
        pass


class ModelHub:
    def __init__(self):
        self._lock = threading.Lock()
        self.pose = None
        self.vehicle = None
        self.plates = None
        self.errors: dict[str, str] = {}
        self.info: dict[str, dict] = {}
        self.state = "idle"     # idle | preparing | ready

    # --------------------------------------------------------- selection
    def _select(self, kind: str, pose: bool):
        # (large, size) -> file; "large" is the more accurate "_s" model, if shipped
        files = {(large, sz): config.MODELS_DIR / f"{kind}{'_s' if large else ''}_{sz}.onnx"
                 for large in (True, False) for sz in (640, 480)}
        files = {key: p for key, p in files.items() if p.exists()}
        if not any(not large for large, _ in files):
            raise FileNotFoundError(f"Model files for '{kind}' are missing in {config.MODELS_DIR}")
        prof = _load_profile()
        entry = prof["models"].get(kind)
        forced = os.environ.get("CCTV_MODEL_SIZE")
        key = (bool(entry.get("large")), entry.get("size")) if entry and "large" in entry else None
        if key in files and not forced:
            m = YoloModel(files[key], pose=pose, prefer=entry["backend"])
            if m.backend == entry["backend"]:
                return m, entry
        # measure every combination once on this computer
        results = []
        for (large, sz), path in sorted(files.items(), reverse=True):
            for backend in ("openvino", "onnxruntime"):
                try:
                    m = YoloModel(path, pose=pose, prefer=backend)
                    if m.backend != backend:
                        continue
                    ms = m.latency_ms()
                    results.append((large, sz, backend, ms, m))
                    log.info("profile %s%s %spx %s: %.1f ms", kind, "_s" if large else "", sz, backend, ms)
                except Exception as exc:  # pragma: no cover
                    log.warning("profile %s %s %s failed: %s", kind, sz, backend, exc)
        if not any(not r[0] for r in results):
            raise RuntimeError(f"No runtime could load the '{kind}' model")
        best = {}
        for r in results:
            if (r[0], r[1]) not in best or r[3] < best[(r[0], r[1])][3]:
                best[(r[0], r[1])] = r
        large_ok = [r for (large, _), r in best.items() if large and r[3] <= LARGE_MODEL_MS]
        if forced and forced.isdigit() and (False, int(forced)) in best:
            pick = best[(False, int(forced))]
        elif large_ok:
            pick = max(large_ok, key=lambda r: r[1])
        elif (False, 640) in best and best[(False, 640)][3] <= FAST_ENOUGH_MS:
            pick = best[(False, 640)]
        else:
            pick = min((r for (large, _), r in best.items() if not large), key=lambda r: (r[1] != 480, r[3]))
        entry = {"large": pick[0], "size": pick[1], "backend": pick[2], "ms": round(pick[3], 1),
                 "file": files[(pick[0], pick[1])].name,
                 "measured": {f"{'s-' if r[0] else ''}{r[1]}-{r[2]}": round(r[3], 1) for r in results}}
        prof["models"][kind] = entry
        _save_profile(prof)
        return pick[4], entry

    # -------------------------------------------------------------- loading
    def ensure(self, module: str) -> None:
        with self._lock:
            if module == "employee" and self.pose is None:
                self.pose = self._load("pose", lambda: self._select("person_pose", True))
            if module == "parking":
                if self.vehicle is None:
                    self.vehicle = self._load("vehicle", lambda: self._select("vehicle_detect", False))
                if self.plates is None:
                    from .anpr import PlateReader
                    self.plates = self._load("plates", lambda: (PlateReader(), {"backend": "onnxruntime"}))
        need = ["pose"] if module == "employee" else ["vehicle", "plates"]
        missing = [n for n in need if getattr(self, n) is None]
        if missing:
            raise RuntimeError("AI model could not be loaded: " + "; ".join(self.errors.get(m, m) for m in missing))

    def _load(self, name, factory):
        t0 = time.time()
        try:
            m, entry = factory()
            self.info[name] = {**entry, "load_s": round(time.time() - t0, 2)}
            self.errors.pop(name, None)
            return _Locked(m)
        except Exception as exc:
            log.exception("loading %s failed", name)
            self.errors[name] = f"{name}: {exc}"
            return None

    def preload(self) -> None:
        self.state = "preparing"
        for module in ("employee", "parking"):
            try:
                self.ensure(module)
            except Exception as exc:
                log.warning("preload %s: %s", module, exc)
        self.state = "ready"

    def status(self) -> dict:
        return {"state": self.state, "loaded": {k: v for k, v in self.info.items()}, "errors": self.errors}


hub = ModelHub()
