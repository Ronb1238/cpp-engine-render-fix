"""
Spore planet-taking bot, v2 (based on Bot.py).

What it does with each star in range:
  * planet has no life  -> colony pack
  * planet has life     -> Fanatical Frenzy (enemy planet)
  (The old "ruin the atmosphere" route is gone.)

New compared to Bot.py:
  * Works at any game window size: run calibrate.py once to record the spots.
    Spots are relative to the Spore window, so moving the window doesn't break it.
    Without positions.json it uses Bot.py's old screen positions.
  * Reliable clicks and key presses Spore actually notices; zoom times you can tune below.
  * Only clicks while Spore is the active window; pauses otherwise.
  * Keeps going until you stop it: hold F9, or move the mouse to the top-left screen corner.
  * Never leaves W / Ctrl / Z / mouse held down when it stops.
  * Skips stars it already found out of range (tries them again after 5 min).
  * Prints a line per planet and a summary; optional stop after MAX_PLANETS.

Run:   python Bot_v2.py   (see the README for setup)
"""
import sys
import time

try:
    import cv2  # noqa: F401  (pyautogui needs OpenCV for confidence=)
except ImportError:
    sys.exit("OpenCV is missing in this Python:\n  " + sys.executable + "\n"
             "Install the requirements with:  \"" + sys.executable + "\" -m pip install -r requirements.txt")

import keyboard
import pyautogui
import win32api
import win32con
import win32gui

import keys

from spore_window import POINTS, client_rect, find_spore_window, load_positions

# ----------------------------------------------------------------------------- settings
START_DELAY = 2            # seconds to switch to the game after starting the script
STOP_KEY = 'f9'            # hold to stop
MAX_PLANETS = 0            # stop after this many planets taken (0 = no limit)
IDLE_WAIT = 2.0            # seconds to wait when no usable star is on screen
SKIP_FORGET_AFTER = 300    # seconds before an out-of-range star is tried again
SKIP_RADIUS = 20           # pixels: stars closer than this count as "the same star"

CLICK_SETTLE = 0.06        # wait after moving the mouse, before pressing
CLICK_HOLD = 0.05          # how long the button is held

# How to zoom in on the planet after clicking a star. Run keytest.py to see which one Spore obeys.
#   1 = pyautogui '+' (Bot.py's way: Shift + =)   2 = the =/+ key, no Shift (hardware scan code)
#   3 = keypad +                                  4 = mouse wheel forward (ZOOM_WHEEL_NOTCHES)
ZOOM_IN_METHOD = 2
ZOOM_HOLD = 8.0            # seconds the zoom-IN key is held (methods 1-3). Lower = faster; raise it if
                           # the bot stops short of the planet. (Bot.py used 1.0.)
ZOOM_OUT_HOLD = 9.5        # seconds of zoom-OUT after placing a colony / using Frenzy, in two goes like
                           # Bot.py (60% / 1 s pause / 40%). Bot.py used 1.6 s in total.
PLANET_LOAD_WAIT = 2.0     # seconds to wait after zooming in, so the planet view has loaded before
                           # the bot looks at it (Bot.py waited 1.0)
ZOOM_WHEEL_NOTCHES = 5     # method 4

# Game speed-up (the game runs sped up with a speed tool). All the in-game times above and below (zoom, flying, waits
# for animations and menus) are written for normal speed and get divided by this.
# 1 = normal speed. Never shorter than MIN_GAME_WAIT, so the game still notices each key/click.
GAME_SPEED = 10
MIN_GAME_WAIT = 0.1
PLANET_LOAD_REAL = 0.5     # extra real-time wait for the planet to load (loading from disk isn't
                           # sped up by the speedhack); added on top of PLANET_LOAD_WAIT / GAME_SPEED

STAR_CONFIDENCE = 0.97
RANGE_CONFIDENCE = 0.7
LIFE_RED_RANGE = range(90, 110)   # red value at the life spot when the planet is inhabited

# ----------------------------------------------------------------------------- positions
OLD_POINTS = {name: old for name, old, _ in POINTS}
config = load_positions()
STAR_IMAGE = (config or {}).get("star_image", "Yellow Sun.png")
RANGE_IMAGE = (config or {}).get("range_image", "check3.png")
hwnd = None


def P(name):
    """Screen position of a named spot (window-relative if calibrated, else Bot.py's old one)."""
    if not config:
        return OLD_POINTS[name]
    left, top, _, _ = client_rect(hwnd)
    rx, ry = config["points"][name]
    return left + rx, top + ry


def search_region():
    """Where to look for stars: the game window if we know it, else the whole screen."""
    if hwnd:
        left, top, w, h = client_rect(hwnd)
        return (left, top, w, h)
    return None


# ----------------------------------------------------------------------------- stop handling
class StopBot(Exception):
    pass


def check_stop():
    if keyboard.is_pressed(STOP_KEY):
        raise StopBot(f"{STOP_KEY.upper()} pressed")
    x, y = win32api.GetCursorPos()
    if x <= 2 and y <= 2:
        raise StopBot("mouse in top-left corner")


