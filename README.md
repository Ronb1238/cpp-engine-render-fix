# Spore Empire Fix

A runtime patch for a rendering bug in the 2008 game Spore, found by reverse engineering the game without its source code. The repo also has the diagnostic tools used to find the bug and a Python bot that plays the part of the game that triggers it.

## The problem

In Spore's space stage you build an empire by taking over planets. Once an empire passes about 880 planets, the galaxy map stops drawing stars, empire flags and icons. Nothing crashes and no error is reported. Everything can still be clicked, but it is invisible, so a large empire becomes very hard to manage.

I ran into this while trying to conquer as much of the galaxy as possible with an automation bot.

## The cause

The game keeps every object it can draw in one large list and refers to each object by its position in that list. Positions are stored as 16-bit numbers, which can only count up to 65,535.

Each planet adds about 280 objects, so at about 881 planets the list grows past that limit. Object 65,536 is then recorded as object 0, object 65,537 as object 1, and so on. The game looks up the wrong object, finds that it is hidden, and draws nothing.

## The fix

`fix/empire_fix.cpp` builds a small DLL that the game loads at startup. It changes three places in the game's code in memory. The game's program file on disk is never modified.

- Objects numbered 65,535 and below still go through the game's own code.
- Objects numbered 65,536 and above go into a separate 32-bit list inside the DLL.
- When the game prepares a frame, the DLL adds the objects from its own list to the draw queue, using the same visibility checks and sorting rules as the game.

Before changing anything, the DLL compares the game's code with the version it was written for. If the code does not match, it leaves the game untouched.

## Results

| Measurement | 853 planets (works) | 941 planets (broken) | 941 planets with the fix |
|---|---|---|---|
| Objects in the list | 57,621 | 82,222 | 82,222 |
| Objects marked visible on the galaxy map | about 3,420 to 3,660 | 2 to 5 | about 3,730 to 3,950 from the new list |
| Draw calls per frame | about 3,600 | about 130 | not measured |

- With the fix, stars, flags and icons are drawn again at 941 planets.
- About 3,800 objects per frame that used to be lost are put back in the draw queue.
- In later play sessions the list grew past 86,000 objects and the map kept drawing.
- The calculated limit of about 881 planets matches the 876 to 880 planets where the problem appeared in real saves.

## How the bug was found

1. **Ruled out the simple causes.** Memory use, graphics settings, damaged save files, graphics driver errors and limits in the game's data files were each tested and excluded.
2. **Tried a debugger.** Breakpoints crashed the game as soon as the galaxy map opened, so I needed another way to look inside.
3. **Built a logging probe.** `probe/empire_probe.cpp` is a DLL that loads with the game and counts what it does without changing its behavior.
4. **Compared a good save with a broken one.** Each version of the probe narrowed the search: first the number of draw calls, then the code that was making them, then the draw queue, and finally the list of visible objects.
5. **Confirmed the theory with numbers.** The working save was below 65,536 objects and the broken one was above it.

## The bot

`bot/Bot_v2.py` plays by looking at the screen and sending mouse and keyboard input. It finds stars with image matching, checks whether they are in range, flies to the planet and picks an action based on whether the planet is inhabited.

- Click positions are relative to the game window and set with a calibration tool.
- It pauses when the game is not the active window.
- It stops when F9 is held or the mouse is moved to the top-left corner of the screen.

`bot/Bot.py` is my original version from 2023, kept for comparison. I have not measured how many planets per hour the bot takes.

## Tech stack

- **C++ and x86 assembly:** the fix and the probe, using the Win32 API and Direct3D 9
- **Python 3.11:** the bot, using OpenCV, NumPy, PyAutoGUI and pywin32
- **Python with capstone and pefile:** disassembly and analysis of the game's program file
- **Spore file formats:** a reader and writer for the game's package files, its compression format and its settings files

The project is about 2,000 lines of code.

## Repository layout

| Folder | Contents |
|---|---|
| `fix/` | The DLL that fixes the bug |
| `probe/` | The diagnostic DLL used to find it |
| `tools/` | Python tools for the game's program file and data files |
| `bot/` | The original bot, the current bot, and its calibration and key test tools |

## How to run it

You need Windows and your own copy of the base game on Steam. The addresses in the code are for the build of `SporeApp.exe` dated 2024-10-01.

### The fix

1. Install Visual Studio 2022 Community with the "Desktop development with C++" workload. For another edition, change the path at the top of `build.bat`.
2. Run `fix\build.bat`. It creates `dinput8.dll`.
3. Close the game and copy `dinput8.dll` into its `SporeBin` folder.
4. Start the game. `SporeBin\empire_fix.log` should contain `FIX ACTIVE`.

To remove the fix, delete `dinput8.dll` from `SporeBin`. The probe is built and installed the same way. Only one of the two can be installed at a time.

### The bot

```powershell
cd bot
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe calibrate.py
.\.venv\Scripts\python.exe Bot_v2.py
```

Run these with the game open in a window. The bot also needs two small pictures cropped from your own screen and saved in the `bot` folder: a yellow star (`Yellow Sun.png`, with the mouse away from the star) and the "Distance" label that appears when you point at a star (`check3.png`). They are not included because they are game artwork.

`GAME_SPEED` in `Bot_v2.py` is set to 10 because I run the game sped up. Set it to 1 for normal speed.

### The tools

Install the libraries with `python -m pip install -r tools/requirements.txt`. The disassembly tools expect a decrypted copy of the game's program file named `SporeApp_unpacked.exe` in `tools/`, which is not included. The data tools read the game's `Data` folder from the `SPORE_DATA` environment variable.

`tools/test_settings.py` applies test settings for the bot: it edits the game's data to remove tool cooldowns and costs, so long test runs are not slowed down. It makes a backup first, and running it with `check` only shows the current values.

## Known limits

- Tested on one computer and one game build, with up to 941 planets at the time of the fix test.
- The game has a second object list with the same 16-bit limit. It was empty in every test, so it is not patched.
- The bot's current speed settings are calculated for the sped-up game and have not been fully tested.

## How this was made

I found the problem, wrote the original bot, led the investigation and ran every test in the game. The probe, the fix and the analysis tools were built with the help of an AI coding assistant.

This is an unofficial fan project and is not affiliated with Electronic Arts or Maxis. It contains no game files.
