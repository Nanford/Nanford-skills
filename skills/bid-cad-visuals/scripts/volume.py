"""Geometry checks and fixed orthographic camera views of one body."""
from math import cos, sin, radians
from cpu_png import Plate

VIEWS = (
    ("01-birdseye.png", "建筑体量鸟瞰示意", -55, 42),
    ("02-front.png", "建筑体量低视角示意", -103, 16),
    ("03-side.png", "建筑体量侧向轴测示意", 26, 28),
)


def _cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def normalize(raw, unit_m):
    x0, y0 = min(x for x, _ in raw), min(y for _, y in raw)
    xy = [((x-x0)*unit_m, (y-y0)*unit_m) for x, y in raw]
    w, d = max(x for x, _ in xy), max(y for _, y in xy)
    if not (1e-6 < min(w, d) <= max(w, d) <= 1e6):
        raise ValueError("平面范围异常，请核对CAD单位和坐标")
    if len(set(xy)) != len(xy):
        raise ValueError("轮廓存在重复顶点")
    edges = list(zip(xy, xy[1:] + xy[:1]))
    eps = max(w, d)**2 * 1e-12

    def between(a, b, c):
        return all(min(a[i], b[i]) <= c[i] <= max(a[i], b[i]) for i in (0, 1))

    for i, (a, b) in enumerate(edges):
        for j in range(i+2, len(edges)):
            if i == 0 and j == len(edges)-1:
                continue
            c, e = edges[j]
            u, v = _cross(a,b,c), _cross(a,b,e)
            p, q = _cross(c,e,a), _cross(c,e,b)
            if (((u > eps and v < -eps) or (v > eps and u < -eps)) and
                ((p > eps and q < -eps) or (q > eps and p < -eps))) or any((
                abs(u) <= eps and between(a,b,c), abs(v) <= eps and between(a,b,e),
                abs(p) <= eps and between(c,e,a), abs(q) <= eps and between(c,e,b),
            )):
                raise ValueError("轮廓自交或自接触，不能出图")
    twice = sum(a[0]*b[1]-b[0]*a[1] for a, b in edges)
    if abs(twice) <= eps:
        raise ValueError("轮廓面积为零")
    if twice < 0:
        xy.reverse()
    return xy, (x0, y0), (w, d), abs(twice)/2


def paint(xy, height, yaw, elev, destination, demo=False, size=(1800, 1200)):
    w, h = size
    yaw, elev = radians(yaw), radians(elev)
    cy, sy, ce, se = cos(yaw), sin(yaw), cos(elev), sin(elev)

    def project(p):
        x, y, z = p
        u = cy*x + sy*y
        return (-sy*x + cy*y, -(-se*u + ce*z), ce*u + se*z)

    bottom = [(x,y,0.) for x,y in xy]
    top = [(x,y,height) for x,y in xy]
    shadow_offset = height*.23
    shadow = [(x+shadow_offset,y+shadow_offset*.65,0.) for x,y in xy]
    world = bottom + top + shadow
    coords = [project(x) for x in world]
    left, right = min(t[0] for t in coords), max(t[0] for t in coords)
    top_v, bot_v = min(t[1] for t in coords), max(t[1] for t in coords)
    scale = min(w*.78/max(1e-6, right-left), h*.73/max(1e-6, bot_v-top_v))

    def plate(p):
        a, b, c = project(p)
        return (w/2+scale*(a-(left+right)/2),
                h*.52+scale*(b-(top_v+bot_v)/2), c)

    paper = Plate(w, h, (250, 251, 252))
    paper.polygon([plate(p) for p in shadow], (213, 221, 229))
    ink, roof = (49, 77, 99), (180, 209, 218)
    faces = []
    n = len(xy)
    for i in range(n):
        j = (i+1)%n
        dx, dy = xy[j][0]-xy[i][0], xy[j][1]-xy[i][1]
        light = max(-1., min(1., (.8*dy-.6*dx) / (dx*dx+dy*dy)**.5))
        shade = tuple(round(c+28*light) for c in (132, 169, 188))
        faces.append(([plate(p) for p in (bottom[i],bottom[j],top[j],top[i])], shade))
    faces.append(([plate(p) for p in top], roof))
    for points, shade in faces:
        paper.polygon(points, shade, occlusion=True)
    for points, _ in faces:
        for a, b in zip(points, points[1:]+points[:1]):
            paper.edge(a, b, ink, thickness=max(1,w//900))
    if demo:
        paper.mark_demo()
    paper.save(destination)