def wait(seconds):
    """Like sleep(), but stops right away when the stop key / corner is used."""
    end = time.time() + seconds
    while True:
        check_stop()
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(0.05, left))


def gwait(seconds):
    """Wait an amount of IN-GAME time (scaled by GAME_SPEED)."""
    wait(max(seconds / GAME_SPEED, MIN_GAME_WAIT))


def wait_for_game():
    """Pause while Spore isn't the active window, so clicks never land somewhere else."""
    if not hwnd:
        return
    warned = False
    while win32gui.GetForegroundWindow() != hwnd:
        if not warned:
            log("Spore isn't the active window - paused (click on the game to continue)")
            warned = True
        wait(0.5)
    if warned:
        log("Spore active again - continuing")
        wait(0.5)


def release_everything():
    for key in ('w', 'ctrl', 'z', '-', '+', '1', '3'):
        try:
            pyautogui.keyUp(key)
        except Exception:
            pass
    keys.release_all()
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# ----------------------------------------------------------------------------- zoom
def zoom_out():
    """Same two-step zoom-out as Bot.py, stretched to ZOOM_OUT_HOLD seconds."""
    for part in (0.6, 0.4):
        pyautogui.keyDown('-')
        try:
            gwait(ZOOM_OUT_HOLD * part)
        finally:
            pyautogui.keyUp('-')
        if part == 0.6:
            gwait(1)


def zoom_in():
    if ZOOM_IN_METHOD == 1:
        pyautogui.keyDown('+')
        try:
            gwait(ZOOM_HOLD)
        finally:
            pyautogui.keyUp('+')
    elif ZOOM_IN_METHOD in (2, 3):
        name = '=' if ZOOM_IN_METHOD == 2 else 'num+'
        keys.key_down(name)
        try:
            gwait(ZOOM_HOLD)
        finally:
            keys.key_up(name)
    else:
        check_stop()
        keys.wheel(ZOOM_WHEEL_NOTCHES)


# ----------------------------------------------------------------------------- mouse
def move(x, y):
    check_stop()
    win32api.SetCursorPos((x, y))
    # a tiny relative move makes the game register the hover reliably
    win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, 1, 0, 0, 0)
    win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, -1, 0, 0, 0)


def click(x, y):
    move(x, y)
    wait(CLICK_SETTLE)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    time.sleep(CLICK_HOLD)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)


def click_at(name):
    click(*P(name))


# ----------------------------------------------------------------------------- game actions (same steps as Bot.py)
def place(num, ctrl, tab_name):
    """Pick a tool (tab + Ctrl/Z + number), use it on the planet while holding W, zoom back out."""
    click_at(tab_name)
    pyautogui.keyDown(f'{ctrl}')
    wait(0.1)
    pyautogui.keyDown(f'{num}')
    wait(0.1)
    pyautogui.keyUp(f'{ctrl}')
    pyautogui.keyUp(f'{num}')
    # Bot.py: hold W while clicking the planet 20 times (about 3.2 s at normal speed).
    # Sped up, W is only held for the scaled time so the ship doesn't fly 10x as far;
    # the 20 clicks still happen so the tool is sure to land.
    w_until = time.time() + max(3.2 / GAME_SPEED, MIN_GAME_WAIT)
    pyautogui.keyDown('w')
    w_down = True
    try:
        for _ in range(20):
            click_at('fly_click')
            if w_down and time.time() >= w_until:
                pyautogui.keyUp('w')
                w_down = False
            wait(max(0.1 / GAME_SPEED, 0.03))
    finally:
        if w_down:
            pyautogui.keyUp('w')
    zoom_out()
    gwait(0.25)
    pyautogui.keyDown('w')
    gwait(0.5)
    pyautogui.keyUp('w')


def restart():
    """The clicks after Fanatical Frenzy, to carry on."""
    # menu/animation waits, in game time, but at least 0.3 s so each click lands on the next screen
    def mwait(s):
        wait(max(s / GAME_SPEED, 0.3))
    click_at('restart_1')
    mwait(0.5)
    click_at('restart_2')
    mwait(0.5)
    click_at('restart_3')
    mwait(3)
    click_at('restart_4')
    mwait(1)
    click_at('restart_5')
    mwait(0.5)
    click_at('restart_5')
    mwait(0.5)
    click_at('restart_6')


# ----------------------------------------------------------------------------- star finding
def locate_all(image, confidence):
    try:
        return list(pyautogui.locateAllOnScreen(image, confidence=confidence, region=search_region()))
    except pyautogui.ImageNotFoundException:
        return []


skipped = []   # (x, y, time) of stars found out of range (window-relative)


def rel(x, y):
    if hwnd:
        left, top, _, _ = client_rect(hwnd)
        return x - left, y - top
    return x, y


def is_skipped(x, y):
    now = time.time()
    skipped[:] = [s for s in skipped if now - s[2] < SKIP_FORGET_AFTER]
    rx, ry = rel(x, y)
    return any(abs(rx - sx) <= SKIP_RADIUS and abs(ry - sy) <= SKIP_RADIUS for sx, sy, _ in skipped)


_range_tpl = None
_saved_fail_shot = False
_last_idle_msg = 0.0


