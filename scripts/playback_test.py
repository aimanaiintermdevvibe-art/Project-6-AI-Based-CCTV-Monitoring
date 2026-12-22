"""Browser test of video playback: auto-play, pause / resume, skip, slider, replay.

Usage: python scripts/playback_test.py OUT_DIR [--base http://127.0.0.1:8000]
Run it against a copy of the app (it creates sessions).
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(sys.argv[1])
BASE = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == "--base" else "http://127.0.0.1:8000"
OUT.mkdir(parents=True, exist_ok=True)
PLAY, PAUSE = "button[title='Play']", "button[title='Pause']"
results = []


def check(name, ok, detail=""):
    results.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)


def badge(page):
    txt = " ".join(page.locator("section.card header span.rounded-md").all_inner_texts())
    m = re.search(r"(Analysing|Replay|Paused|Preparing|Completed|Stopped)\s*(\d+)?", txt)
    return (m.group(1), int(m.group(2)) if m and m.group(2) else None) if m else (None, None)


def wait_for(page, states, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st, pct = badge(page)
        if st in states:
            return st, pct
        time.sleep(0.3)
    return badge(page)


def main():
    with sync_playwright() as p:
        br = p.chromium.launch(channel="chrome", headless=True)
        page = br.new_page(viewport={"width": 1500, "height": 950})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(BASE)
        page.wait_for_selector("text=AI ready", timeout=240000)
        page.get_by_role("button", name="Employee Activity").click()

        # 1. clicking an overview tile plays the video at once
        page.get_by_text("Office, two desks").first.click()
        st, pct = wait_for(page, {"Analysing"})
        check("tile click auto-plays", st == "Analysing", f"{st} {pct}")
        time.sleep(5)

        # 2. pause keeps the position, play continues from it
        page.click(PAUSE)
        st, p_pause = wait_for(page, {"Paused"}, 15)
        time.sleep(3)
        _, p_still = badge(page)
        check("pause stops at its position", st == "Paused" and p_still == p_pause, f"{p_pause}% -> {p_still}%")
        page.screenshot(path=str(OUT / "1_paused.png"))
        page.click(PLAY)
        st, p_resume = wait_for(page, {"Analysing"}, 15)
        time.sleep(1.5)
        _, p_after = badge(page)
        check("play resumes (not from the start)", st == "Analysing" and p_after is not None and p_after >= p_pause,
              f"paused {p_pause}% -> playing {p_after}%")

        # 3. forward / back 5 seconds
        _, before = badge(page)
        page.click("button[title='Forward 5 seconds']")
        time.sleep(2.5)
        _, fwd = badge(page)
        check("forward 5 s jumps ahead", fwd is not None and before is not None and fwd >= before + 10,
              f"{before}% -> {fwd}%")
        page.click("button[title='Back 5 seconds']")
        time.sleep(2.5)
        _, back = badge(page)
        check("back 5 s jumps back", back is not None and back <= fwd - 5, f"{fwd}% -> {back}%")

        # 4. slider: click at 70 %
        sl = page.locator("input[aria-label='Video position']")
        box = sl.bounding_box()
        sl.click(position={"x": box["width"] * 0.7, "y": box["height"] / 2})
        time.sleep(2.5)
        _, pos = badge(page)
        check("slider moves to the position", pos is not None and 62 <= pos <= 85, f"-> {pos}%")
        page.screenshot(path=str(OUT / "2_after_slider.png"))

        # 5. pause, then skip while paused, then play
        page.click(PAUSE)
        wait_for(page, {"Paused"}, 15)
        page.click("button[title='Back 5 seconds']")
        time.sleep(2)
        st, p2 = badge(page)
        check("skip while paused stays paused at the new position", st == "Paused" and p2 is not None and p2 < pos,
              f"{st} {pos}% -> {p2}%")
        page.click(PLAY)
        st, _ = wait_for(page, {"Analysing"}, 15)
        check("play after paused skip", st == "Analysing")

        # 6. clicking the same tile again restarts it (it used to do nothing)
        page.get_by_text("Back to Overview").first.click()
        time.sleep(1)
        page.get_by_text("Office, two desks").first.click()
        time.sleep(3)
        st, pct = wait_for(page, {"Analysing"})
        check("same tile again plays from the start", st == "Analysing" and pct is not None and pct < 30, f"{st} {pct}%")

        # 7. choosing from the list plays at once
        page.locator("select").first.select_option(label="Phone call at desk · behaviour flags demo")
        st, pct = wait_for(page, {"Analysing"})
        check("list choice auto-plays", st == "Analysing", f"{st} {pct}")

        # 8. switching module while paused works (no dead end)
        page.click(PAUSE)
        wait_for(page, {"Paused"}, 15)
        page.get_by_role("button", name="Parking & ANPR").click()
        time.sleep(1.5)
        stuck = page.get_by_text("Stop the current analysis first").count() > 0
        check("module switch while paused", not stuck)
        page.get_by_role("button", name="Employee Activity").click()
        time.sleep(1)

        # 9. History replay: pause / resume / skip
        page.get_by_role("button", name="History").first.click()
        page.wait_for_selector("text=Processed sessions")
        row = page.locator("tr", has_text="Contact centre").filter(has_text="completed").first
        row.locator("button", has_text="Replay").click()
        st, _ = wait_for(page, {"Replay"})
        check("history replay plays", st == "Replay")
        time.sleep(4)
        page.click(PAUSE)
        st, rp = wait_for(page, {"Paused"}, 15)
        time.sleep(2)
        _, rp2 = badge(page)
        check("replay pause holds", st == "Paused" and rp == rp2, f"{rp}% -> {rp2}%")
        page.click(PLAY)
        st, _ = wait_for(page, {"Replay"}, 15)
        time.sleep(1)
        _, rp3 = badge(page)
        check("replay resumes", st == "Replay" and rp3 is not None and rp3 >= rp, f"{rp}% -> {rp3}%")
        page.click("button[title='Forward 5 seconds']")
        time.sleep(2)
        _, rf = badge(page)
        check("replay forward 5 s", rf is not None and rf >= rp3 + 15, f"{rp3}% -> {rf}%")
        page.screenshot(path=str(OUT / "3_replay.png"))
        page.click("button[title='Back 5 seconds']")
        time.sleep(2)
        _, rb = badge(page)
        check("replay back 5 s", rb is not None and rb <= rf - 10, f"{rf}% -> {rb}%")

        check("no page errors", not errors, "; ".join(errors))
        br.close()
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; failed: {failed}" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
