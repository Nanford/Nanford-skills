"""Small CPU rasterizer for planar faces; produces PNG using the stdlib."""
from array import array
from math import ceil
import struct
import zlib


class Plate:
    def __init__(self, width, height, background):
        self.w, self.h = width, height
        self.pixels = bytearray(bytes(background) * (width * height))
        self.depth = array("f", [float("-inf")]) * (width * height)

    def polygon(self, coords, rgb, occlusion=False):
        w, h, pixels, depth = self.w, self.h, self.pixels, self.depth
        color = bytes(rgb)
        edges = list(zip(coords, coords[1:] + coords[:1]))
        yrange = range(max(0, ceil(min(p[1] for p in coords) - .5)),
                       min(h, ceil(max(p[1] for p in coords) - .5)))
        for iy in yrange:
            hits = []
            for (xa, ya, za), (xb, yb, zb) in edges:
                y = iy + .5
                if min(ya, yb) <= y < max(ya, yb):
                    t = (y - ya) / (yb - ya)
                    hits.append((xa + t*(xb-xa), za + t*(zb-za)))
            hits.sort()
            for (xa, za), (xb, zb) in zip(hits[::2], hits[1::2]):
                left, right = max(0, ceil(xa - .5)), min(w, ceil(xb - .5))
                if right <= left:
                    continue
                start = iy * w
                if not occlusion:
                    pixels[(start+left)*3:(start+right)*3] = color * (right-left)
                else:
                    step = (zb-za) / (xb-xa)
                    z = za + step*(left+.5-xa)
                    for i in range(start+left, start+right):
                        if z >= depth[i]:
                            depth[i] = z
                            pixels[i*3:i*3+3] = color
                        z += step

    def edge(self, a, b, rgb, thickness=1, clip=True):
        w, h = self.w, self.h
        steps = max(1, ceil(max(abs(a[0]-b[0]), abs(a[1]-b[1]))))
        color = bytes(rgb)
        for i in range(steps + 1):
            t = i / steps
            x, y = (round(a[j] + (b[j]-a[j])*t) for j in (0, 1))
            z = a[2] + (b[2]-a[2])*t
            for dy in range(thickness):
                for dx in range(thickness):
                    xx, yy = x+dx, y+dy
                    if 0 <= xx < w and 0 <= yy < h:
                        idx = yy*w+xx
                        if not clip or z+.06 >= self.depth[idx]:
                            self.pixels[idx*3:idx*3+3] = color

    def mark_demo(self):
        glyphs = ("111#101#101#101#111", "111#100#110#100#111",
                  "101#111#111#101#101", "111#101#101#101#111")
        x, y, scale = 42, 42, max(3, self.w//420)
        self.polygon([(x-12,y-12,0),(x+16*scale+8,y-12,0),
                      (x+16*scale+8,y+5*scale+12,0),(x-12,y+5*scale+12,0)],
                     (239, 218, 178))
        for i, glyph in enumerate(glyphs):
            for j, row in enumerate(glyph.split("#")):
                for k, value in enumerate(row):
                    if value == "1":
                        xx, yy = x + (4*i+k)*scale, y + j*scale
                        self.polygon([(xx,yy,0),(xx+scale,yy,0),
                                      (xx+scale,yy+scale,0),(xx,yy+scale,0)],
                                     (94, 54, 34))

    def save(self, path):
        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data +
                    struct.pack(">I", zlib.crc32(tag+data)))
        stride = self.w*3
        rows = b"".join(b"\0" + self.pixels[i:i+stride]
                        for i in range(0, len(self.pixels), stride))
        with path.open("xb") as target:
            target.write(b"\x89PNG\r\n\x1a\n")
            target.write(chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)))
            target.write(chunk(b"pHYs", struct.pack(">IIB", 11811, 11811, 1)))
            target.write(chunk(b"IDAT", zlib.compress(rows, level=6)))
            target.write(chunk(b"IEND", b""))

