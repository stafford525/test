#!/usr/bin/env python3
"""ClaySim tracker - Phase 1.

Finds the IR laser dot in the camera image, maps it to projector-screen coordinates,
detects shots and streams aim + shots to the simulator over UDP (one JSON object per datagram).

Modes:
  preview    camera view with the detected dot - set focus, exposure and threshold
  calibrate  aim at 9 projected markers and fire at each; saves calib.json
  run        live aim trace, shot markers and an optional crossing test target; streams UDP
  sim        no hardware: mouse = barrel, left click = shot (for testing the simulator)

UDP messages (normalised screen coords, 0..1, origin top-left):
  {"type":"aim","t":<s>,"x":..,"y":..}   or   {"type":"aim","t":<s>,"lost":1}
  {"type":"shot","t":<s>,"age":<s since shot>,"x":..,"y":..}
"""
import argparse, json, math, socket, sys, time
from collections import deque
import numpy as np
import cv2

GRID = [(x, y) for y in (0.1, 0.5, 0.9) for x in (0.1, 0.5, 0.9)]
now = time.perf_counter


def find_dot(gray, thresh, r=12, min_px=2):
    """Sub-pixel centroid (x, y, peak) of the brightest small spot, or None."""
    g = cv2.GaussianBlur(gray, (3, 3), 0)
    _, peak, _, (mx, my) = cv2.minMaxLoc(g)
    if peak < thresh:
        return None
    x0, y0 = max(mx - r, 0), max(my - r, 0)
    w = g[y0:my + r + 1, x0:mx + r + 1].astype(np.float32) - thresh
    w[w < 0] = 0
    edge = w[0].any() or w[-1].any() or w[:, 0].any() or w[:, -1].any()
    if np.count_nonzero(w) < min_px or edge:  # hot pixel, or a large bright area (sun, lamp)
        return None
    ys, xs = np.indices(w.shape)
    s = w.sum()
    return x0 + (xs * w).sum() / s, y0 + (ys * w).sum() / s, peak


def to_screen(H, p):
    v = H @ (p[0], p[1], 1.0)
    return v[0] / v[2], v[1] / v[2]


class BlinkDetector:
    """Shot = dot vanishes for 1..max_gap frames, then reappears nearby (trigger unit blinks the laser)."""

    def __init__(self, max_gap=6, max_jump=40):
        self.max_gap, self.max_jump = max_gap, max_jump
        self.last, self.lost_t, self.gap = None, 0.0, 0

    def update(self, p, t):
        shot = None
        if p is None:
            if self.last:
                if self.gap == 0:
                    self.lost_t = t
                self.gap += 1
                if self.gap > self.max_gap:
                    self.last = None  # left the camera view, not a blink
        else:
            if self.last and self.gap and math.dist(p, self.last) < self.max_jump:
                shot = (self.lost_t, *self.last)
            self.last, self.gap = p, 0
        return shot


def open_cam(a):
    cap = cv2.VideoCapture(a.camera, cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, a.cam_w)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, a.cam_h)
    cap.set(cv2.CAP_PROP_FPS, a.cam_fps)
    if a.exposure is not None:
        cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 0.25)
        cap.set(cv2.CAP_PROP_EXPOSURE, a.exposure)
    if not cap.isOpened():
        sys.exit(f"Camera {a.camera} not found - try --camera 1")
    return cap


class CamSource:
    def __init__(self, a, H=None):
        self.cap, self.H, self.thresh = open_cam(a), H, a.thresh
        self.blink = BlinkDetector() if a.blink else None
        self.peak = 0

    def read(self):
        ok, f = self.cap.read()
        t = now()
        if not ok:
            sys.exit("Camera stopped")
        d = find_dot(f if f.ndim == 2 else cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), self.thresh)
        self.peak = d[2] if d else 0
        p = d[:2] if d else None
        shot = self.blink.update(p, t) if self.blink else None
        if self.H is not None:
            p = p and to_screen(self.H, p)
            shot = shot and (shot[0], *to_screen(self.H, shot[1:]))
        return t, p, shot


class MouseSource:
    def __init__(self, scr):
        self.p, self.clicks, self.peak, self.scr = None, [], 0, scr
        cv2.setMouseCallback(scr.name, self.cb)

    def cb(self, ev, x, y, *_):
        self.p = (x / self.scr.W, y / self.scr.H)
        if ev == cv2.EVENT_LBUTTONDOWN:
            self.clicks.append((now(), *self.p))

    def read(self):
        time.sleep(1 / 120)
        return now(), self.p, self.clicks.pop(0) if self.clicks else None