def range_score():
    """How well the 'Distance' tooltip picture matches the screen right now (0..1)."""
    global _range_tpl
    import numpy as np
    if _range_tpl is None:
        _range_tpl = cv2.imread(RANGE_IMAGE, cv2.IMREAD_COLOR)
    region = search_region()
    shot = pyautogui.screenshot(region=region) if region else pyautogui.screenshot()
    screen = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
    if _range_tpl is None or screen.shape[0] < _range_tpl.shape[0] or screen.shape[1] < _range_tpl.shape[1]:
        return 0.0, shot
    res = cv2.matchTemplate(screen, _range_tpl, cv2.TM_CCOEFF_NORMED)
    return float(cv2.minMaxLoc(res)[1]), shot


def find_star_in_range():
    """Hover each star on screen; return the first one the game says is in range."""
    global _saved_fail_shot, _last_idle_msg
    seen = []
    n_skipped = 0
    for box in locate_all(STAR_IMAGE, STAR_CONFIDENCE):
        x, y = box[0] + 15, box[1] + 15
        if any(abs(x - a) <= SKIP_RADIUS and abs(y - b) <= SKIP_RADIUS for a, b in seen):
            continue  # same star matched twice
        seen.append((x, y))
        if is_skipped(x, y):
            n_skipped += 1
            continue
        move(x, y)
        wait(max(0.5 / GAME_SPEED, 0.2))   # let the 'Distance' tooltip appear
        score, shot = range_score()
        if score >= RANGE_CONFIDENCE:
            return x, y
        skipped.append((*rel(x, y), time.time()))
        log(f"star at {x},{y}: 'Distance' tooltip match {score:.2f} (needs {RANGE_CONFIDENCE}) "
            f"-> treated as out of range, skipping it for {SKIP_FORGET_AFTER // 60} min")
        if not _saved_fail_shot:
            shot.save("range_check_fail.png")
            _saved_fail_shot = True
            log("  saved what the game looked like as range_check_fail.png")
    if time.time() - _last_idle_msg > 30:
        _last_idle_msg = time.time()
        if not seen:
            log(f"waiting: no star matching '{STAR_IMAGE}' on screen")
        else:
            log(f"waiting: {len(seen)} star(s) on screen, {n_skipped} already found out of range")
    return None


# ----------------------------------------------------------------------------- one cycle
counts = {'colonized': 0, 'fanatical frenzy': 0}


def take_planet(star_x, star_y):
    click(star_x, star_y)
    gwait(1)
    zoom_in()
    gwait(PLANET_LOAD_WAIT)
    wait(PLANET_LOAD_REAL)

    life_red = pyautogui.pixel(*P('life_pixel'))[0]
    has_life = life_red in LIFE_RED_RANGE
    log(f"  planet check: life spot red={life_red} -> "
        f"{'INHABITED: Fanatical Frenzy' if has_life else 'EMPTY: colony pack'}")
    if has_life:
        place(3, 'z', 'frenzy_tab')       # Fanatical Frenzy
        restart()
        return 'fanatical frenzy'
    place(1, 'Ctrl', 'colony_tab')        # empty planet: colony pack
    return 'colonized'


def setup():
    global hwnd
    hwnd = find_spore_window()
    if config:
        if not hwnd:
            sys.exit("positions.json is set up, but the Spore window wasn't found. Start the game first.")
        _, _, w, h = client_rect(hwnd)
        cw, ch = config["client_size"]
        if (w, h) != (cw, ch):
            sys.exit(f"The Spore window is {w}x{h} but positions.json was made for {cw}x{ch}.\n"
                     f"Set the game back to {cw}x{ch}, or run calibrate.py again.")
        missing = [n for n in OLD_POINTS if n not in config["points"]]
        if missing:
            sys.exit(f"positions.json is missing {', '.join(missing)} - run calibrate.py again.")
        log(f"using positions.json ({cw}x{ch} window), star picture '{STAR_IMAGE}'")
    else:
        log("no positions.json - using Bot.py's old screen positions (run calibrate.py)")
        if not hwnd:
            log("Spore window not found - searching the whole screen")


def main():
    setup()
    log(f"starting in {START_DELAY} s - switch to Spore. Stop: hold {STOP_KEY.upper()} "
        f"or move the mouse to the top-left corner.")
    time.sleep(START_DELAY)
    started = time.time()
    try:
        while True:
            check_stop()
            wait_for_game()
            star = find_star_in_range()
            if star is None:
                wait(IDLE_WAIT)
                continue
            what = take_planet(*star)
            counts[what] += 1
            total = sum(counts.values())
            log(f"#{total}: {what} (star {star[0]},{star[1]})")
            if MAX_PLANETS and total >= MAX_PLANETS:
                log(f"reached MAX_PLANETS = {MAX_PLANETS}")
                break
    except StopBot as e:
        log(f"stopped: {e}")
    finally:
        release_everything()
        mins = (time.time() - started) / 60
        log("summary: " + ", ".join(f"{k} {v}" for k, v in counts.items())
            + f" - {sum(counts.values())} in {mins:.1f} min")


if __name__ == '__main__':
    main()
