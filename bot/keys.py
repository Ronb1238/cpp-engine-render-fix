"""
Key presses that games reading the keyboard through DirectInput (like Spore) reliably see:
sent with SendInput as hardware scan codes, not just virtual-key codes like pyautogui.
"""
import ctypes
import time
from ctypes import wintypes

ULONG_PTR = ctypes.c_size_t
INPUT_KEYBOARD = 1
INPUT_MOUSE = 0
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
MOUSEEVENTF_WHEEL = 0x0800


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


# Scan codes (US keyboard positions)
SCAN = {
    'w': 0x11, 'a': 0x1E, 's': 0x1F, 'd': 0x20, 'z': 0x2C,
    '1': 0x02, '2': 0x03, '3': 0x04, '4': 0x05,
    '-': 0x0C, '=': 0x0D,                       # the - and = (+) keys next to Backspace
    'num+': 0x4E, 'num-': 0x4A,                 # keypad + and -
    'ctrl': 0x1D, 'shift': 0x2A,
}


def _send(inp):
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def key_down(name):
    _send(INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, SCAN[name.lower()], KEYEVENTF_SCANCODE, 0, 0))))


def key_up(name):
    _send(INPUT(INPUT_KEYBOARD, _U(ki=KEYBDINPUT(0, SCAN[name.lower()], KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0, 0))))


def hold(name, seconds):
    key_down(name)
    try:
        time.sleep(seconds)
    finally:
        key_up(name)


def wheel(notches):
    """Mouse wheel: positive = forward (zoom in in most games), negative = back."""
    for _ in range(abs(notches)):
        delta = 120 if notches > 0 else -120
        _send(INPUT(INPUT_MOUSE, _U(mi=MOUSEINPUT(0, 0, ctypes.c_ulong(delta & 0xFFFFFFFF).value, MOUSEEVENTF_WHEEL, 0, 0))))
        time.sleep(0.08)


def release_all():
    for name in SCAN:
        key_up(name)
