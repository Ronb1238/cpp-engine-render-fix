"""
Shared helpers for Bot_v2.py and calibrate.py: find the Spore window, convert between
window coordinates and screen coordinates, and the list of screen spots the bot uses.
"""
import ctypes
import json
import os

import win32api
import win32con
import win32gui
import win32process

HERE = os.path.dirname(os.path.abspath(__file__))
POSITIONS_FILE = os.path.join(HERE, "positions.json")

# Make every coordinate real screen pixels (same as pyautogui does), so recorded spots match.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# The spots the bot clicks / reads. (name, old screen position from Bot.py, what it is)
POINTS = [
    ("colony_tab",       (2254, 597), "COLONY ROUTE: the tool-bar tab you open before pressing Ctrl+1 "
                                      "to pick the colony pack (zoomed in on a planet)"),
    ("frenzy_tab",       (2134, 596), "FRENZY ROUTE: the tool-bar tab you open before pressing Z+3 "
                                      "to pick Fanatical Frenzy"),
    ("fly_click",        (1920, 320), "zoomed in on a planet: the spot on the planet the bot clicks to "
                                      "use a tool while holding W (upper middle of the view)"),
    ("life_pixel",       (1620, 625), "zoomed in on a planet that is INHABITED: the spot that shows it "
                                      "has life / belongs to someone (red 90-109 there = Frenzy)"),
    ("restart_1",        (1301, 718), "after Fanatical Frenzy: the 1st thing you click to carry on"),
    ("restart_2",        (1888, 515), "after Fanatical Frenzy: the 2nd click"),
    ("restart_3",        (2154, 444), "after Fanatical Frenzy: the 3rd click (then the bot waits 3 s)"),
    ("restart_4",        (2183, 457), "after Fanatical Frenzy: the 4th click"),
    ("restart_5",        (2249, 335), "after Fanatical Frenzy: the 5th click (the bot clicks it twice)"),
    ("restart_6",        (2131, 390), "after Fanatical Frenzy: the last click"),
]


def _exe_of(hwnd):
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        h = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            return os.path.basename(win32process.GetModuleFileNameEx(h, 0)).lower()
        finally:
            win32api.CloseHandle(h)
    except Exception:
        return ""


def find_spore_window():
    """Return the hwnd of the Spore game window (title 'SPORE(TM)', SporeApp.exe), or None."""
    found = []

    def cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd).lower().startswith("spore"):
            if _exe_of(hwnd) == "sporeapp.exe":
                found.append(hwnd)
        return True

    win32gui.EnumWindows(cb, None)
    return found[0] if found else None


def client_rect(hwnd):
    """(left, top, width, height) of the window's drawing area, in screen pixels."""
    left, top = win32gui.ClientToScreen(hwnd, (0, 0))
    _, _, w, h = win32gui.GetClientRect(hwnd)
    return left, top, w, h


def load_positions():
    if not os.path.exists(POSITIONS_FILE):
        return None
    with open(POSITIONS_FILE, encoding="utf8") as f:
        return json.load(f)


def save_positions(data):
    with open(POSITIONS_FILE, "w", encoding="utf8") as f:
        json.dump(data, f, indent=2)
