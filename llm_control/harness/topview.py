"""탑뷰 사진 한 장에서 물건의 로봇 좌표를 찾는다. 시뮬레이션과 실물 공용.

1) 맞추기: 탁자에 스티커 4개 이상을 붙이고, 집게 끝을 하나씩 대서 로봇 좌표(m)를 적고,
   같은 스티커의 사진 위치(픽셀)와 짝지어 Table.fit 에 준다. 카메라나 로봇 받침이 움직이면 다시 한다.
2) 찾기: 물건 안의 아무 픽셀 하나(seed)를 주면 그 색 덩어리의 중심, 방향, 크기를 돌려준다.
   seed 는 사진을 본 Codex 나 사람이 고른다.

픽셀 좌표 읽기: .venv/bin/python -m harness.topview click 사진.jpg   (클릭하면 픽셀이 찍힌다, 아무 키나 누르면 끝)
"""
import json
import sys
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Found:
    px: tuple        # 사진 속 중심(픽셀)
    xy: np.ndarray   # 로봇 좌표(m)
    yaw: float       # 긴 변의 방향(rad, 로봇 좌표)
    size: tuple      # (긴 변, 짧은 변) m
    mask: np.ndarray


class Table:
    """탁자 면의 픽셀 -> 로봇 x, y 변환.

    cam_xy, cam_h: 카메라 바로 아래 지점의 로봇 좌표와 탁자에서 카메라까지 높이(m). 자로 잰다.
    주면 높이가 있는 물건이 바깥으로 밀려 보이는 것을 바로잡는다.
    """

    def __init__(self, H, cam_xy=None, cam_h=None):
        self.H, self.cam_xy, self.cam_h = np.asarray(H, float), cam_xy, cam_h

    @classmethod
    def fit(cls, pixels, robot_xy, cam_xy=None, cam_h=None):
        px, xy = np.asarray(pixels, np.float64), np.asarray(robot_xy, np.float64)
        if len(px) < 4 or len(px) != len(xy):
            raise ValueError("짝지은 점이 4개 이상 필요합니다")
        H, _ = cv2.findHomography(px, xy)
        if H is None:
            raise ValueError("변환을 못 구했습니다. 점들이 한 줄에 있지 않은지 보세요")
        return cls(H, cam_xy, cam_h)

    def to_robot(self, px, height=0.0):
        p = np.atleast_2d(np.asarray(px, np.float64))
        xy = cv2.perspectiveTransform(p[None], self.H)[0]
        if height and self.cam_xy is not None and self.cam_h:
            c = np.asarray(self.cam_xy, float)
            xy = c + (xy - c) * (1 - height / self.cam_h)
        return xy[0] if np.ndim(px) == 1 else xy

    def check(self, pixels, robot_xy):
        """맞추기에 쓰지 않은 점으로 잰 오차(m). 점 4개로 맞추면 그 4개의 오차는 늘 0 이라 의미가 없다."""
        return np.linalg.norm(self.to_robot(np.asarray(pixels, float)) - np.asarray(robot_xy), axis=1)

    def save(self, path):
        json.dump({"H": self.H.tolist(), "cam_xy": None if self.cam_xy is None else list(map(float, self.cam_xy)),
                   "cam_h": self.cam_h}, open(path, "w"))

    @classmethod
    def load(cls, path):
        return cls(**json.load(open(path)))


