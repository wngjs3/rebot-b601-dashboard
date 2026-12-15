"""시뮬레이션 창을 늘 보이게 한다(맥 전용). 창을 띄운 직후 같은 프로그램에서 bring() 을 부른다.

창을 화면 오른쪽 위로 옮기고 다른 앱 창보다 위에 고정한다. 다른 앱을 눌러도 가려지지 않는다.
"""
import subprocess
import os
import sys


def _pin():
    from AppKit import NSApp, NSFloatingWindowLevel, NSScreen
    from Foundation import NSMakeRect
    area = NSScreen.mainScreen().visibleFrame()
    w, h = min(900, area.size.width * 0.55), min(620, area.size.height * 0.62)
    for win in NSApp.windows():
        if win.isVisible() and win.frame().size.width > 200:
            win.setLevel_(NSFloatingWindowLevel)
            win.setFrame_display_(NSMakeRect(area.origin.x + area.size.width - w - 12, area.origin.y + area.size.height - h - 12, w, h), True)
            win.orderFrontRegardless()


def bring():
    try:
        from Foundation import NSOperationQueue
        NSOperationQueue.mainQueue().addOperationWithBlock_(_pin)  # 창은 주 스레드에서만 만질 수 있다
    except ImportError:
        script = f'tell application "System Events" to set frontmost of (first process whose unix id is {os.getpid()}) to true'
        subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    sys.exit(__doc__)
