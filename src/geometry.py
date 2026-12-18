"""board-mech-check 几何内核。

统一用「可数学表示的形状」描述板卡轮廓 / 孔：
  - Polygon      任意多边形（直线边）
  - Circle       圆
  - Ellipse      椭圆
  - RoundedRect  圆角矩形（离散化后以 Polygon 表示）

坐标约定：与嘉立创EDA PCB 一致（单位 mil，Y 向下为负）。本模块只做纯几何，不依赖 EDA。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, List, Sequence, Tuple

Point = Tuple[float, float]


@dataclass
class BBox:
    minx: float
    miny: float
    maxx: float
    maxy: float

    @property
    def width(self) -> float:
        return self.maxx - self.minx

    @property
    def height(self) -> float:
        return self.maxy - self.miny

    def union(self, other: "BBox") -> "BBox":
        return BBox(
            min(self.minx, other.minx), min(self.miny, other.miny),
            max(self.maxx, other.maxx), max(self.maxy, other.maxy),
        )


class Shape:
    """形状接口。任何「数学上能表示」的轮廓实现这三个方法就能接进来。"""
    kind = "shape"

    def contains(self, x: float, y: float) -> bool:  # 点是否在形状内
        raise NotImplementedError

    def distance_to_boundary(self, x: float, y: float) -> float:  # 点到边界的最短距离
        raise NotImplementedError

    def bbox(self) -> BBox:  # 外接矩形
        raise NotImplementedError

    def area(self) -> float:  # 面积
        raise NotImplementedError


# ---------------------------------------------------------------- helpers

def _seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def point_in_polygon(x: float, y: float, pts: Sequence[Point]) -> bool:
    inside = False
    n = len(pts)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def polygon_area(pts: Sequence[Point]) -> float:
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def _discretize_arc(cx: float, cy: float, r: float, a0: float, a1: float, n: int) -> List[Point]:
    """在 [a0, a1]（弧度）上采样圆弧点（含两端）。"""
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n),
             cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]


# ---------------------------------------------------------------- shapes

class Polygon(Shape):
    kind = "polygon"

    def __init__(self, points: Sequence[Point]):
        if len(points) < 3:
            raise ValueError("polygon needs >= 3 points")
        self.points: List[Point] = [(float(p[0]), float(p[1])) for p in points]

    def contains(self, x, y):
        return point_in_polygon(x, y, self.points)

    def distance_to_boundary(self, x, y):
        pts = self.points
        n = len(pts)
        best = float("inf")
        for i in range(n):
            ax, ay = pts[i]
            bx, by = pts[(i + 1) % n]
            d = _seg_dist(x, y, ax, ay, bx, by)
            if d < best:
                best = d
        return best

    def bbox(self):
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return BBox(min(xs), min(ys), max(xs), max(ys))

    def area(self):
        return polygon_area(self.points)


class Circle(Shape):
    kind = "circle"

    def __init__(self, cx: float, cy: float, r: float):
        self.cx, self.cy, self.r = float(cx), float(cy), float(r)

    def contains(self, x, y):
        return (x - self.cx) ** 2 + (y - self.cy) ** 2 <= self.r ** 2

    def distance_to_boundary(self, x, y):
        return abs(math.hypot(x - self.cx, y - self.cy) - self.r)

    def bbox(self):
        return BBox(self.cx - self.r, self.cy - self.r, self.cx + self.r, self.cy + self.r)

    def area(self):
        return math.pi * self.r * self.r


class Ellipse(Shape):
    """椭圆：中心 (cx,cy)，半轴 rx/ry，旋转角 rot_deg（度，绕中心顺时针为正，Y 向下坐标系）。"""
    kind = "ellipse"

    def __init__(self, cx: float, cy: float, rx: float, ry: float, rot_deg: float = 0.0,
                 samples: int = 360):
        self.cx, self.cy, self.rx, self.ry = float(cx), float(cy), float(rx), float(ry)
        self.rot_deg = float(rot_deg)
        # 用离散多边形做距离/包围盒（足够精度，数学上椭圆无缝支持）
        rad = math.radians(self.rot_deg)
        cr, sr = math.cos(rad), math.sin(rad)
        pts = []
        for i in range(samples):
            t = 2 * math.pi * i / samples
            ex, ey = self.rx * math.cos(t), self.ry * math.sin(t)
            pts.append((self.cx + ex * cr - ey * sr, self.cy + ex * sr + ey * cr))
        self._poly = Polygon(pts)

    def contains(self, x, y):
        return self._poly.contains(x, y)

    def distance_to_boundary(self, x, y):
        return self._poly.distance_to_boundary(x, y)

    def bbox(self):
        return self._poly.bbox()

    def area(self):
        return math.pi * self.rx * self.ry


class RoundedRect(Shape):
    """圆角矩形：左上角 (x, y)，宽 w，高 h，圆角半径 r。

    注意：与 EasyEDA 一致，矩形从 (x, y) 向右、向下延伸（下边是 y - h）。
    """
    kind = "rounded_rect"

    def __init__(self, x: float, y: float, w: float, h: float, r: float = 0.0,
                 rot_deg: float = 0.0, corner_samples: int = 8):
        self.x, self.y, self.w, self.h, self.r = float(x), float(y), float(w), float(h), float(r)
        self._poly = Polygon(self._make_points(corner_samples, rot_deg))

    def _make_points(self, n: int, rot_deg: float) -> List[Point]:
        x, y, w, h, r = self.x, self.y, self.w, self.h, self.r
        r = max(0.0, min(r, w / 2, h / 2))
        pts: List[Point] = []
        if r <= 0:
            pts = [(x, y), (x + w, y), (x + w, y - h), (x, y - h)]
        else:
            # 上边（左→右）
            pts.append((x + r, y))
            pts.append((x + w - r, y))
            # 右上角
            pts += _discretize_arc(x + w - r, y - r, r, math.pi / 2, 0.0, n)[1:]
            # 右边
            pts.append((x + w, y - h + r))
            # 右下角
            pts += _discretize_arc(x + w - r, y - h + r, r, 0.0, -math.pi / 2, n)[1:]
            # 下边
            pts.append((x + r, y - h))
            # 左下角
            pts += _discretize_arc(x + r, y - h + r, r, -math.pi / 2, -math.pi, n)[1:]
            # 左边
            pts.append((x, y - r))
            # 左上角
            pts += _discretize_arc(x + r, y - r, r, math.pi, math.pi / 2, n)[1:-1]
        if rot_deg:
            cx = x + w / 2.0
            cy = y - h / 2.0
            a = math.radians(rot_deg)
            ca, sa = math.cos(a), math.sin(a)
            pts = [(cx + (px - cx) * ca - (py - cy) * sa,
                    cy + (px - cx) * sa + (py - cy) * ca) for (px, py) in pts]
        return pts

    def contains(self, x, y):
        return self._poly.contains(x, y)

    def distance_to_boundary(self, x, y):
        return self._poly.distance_to_boundary(x, y)

    def bbox(self):
        return self._poly.bbox()

    def area(self):
        return self._poly.area()


# ---------------------------------------------------------------- EasyEDA 源解析

def shape_from_easyeda_source(src) -> Shape:
    """把 EasyEDA 的多边形源数组（PolygonSourceArray）转成 Shape。

    已支持：
      ['R', x, y, w, h, rot, radius]   矩形/圆角矩形（左上角 + 宽高，向下延伸）
      ['CIRCLE', cx, cy, r]           圆
      [x1,y1,x2,y2,...]               纯点列 → 多边形
    数学上可表示的其它形状（椭圆、旋转圆弧等）可在这里扩展，不影响上层。
    """
    if not isinstance(src, (list, tuple)) or len(src) == 0:
        raise ValueError(f"unrecognized shape source: {src!r}")
    if isinstance(src[0], str):
        cmd = src[0].upper()
        if cmd == "R":
            x, y, w, h = src[1], src[2], src[3], src[4]
            rot = src[5] if len(src) > 5 else 0
            radius = src[6] if len(src) > 6 else 0
            return RoundedRect(x, y, w, h, radius, rot)
        if cmd == "CIRCLE":
            return Circle(src[1], src[2], src[3])
        if cmd == "ELLIPSE":
            # 预留：['ELLIPSE', cx, cy, rx, ry, rot_deg]
            return Ellipse(src[1], src[2], src[3], src[4], src[5] if len(src) > 5 else 0)
        raise NotImplementedError(f"shape command `{cmd}` not supported yet: {src!r}")
    # plain numbers
    nums = [float(v) for v in src]
    if len(nums) % 2 != 0 or len(nums) < 6:
        raise ValueError(f"bad point list: {src!r}")
    pts = [(nums[i], nums[i + 1]) for i in range(0, len(nums), 2)]
    return Polygon(pts)


def bbox_of(shapes: Iterable[Shape]) -> BBox:
    bx = None
    for s in shapes:
        b = s.bbox()
        bx = b if bx is None else bx.union(b)
    if bx is None:
        raise ValueError("no shapes")
    return bx
