"""위 카메라 화면을 따로 창으로 보여 준다. claude_drive.py serve 가 알아서 띄우고 끌 때 같이 닫는다."""
import os
import sys
import time
from pathlib import Path

import cv2

LIVE = Path(__file__).resolve().parents[1] / "out/drive/live.jpg"
NAME, parent, seen, img = "robot camera (top view)", int(sys.argv[1]), 0, None
cv2.namedWindow(NAME, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
x, y, h = 20, 40, 480
try:  # 시뮬레이션 창(harness/front.py 가 오른쪽 위에 둔다) 바로 아래, 남은 높이에 맞춘다
    from AppKit import NSScreen
    f, v = NSScreen.mainScreen().frame(), NSScreen.mainScreen().visibleFrame()
    top = f.size.height - v.origin.y - v.size.height
    y = int(top + min(620, v.size.height * 0.62) - 20)  # 창 제목 줄만큼 아래로 밀려 열린다
    h = int(min(480, top + v.size.height - y - 64))
    x = int(v.origin.x + v.size.width - 12 - h * 4 / 3)
except ImportError:
    pass
placed = False
cv2.setWindowProperty(NAME, cv2.WND_PROP_TOPMOST, 1)
while True:
    try:
        os.kill(parent, 0)
        t = LIVE.stat().st_mtime_ns
        if t != seen:
            new = cv2.imread(str(LIVE))
            if new is not None:
                img, seen = new, t
    except FileNotFoundError:
        pass
    except ProcessLookupError:
        break
    if img is not None:
        cv2.imshow(NAME, img)
        if not placed:  # 첫 화면이 나온 뒤에야 크기가 먹는다
            cv2.waitKey(200)
            cv2.resizeWindow(NAME, int(h * 4 / 3), h)
            cv2.moveWindow(NAME, x, y)
            placed = True
    cv2.waitKey(60)
    if cv2.getWindowProperty(NAME, cv2.WND_PROP_VISIBLE) < 1:
        break
    time.sleep(0.02)
