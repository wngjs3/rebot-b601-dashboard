"""Register a virtual cup handoff only on Studio's loopback simulator."""
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rebot_moves"))
from mcp_server import Robot, Live, serve, base_tools

if __name__ == "__main__":
    url = sys.argv[1]
    if urlsplit(url).hostname != "127.0.0.1":
        raise ValueError("Studio requires a local simulator")
    arm = Robot(url)
    if arm.state()["mode"] != "sim":
        raise ValueError("Simulation required")
    arm.moves["handoff"] = dict(meaning="가상 컵 건네기", steps=[
        dict(t=1.1, q=[-22, 4, -6, 4, 0, 0]),
        dict(t=.5, q=[-22, 4, -6, 4, 0, 0]),
        dict(t=1.1, q=[-22, 1, 7, 18, 0, 0]),
        dict(t=1.7, q=[24, 4, 7, 15, 0, 0]),
        dict(t=.9, q=[24, 4, -6, 4, 0, 0]),
        dict(t=.6, q=[24, 4, -6, 4, 0, 0]),
        dict(t=1.2, q=[0]*6),
    ])
    live = Live(arm)
    serve(base_tools(live), live)
