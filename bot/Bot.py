from pyautogui import *
import pyautogui
import time
import keyboard
import cv2
import win32api, win32con

time.sleep(2)


def click(x, y):
    win32api.SetCursorPos((x, y))
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)


def place(num, Ctrl, x, y):
    click(x, y)
    pyautogui.keyDown(f'{Ctrl}')
    sleep(0.25)
    pyautogui.keyDown(f'{num}')
    sleep(0.25)
    pyautogui.keyUp(f'{Ctrl}')
    pyautogui.keyUp(f'{num}')
    pyautogui.keyDown('w')
    for i in range(0, 20):
        click(1920, 320)
        sleep(0.1)
    pyautogui.keyUp('w')
    pyautogui.keyDown('-')
    sleep(1)
    pyautogui.keyUp('-')
    sleep(1)
    pyautogui.keyDown('-')
    sleep(0.6)
    pyautogui.keyUp('-')
    sleep(0.25)
    pyautogui.keyDown('w')
    sleep(0.5)
    pyautogui.keyUp('w')


def Restart():
    click(1301, 718)
    sleep(0.5)
    click(x=1888, y=515)
    sleep(0.5)
    click(x=2154, y=444)
    sleep(3)
    click(2183, 457)
    sleep(1)
    click(x=2249, y=335)
    sleep(0.5)
    click(x=2249, y=335)
    sleep(0.5)
    click(x=2131, y=390)


# Color of center: #(255,  67,  27),(255, 182,  40)
confidence = 0.97
image = "Yellow Sun.png"


# Check for star
check = pyautogui.locateOnScreen(image=image, confidence=confidence)

# Finds a star
if check is not None:
    star_x = check[0] + 15
    star_y = check[1] + 15
    win32api.SetCursorPos((star_x, star_y))
    print(f"{star_x},{star_y}")
    sleep(0.5)

    # Checks if star in range
    check2 = pyautogui.locateOnScreen(image="check3.png", confidence=0.7)

    # Star in Range
    if check2 is not None:
        click(star_x, star_y)
        sleep(1)
        pyautogui.keyDown('+')
        sleep(1)
        pyautogui.keyUp('+')

        # Life On Planet
        sleep(1)
        if pyautogui.pixel(1620, 625)[0] in range(90, 110):

            # If Space Life
            if pyautogui.pixel(1572, 585)[0] in range(0, 10):

                # Fanatical Frenzy
                place(3, 'z', 2134, 596)
                Restart()


            # If Not
            else:
                click(2295, 596)
                click(2137, 633)

                click(1920, 320)
                pyautogui.keyDown('w')

                # Exterminate
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
                sleep(15)
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
                pyautogui.keyUp('w')
                place(1, 'Ctrl', 2254, 597)

        else:
            # Places colony
            place(1, 'Ctrl', 2254, 597)
