"""Analyse every sample video once with the current code, so the release ships
up-to-date pre-processed sessions (History replay, Camera Wall).

Usage: python scripts/preprocess_samples.py [video_id ...]
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import config, videos  # noqa: E402
from app.sessions import manager  # noqa: E402


def main(only: list[str]):
    samples = [v for v in videos.list_videos() if v.get("sample") and (not only or v["id"] in only)]
    for v in samples:
        t0 = time.time()
        s = manager.create(v["module"], "file", v["id"], config.merged_settings({"realtime": False}))
        s.thread.join()
        print(f"{v['id']} {v['module']:8} {v['name'][:45]:45} -> {s.status} ({time.time() - t0:.0f}s)"
              + (f" error: {s.error}" if s.error else ""), flush=True)
        if s.status != "completed":
            raise SystemExit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