def segment(img, seed, tol=28):
    """seed 픽셀과 색이 비슷하고 이어진 덩어리의 마스크. 밝기 차이(그림자)는 색 차이보다 덜 본다."""
    lab = cv2.cvtColor(cv2.GaussianBlur(img, (5, 5), 0), cv2.COLOR_BGR2LAB).astype(np.float32)
    x, y = int(round(seed[0])), int(round(seed[1]))
    ref = np.median(lab[max(0, y - 2):y + 3, max(0, x - 2):x + 3].reshape(-1, 3), axis=0)
    near = (np.linalg.norm((lab - ref) * [0.4, 1, 1], axis=2) < tol).astype(np.uint8)
    # 물건에 붙은 같은 색의 가는 선(테이프 등)은 떼어 낸다
    near = cv2.morphologyEx(near, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    _, labels = cv2.connectedComponents(near)
    if labels[y, x] == 0:
        raise ValueError(f"seed {seed} 자리에서 덩어리를 못 찾았습니다")
    return (labels == labels[y, x]).astype(np.uint8)


def spot(img, empty, thresh=22, min_px=150, area=None):
    """고정 카메라 전용: 물건을 놓기 전 빈 탁자 사진과 비교해 새로 생긴 것들의 seed 픽셀 목록을 돌려준다.

    두 사진 모두 팔을 같은 자세로 치우고 찍는다. area: 볼 범위(x0, y0, x1, y1 픽셀). 카메라가 움직였으면 빈 사진부터 다시.
    """
    lab = [cv2.cvtColor(cv2.GaussianBlur(i, (5, 5), 0), cv2.COLOR_BGR2LAB).astype(np.float32) for i in (img, empty)]
    diff = (np.linalg.norm((lab[0] - lab[1]) * [0.3, 1, 1], axis=2) > thresh).astype(np.uint8)  # 그림자는 밝기만 바꾸므로 덜 본다
    if area:
        x0, y0, x1, y1 = area
        keep = np.zeros_like(diff)
        keep[y0:y1, x0:x1] = 1
        diff *= keep
    diff = cv2.morphologyEx(diff, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(diff)
    seeds = []
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= min_px:  # 덩어리에서 가장 안쪽 점
            seeds.append(cv2.minMaxLoc(cv2.distanceTransform((labels == i).astype(np.uint8), cv2.DIST_L2, 5))[3])
    return seeds


def find(img, seed, table, height=0.0, tol=28, max_area=0.15, width=None):
    """물건 하나를 찾는다. height, width 는 자로 잰 높이와 짧은 변(m).

    배경까지 번졌거나, 잰 폭과 사진 속 폭이 35% 넘게 다르면 ValueError(엉뚱한 것을 잡으러 가지 않게).
    """
    mask = segment(img, seed, tol)
    if mask.mean() > max_area:
        raise ValueError(f"덩어리가 사진의 {mask.mean():.0%} 입니다. 배경을 집었을 수 있으니 seed 나 tol 을 바꾸세요")
    contour = max(cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
    m = cv2.moments(contour)
    if m["m00"] < 30:
        raise ValueError("덩어리가 너무 작습니다")
    px = (m["m10"] / m["m00"], m["m01"] / m["m00"])
    pts = table.to_robot(contour.reshape(-1, 2).astype(float), height).astype(np.float32)
    c = cv2.boxPoints(cv2.minAreaRect(pts))
    e = [c[1] - c[0], c[2] - c[1]]
    e.sort(key=np.linalg.norm, reverse=True)
    short = float(np.linalg.norm(e[1]))
    if width and abs(short - width) > 0.35 * width:
        raise ValueError(f"사진 속 폭 {short*1000:.0f}mm 가 잰 폭 {width*1000:.0f}mm 와 다릅니다. 옆 물건과 붙었거나 가려졌을 수 있습니다")
    return Found(px, table.to_robot(px, height), float(np.arctan2(e[0][1], e[0][0])),
                 (float(np.linalg.norm(e[0])), float(np.linalg.norm(e[1]))), mask)


def _click(path):
    img = cv2.imread(path)
    if img is None:
        raise SystemExit(f"사진을 못 읽었습니다: {path}")

    def on(ev, x, y, *_):
        if ev == cv2.EVENT_LBUTTONDOWN:
            print(f"[{x}, {y}]", flush=True)
            cv2.circle(img, (x, y), 5, (0, 255, 0), 2)
            cv2.imshow("click", img)

    cv2.imshow("click", img)
    cv2.setMouseCallback("click", on)
    cv2.waitKey(0)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "click":
        raise SystemExit(__doc__)
    _click(sys.argv[2])
