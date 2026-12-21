#!/usr/bin/env python3
"""Generate FPK icons with no third-party dependencies.

Draws a router/hub branch diagram on the accent-blue field, using 3x
supersampling for antialiasing. Produces sRGB RGBA PNGs.
"""
import math
import struct
import zlib
from pathlib import Path

ACCENT = (26, 75, 224)       # #1a4be0 white-link-blue
WHITE = (255, 255, 255)
SS = 3                        # supersampling factor
RADIUS_RATIO = 0.22           # rounded-square corner radius


def rounded_square(x, y, size):
    """Signed test: inside rounded square with corner radius."""
    half = size / 2.0
    r = size * RADIUS_RATIO
    cx, cy = half, half
    dx = abs(x - cx) - (half - r)
    dy = abs(y - cy) - (half - r)
    if dx < 0 and dy < 0:
        return True
    return dx * dx + dy * dy <= r * r


def dist_to_segment(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    length2 = vx * vx + vy * vy
    if length2 == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / length2))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def draw(size):
    s = size * SS
    # hub at center-bottom, three branches fanning up
    hub = (0.5 * s, 0.66 * s)
    leaves = [(0.24 * s, 0.34 * s), (0.5 * s, 0.26 * s), (0.76 * s, 0.34 * s)]
    stroke = 0.026 * s
    hub_r = 0.085 * s
    leaf_r = 0.055 * s
    row_bytes = size * 4
    raw = bytearray()

    for iy in range(size):
        row = bytearray()
        for ix in range(size):
            r = g = b = a = 0
            for sy in range(SS):
                for sx in range(SS):
                    x = ix * SS + sx + 0.5
                    y = iy * SS + sy + 0.5
                    if not rounded_square(x, y, s):
                        continue
                    cr, cg, cb = ACCENT
                    # lines
                    on_line = any(
                        dist_to_segment(x, y, hub[0], hub[1], lx, ly) <= stroke / 2
                        for lx, ly in leaves
                    )
                    on_hub = math.hypot(x - hub[0], y - hub[1]) <= hub_r
                    on_leaf = any(math.hypot(x - lx, y - ly) <= leaf_r for lx, ly in leaves)
                    if on_line or on_hub or on_leaf:
                        cr, cg, cb = WHITE
                    r += cr
                    g += cg
                    b += cb
                    a += 255
            n = SS * SS
            row += bytes((r // n, g // n, b // n, a // n))
        raw.append(0)  # filter type 0
        raw.extend(row)

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data
                + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    ihdr = struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0)
    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', ihdr)
           + chunk(b'IDAT', zlib.compress(bytes(raw), 9))
           + chunk(b'IEND', b''))
    return png


def main():
    root = Path(__file__).resolve().parent.parent
    targets = [
        (64, root / 'ICON.PNG'),
        (256, root / 'ICON_256.PNG'),
        (64, root / 'app/ui/images/icon_64.png'),
        (256, root / 'app/ui/images/icon_256.png'),
    ]
    for size, path in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(draw(size))
        print(f'{path.relative_to(root)}: {size}x{size}, {path.stat().st_size} bytes')


if __name__ == '__main__':
    main()
