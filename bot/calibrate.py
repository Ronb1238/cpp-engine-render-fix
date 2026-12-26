"""
Calibrate the bot for your current Spore window size (e.g. 1280x768).

Run it with the game open (windowed) in the space stage:
    python calibrate.py

It asks for 10 spots, one at a time. They are NOT corners: each is a button or spot the bot uses.
For each one, get the game to where that button is showing, put the mouse ON it and press F8.
    F8  = record this spot
    F6  = move the mouse to where Bot.py used to click (only right if the game is where it was)
    F10 = quit without saving   (Esc is left alone - the game uses it)
Spots are stored relative to the game window, so you can move the window afterwards.
At the end it checks whether the star picture and the "Distance" tooltip are still recognised
at this size, and can save a new star picture.

Result: positions.json next to this file. Bot_v2.py uses it automatically.
"""
import sys
import time

try:
    import cv2
    import numpy as np
except ImportError:
    sys.exit("OpenCV/numpy missing - run: python -m pip install -r requirements.txt")

import keyboard
import pyautogui
import win32api

from spore_window import POINTS, client_rect, find_spore_window, save_positions, load_positions

STAR_IMAGE = "Yellow Sun.png"
RANGE_IMAGE = "check3.png"


def wait_key():
    """Wait for F8 / F6 / F10; returns which one (after it is released)."""
    while True:
        for k in ("f8", "f6", "f10"):
            if keyboard.is_pressed(k):
                while keyboard.is_pressed(k):
                    time.sleep(0.02)
                return k
        time.sleep(0.02)


def best_match(screen_bgr, template_path):
    tpl = cv2.imread(template_path, cv2.IMREAD_COLOR)
    if tpl is None:
        return 0.0, None
    if screen_bgr.shape[0] < tpl.shape[0] or screen_bgr.shape[1] < tpl.shape[1]:
        return 0.0, None
    res = cv2.matchTemplate(screen_bgr, tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    return float(score), loc


def main():
    hwnd = find_spore_window()
    if not hwnd:
        sys.exit("Couldn't find the Spore window. Start the game (windowed) first.")
    left, top, w, h = client_rect(hwnd)
    print(f"Spore window found: drawing area {w}x{h} at screen {left},{top}")
    if (w, h) != (1280, 768):
        print(f"  note: that's not 1280x768 - the spots will be recorded for {w}x{h}.")
    print(f"\nThere are {len(POINTS)} spots. They are NOT corners: each one is a button or spot the bot uses.")
    print("For each: get the game to where that button is showing, put the mouse ON it, press F8.")
    print("Take your time - nothing happens until you press F8.")
    print("F6 = show where Bot.py used to click, F10 = quit without saving.\n")

    points = {}
    for i, (name, old, desc) in enumerate(POINTS, 1):
        print(f"[{i}/{len(POINTS)}] {desc}")
        while True:
            k = wait_key()
            if k == "f10":
                sys.exit("Stopped with F10 - nothing saved.")
            if k == "f6":
                win32api.SetCursorPos(old)
                print(f"   (mouse moved to the old spot {old[0]},{old[1]})")
                continue
            x, y = win32api.GetCursorPos()
            left, top, w, h = client_rect(hwnd)
            rx, ry = x - left, y - top
            if not (0 <= rx < w and 0 <= ry < h):
                print("   that's outside the game window - try again")
                continue
            r, g, b = pyautogui.pixel(x, y)
            points[name] = [rx, ry]
            print(f"   saved {rx},{ry} in the window   (colour there now: red {r}, green {g}, blue {b})")
            break

    data = load_positions() or {}
    data.update({"client_size": [w, h], "points": points})
    data.setdefault("star_image", STAR_IMAGE)
    data.setdefault("range_image", RANGE_IMAGE)
    save_positions(data)
    print("\npositions.json saved.\n")

    # ---- picture check
    print("Picture check: hover a YELLOW star that is IN RANGE (so the 'Distance' tooltip shows),")
    print("then press F8.  (F10 = skip)")
    if wait_key() == "f10":
        print("Skipped. Done.")
        return
    cx, cy = win32api.GetCursorPos()
    left, top, w, h = client_rect(hwnd)
    shot = pyautogui.screenshot(region=(left, top, w, h))
    screen = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)

    star_score, _ = best_match(screen, data["star_image"])
    tip_score, _ = best_match(screen, data["range_image"])
    print(f"  star picture match:    {star_score:.2f}  (bot needs 0.97)")
    print(f"  tooltip picture match: {tip_score:.2f}  (bot needs 0.70)")

    # Star crop around the cursor, same offset the bot uses (+15 from the picture's corner).
    sx, sy = cx - left - 15, cy - top - 15
    if star_score < 0.97 and 0 <= sx and 0 <= sy and sx + 28 <= w and sy + 27 <= h:
        print("  The star picture doesn't match well at this size. Make a new one from the star under")
        print("  the mouse? Press F8 = yes, F10 = no. (Mouse must be exactly on the star's centre.)")
        if wait_key() == "f8":
            new_name = f"Yellow Sun {w}x{h}.png"
            shot.crop((sx, sy, sx + 28, sy + 27)).save(new_name)
            data["star_image"] = new_name
            save_positions(data)
            print(f"  saved {new_name} and told the bot to use it.")
    if tip_score < 0.70:
        name = "tooltip_capture.png"
        shot.save(name)
        print(f"  The tooltip picture doesn't match at this size. Saved the whole window as {name}.")
        print(f"  Crop the word 'Distance' out of it and save that as {data['range_image']}.")
    print("\nDone.")


if __name__ == "__main__":
    main()