class Screen:
    name = "ClaySim"

    def __init__(self, a):
        self.W, self.H = a.width, a.height
        cv2.namedWindow(self.name, cv2.WINDOW_NORMAL)
        if a.windowed:
            cv2.resizeWindow(self.name, self.W // 2, self.H // 2)
        else:
            cv2.moveWindow(self.name, a.screen_x, a.screen_y)
            cv2.setWindowProperty(self.name, cv2.WND_PROP_FULLSCREEN, cv2.WINDOW_FULLSCREEN)

    def px(self, p):
        return int(p[0] * self.W), int(p[1] * self.H)

    def blank(self):
        img = np.zeros((self.H, self.W, 3), np.uint8)
        for i in range(1, 10):
            cv2.line(img, (self.W * i // 10, 0), (self.W * i // 10, self.H), (25, 25, 25), 1)
            cv2.line(img, (0, self.H * i // 10), (self.W, self.H * i // 10), (25, 25, 25), 1)
        return img

    def text(self, img, s, row=0, col=(200, 200, 200)):
        cv2.putText(img, s, (20, 40 + 36 * row), cv2.FONT_HERSHEY_SIMPLEX, 0.9, col, 2)

    def show(self, img):
        cv2.imshow(self.name, img)
        return cv2.waitKeyEx(1)


class Fps:
    def __init__(self):
        self.ts = deque(maxlen=60)

    def tick(self, t):
        self.ts.append(t)
        return (len(self.ts) - 1) / (self.ts[-1] - self.ts[0]) if len(self.ts) > 1 else 0


class Target:
    """Simple left-to-right crosser (about 2 s), for swing practice only - no shot travel time."""
    period = 2.4

    def pos(self, t):
        f = (t % self.period) / self.period * 1.3 - 0.15
        return f, 0.45 - 0.25 * math.sin(math.pi * min(max(f, 0), 1))


def preview(a):
    src, fps = CamSource(a), Fps()
    while True:
        ok, f = src.cap.read()
        t = now()
        if not ok:
            sys.exit("Camera stopped")
        g = f if f.ndim == 2 else cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        d = find_dot(g, a.thresh)
        img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        if d:
            cv2.circle(img, (int(d[0]), int(d[1])), 12, (0, 0, 255), 2)
        s = f"{fps.tick(t):.0f} fps  {g.shape[1]}x{g.shape[0]}  thresh {a.thresh} (+/-)  "
        s += f"dot {d[0]:.1f},{d[1]:.1f} peak {d[2]:.0f}" if d else "no dot"
        cv2.putText(img, s, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.imshow("preview", img)
        k = cv2.waitKey(1) & 0xFF
        if k in (27, ord("q")):
            break
        a.thresh = min(250, a.thresh + 5) if k == ord("+") else max(10, a.thresh - 5) if k == ord("-") else a.thresh


def calibrate(a):
    scr = Screen(a)
    src, hist, cam_pts, last_key = CamSource(a), deque(maxlen=12), [], None
    for i, m in enumerate(GRID):
        hist.clear()
        while True:
            t, p, shot = src.read()
            if p:
                hist.append(p)
            img = scr.blank()
            c = scr.px(m)
            cv2.circle(img, c, 30, (0, 0, 255), 3)
            cv2.drawMarker(img, c, (255, 255, 255), cv2.MARKER_CROSS, 80, 2)
            scr.text(img, f"Hold on marker {i + 1}/9 and fire.  Dot: {'seen' if p else 'NOT SEEN'}   Esc = quit")
            k = scr.show(img)
            if k == 27:
                return
            if k != -1:
                last_key = k
            if (shot or k in a.trigger_keys) and len(hist) >= 6:
                cam_pts.append(np.mean(hist, axis=0))
                break
    dst = np.float32(GRID)
    H, _ = cv2.findHomography(np.float32(cam_pts), dst, 0)
    err = np.array([to_screen(H, p) for p in cam_pts]) - dst
    rms = float(np.sqrt((err ** 2).sum(1).mean()))
    json.dump({"H": H.tolist(), "cam_points": np.array(cam_pts).tolist(), "rms": rms}, open(a.calib, "w"), indent=1)
    mm = f" = {rms * a.screen_width_m * 1000:.0f} mm on screen" if a.screen_width_m else ""
    print(f"Saved {a.calib}. RMS error {rms * 100:.2f}% of screen width{mm}. Last key code: {last_key}")


def live(a, sim=False):
    scr = Screen(a)
    if sim:
        src = MouseSource(scr)
    else:
        try:
            H = np.array(json.load(open(a.calib))["H"])
        except FileNotFoundError:
            sys.exit(f"No {a.calib} - run: python tracker.py calibrate")
        src = CamSource(a, H)
    udp, addr = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), (a.host, a.port)
    send = lambda **m: udp.sendto(json.dumps(m, separators=(",", ":")).encode(), addr)
    trail, shots, fps, tgt, use_tgt, last_key = deque(maxlen=60), deque(maxlen=8), Fps(), Target(), False, None
    fov = f"  true-scale HFOV {math.degrees(2 * math.atan(a.screen_width_m / (2 * a.distance_m))):.1f} deg" \
        if a.screen_width_m and a.distance_m else ""
    while True:
        t, p, shot = src.read()
        send(type="aim", t=t, x=p[0], y=p[1]) if p else send(type="aim", t=t, lost=1)
        if p:
            trail.append(p)
        img = scr.blank()
        tp = tgt.pos(t) if use_tgt else None
        if tp:
            cv2.circle(img, scr.px(tp), 14, (0, 140, 255), -1)
        if len(trail) > 1:
            cv2.polylines(img, [np.int32([scr.px(q) for q in trail])], False, (0, 200, 0), 2)
        if p:
            cv2.drawMarker(img, scr.px(p), (0, 255, 0), cv2.MARKER_CROSS, 40, 2)
        k = scr.show(img_hud(scr, img, fps.tick(t), src.peak, p, shots, fov, last_key))
        if k in (27, ord("q")):
            break
        if k == ord("t"):
            use_tgt = not use_tgt
        elif k == ord("c"):
            shots.clear()
        elif k != -1:
            last_key = k
            if k in a.trigger_keys and p:
                shot = (t, *p)
        if shot:
            send(type="shot", t=shot[0], age=now() - shot[0], x=shot[1], y=shot[2])
            note = ""
            if use_tgt:
                dx, dy = shot[1] - tgt.pos(shot[0])[0], shot[2] - tgt.pos(shot[0])[1]
                u = a.screen_width_m or 1
                unit = "m" if a.screen_width_m else "screen"
                note = f"{abs(dx) * u:.2f} {unit} {'ahead' if dx > 0 else 'behind'}, " \
                       f"{abs(dy) * u * scr.H / scr.W:.2f} {'low' if dy > 0 else 'high'}"
            shots.append((shot[1:], note))


def img_hud(scr, img, fps, peak, p, shots, fov, last_key):
    for i, (q, note) in enumerate(shots):
        cv2.circle(img, scr.px(q), 10, (0, 0, 255), 2)
        cv2.putText(img, str(i + 1), (scr.px(q)[0] + 12, scr.px(q)[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
    scr.text(img, f"{fps:.0f} fps  peak {peak:.0f}  {'aim ok' if p else 'NO DOT'}{fov}   last key {last_key}")
    scr.text(img, "t = test target   c = clear   Esc = quit", 1, (120, 120, 120))
    if shots and shots[-1][1]:
        scr.text(img, f"Shot {len(shots)}: {shots[-1][1]}", 2, (0, 200, 255))
    return img


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["preview", "calibrate", "run", "sim"])
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--cam-w", type=int, default=1280)
    ap.add_argument("--cam-h", type=int, default=800)
    ap.add_argument("--cam-fps", type=int, default=120)
    ap.add_argument("--exposure", type=float, help="manual exposure (DirectShow: e.g. -7)")
    ap.add_argument("--thresh", type=int, default=120, help="dot brightness threshold 0-255")
    ap.add_argument("--no-blink", dest="blink", action="store_false", help="disable shot-by-laser-blink")
    ap.add_argument("--trigger-keys", type=lambda s: [int(x) for x in s.split(",")], default=[32, 13],
                    help="key codes that count as a shot (default space,enter); 'last key' on screen shows codes")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--screen-x", type=int, default=1920, help="projector desktop X offset")
    ap.add_argument("--screen-y", type=int, default=0)
    ap.add_argument("--windowed", action="store_true")
    ap.add_argument("--screen-width-m", type=float, help="projected image width in metres")
    ap.add_argument("--distance-m", type=float, help="shooter's eye to screen in metres")
    ap.add_argument("--calib", default="calib.json")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7777)
    a = ap.parse_args(argv)
    {"preview": preview, "calibrate": calibrate, "run": live, "sim": lambda a: live(a, True)}[a.mode](a)
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
