"""Hardware-free checks: python test_tracker.py"""
import numpy as np, cv2
from tracker import find_dot, BlinkDetector, to_screen, GRID


def frame(x=None, y=None, noise=20):
    g = np.random.default_rng(1).integers(0, noise, (800, 1280)).astype(np.uint8)
    if x is not None:
        yy, xx = np.indices(g.shape)
        g = np.maximum(g, (230 * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / 8)).astype(np.uint8))
    return g


def test_dot():
    assert find_dot(frame(), 120) is None
    x, y, _ = find_dot(frame(640.3, 400.7), 120)
    assert abs(x - 640.3) < 0.3 and abs(y - 400.7) < 0.3, (x, y)
    big = frame(); big[100:300, 100:300] = 255
    assert find_dot(big, 120) is None  # large bright area rejected


def test_blink():
    b, shots = BlinkDetector(), []
    seq = [(100, 100), (102, 100), None, None, (106, 100), (108, 100)] + [None] * 10 + [(500, 500)]
    for i, p in enumerate(seq):
        s = b.update(p, i / 120)
        if s:
            shots.append(s)
    assert len(shots) == 1 and shots[0][1:] == (102, 100) and abs(shots[0][0] - 2 / 120) < 1e-9, shots


def test_homography():
    true = cv2.getPerspectiveTransform(np.float32([[0, 0], [1, 0], [1, 1], [0, 1]]),
                                       np.float32([[200, 120], [1100, 150], [1080, 700], [230, 680]]))
    cam = [to_screen(true, g) for g in GRID]
    H, _ = cv2.findHomography(np.float32(cam), np.float32(GRID), 0)
    assert max(abs(np.subtract(to_screen(H, c), g)).max() for c, g in zip(cam, GRID)) < 1e-6


if __name__ == "__main__":
    test_dot(); test_blink(); test_homography(); print("All tests passed")
