"""
Find out which way of zooming in Spore actually responds to.

1. In Spore, select/click a star (the view the bot is in right before it zooms in on a planet).
2. Run:  python keytest.py   and switch to the game within 5 s.
3. It tries 4 zoom-in methods, one at a time, with a zoom-out between them.
   Watch the game and note which number actually zoomed IN. The console says which is running.
"""
import time

import pyautogui

import keys

METHODS = [
    ("1: pyautogui '+' (what Bot.py uses: Shift + =)", lambda: (pyautogui.keyDown('+'), time.sleep(1), pyautogui.keyUp('+'))),
    ("2: the = / + key next to Backspace, no Shift (scan code)", lambda: keys.hold('=', 1)),
    ("3: keypad + (scan code)", lambda: keys.hold('num+', 1)),
    ("4: mouse wheel forward, 5 notches", lambda: keys.wheel(5)),
]


def zoom_back_out():
    keys.hold('-', 1)
    time.sleep(0.5)
    keys.hold('num-', 0.3)
    keys.wheel(-5)


print("Switch to Spore now (5 s)... keep the mouse over the game.")
time.sleep(5)
for name, fn in METHODS:
    print(f"trying {name}")
    fn()
    time.sleep(3)
    print("   zooming back out")
    zoom_back_out()
    time.sleep(3)
print("Done. Which number zoomed in? Set ZOOM_IN_METHOD in Bot_v2.py.")
