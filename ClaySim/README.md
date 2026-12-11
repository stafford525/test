# ClaySim – DIY projector clay-shooting simulator (personal use)

## 1. Set up the PC
1. Download this repository (green **Code** button → *Download ZIP*) and unzip it.
2. Right-click `ClaySim\setup\setup-pc.ps1` → *Run with PowerShell*. This creates `Documents\ClaySim`,
   copies the tracker into it and puts your PC specs on the clipboard. Paste them into the chat.
3. Install Python 3.12+ (python.org, tick *Add to PATH*), then:
   `cd Documents\ClaySim\tracker` and `pip install -r requirements.txt`

## 2. Phase 1 – tracker test (`tracker\tracker.py`)
| Step | Command |
|---|---|
| No hardware yet: mouse = barrel, click = shot | `python tracker.py sim --windowed` |
| Camera set-up (focus, filter, threshold `+`/`-`) | `python tracker.py preview --exposure -7` |
| Calibrate: hold on each of 9 markers and fire | `python tracker.py calibrate --screen-width-m 3` |
| Live test: trace, shots, `t` = crossing target | `python tracker.py run --screen-width-m 3 --distance-m 3` |
| Self-test (no hardware) | `python test_tracker.py` |

- The projector is assumed to be the second monitor, to the right of a 1920-pixel-wide main screen (`--screen-x 1920`). Change it if your layout differs.
- **Shots:** detected automatically when the trigger unit blinks the laser, or by Space/Enter. If your
  Bluetooth trigger acts as a keyboard, press it and read **last key** on screen, then pass
  `--trigger-keys <code>`.
- **Output:** UDP JSON to `127.0.0.1:7777` (aim every frame and each shot, in normalised screen
  coordinates). The Unreal project will listen on this port.
- **Pass criteria:** 100+ fps, the dot is seen across the whole screen, the calibration RMS is under 10 mm, and the trace has no visible lag.

## Safety
Class 1 IR laser only. No ammunition in the room, snap caps fitted, gun checked clear before every session.
