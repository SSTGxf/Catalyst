# Catalyst Autonomous Runtime — v0.9.5-dev

CAR is a local, token-free, Windows-only foreground desktop runner. It uses Win32 keyboard/mouse state and input injection rather than an LLM. It only controls the game process it launches. It never types arbitrary text or uses shell commands. Do not use it in online multiplayer, with anti-cheat, elevated applications, or an important save. A game may ignore injected input. Games launched via a separate launcher/child process are unsupported; use the actual game EXE. Windows may deny focus activation; if so, select the game window. Focus loss, window size change, process exit or F12 abort the pass. The launched root process is closed and, if necessary, terminated. Child processes are not contained. Do not use unattended on a shared desktop.

## Studio

1. Open Runtime. Select original game EXE and optionally a modified EXE; choose a compatible PresentMon console executable. Use identical windowed resolution, settings, save state and power profile. Configure arguments as a JSON array.
2. Set total recording time (5–180 seconds), startup delay and navigation/warmup time. Record a new replay JSON. After the game is foreground and the startup delay ends, navigate/load the same scene and perform a fixed gameplay route. Recording is sampled at roughly 50 Hz; fast taps, controllers and relative/raw mouse motion may not be captured. F12 aborts without a completed recording.
3. Select the saved replay and run baseline/comparison. The baseline must reproduce all three sampled screenshots in a separate repeat pass before timing; defaults require exact RGBA pixel parity. Studio exposes channel tolerance and allowed changed-pixel fraction; use strict settings first. A modified executable must also pass screenshot comparisons before timing and after timing. Frames are visible screen pixels from the game client, not renderer-native frames. Animated menus, nondeterministic simulation, capture timing, overlays, DPI changes or black capture can invalidate the result. Uniform screenshots are rejected as potentially unavailable captures. A passing screenshot cannot establish whole-game parity.
4. Each timing pass launches the game and replays the same input; PresentMon captures the PID during the post-warmup interval. FPS, 1% low and mean/P95/P99 frame time are reported across paired alternating captures. Keep the window foreground. Screenshots are taken in separate passes. Reports and raw CSVs/PNGs stay under the app-local runtime folder. A stable paired signal is descriptive, not an independently verified optimization acceptance.

## CLI

From a source checkout with Python and Pillow installed, replace the example paths:

    python catalyst.py --runtime-record C:/test/replay.json --runtime-exe C:/game/game.exe --runtime-seconds 30 --runtime-warmup 10 --runtime-startup 5

    python catalyst.py --runtime-replay C:/test/replay.json --runtime-exe C:/game/game.exe --runtime-presentmon C:/tools/PresentMon.exe --runtime-csv C:/test/frames.csv

    python catalyst.py --runtime-replay C:/test/replay.json --runtime-exe C:/game/game.exe --runtime-frames C:/test/visual/frames

    python catalyst.py --runtime-compare C:/test/car.json --report C:/test/report.json

car.json:

    {"baseline":"C:/game/original/game.exe","candidate":"C:/game/modified/game.exe","plan":"C:/test/replay.json","presentmon":"C:/tools/PresentMon.exe","args":[],"captures":5,"pixel_tolerance":0,"max_changed_fraction":0}

## Source mutation integration

Adapt examples/car-pinyon.template.json using the actual engine build commands, test command, executable path relative to the candidate worktree, recorded replay plan and absolute Catalyst source checkout and PresentMon paths. The source engine can run the same reviewed replay command for its baseline, candidate and confirmation, including separate image_sequence validation. It needs a real repeatable benchmark and tests. Fixed duration desktop playback is not a meaningful wall-time performance objective; select the PresentMon objective. The replay file, save state and assets must be held fixed by the operator. Review mutation sites separately; this does not automatically discover arbitrary engine rewrites or build Pinyon from an EXE. No patches are applied automatically.

Actual Pinyon replay, foreground acquisition, input delivery, screenshot validity and ETW timing need physical Windows validation. CAR does not implement semantic screen recognition, automatic menu recovery, gamepad support, engine ticks, or controller/AI navigation. CI checks portable plan validation and mock scheduling, not live desktop behavior.
