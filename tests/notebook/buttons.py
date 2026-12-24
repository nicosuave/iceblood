#!/usr/bin/env python3
"""buttons.py SHOT.bmp X Y WIDTH SCALE [full]: measures the window's own buttons in a screenshot of macOS.

The window's top left corner is at X, Y and it is WIDTH wide, in points of which each is SCALE pixels. Fails unless the
three buttons have macOS's size and distance, are at most 22 points below the window's top, and are level with the
sidebar button beside them and with "Run all" at the right end of the title bar. The window has to be light and active.
In full screen (`full`), where macOS hides its buttons, only the notebook's own have to be there, at the same height.
"""
import struct
import sys

# How far off, in points, a middle may be. Icons and buttons lie on whole pixels.
OFF = 0.75


class Image:
    def __init__(self, path):
        data = open(path, "rb").read()
        self.start, = struct.unpack_from("<I", data, 10)
        self.wide, self.high = struct.unpack_from("<ii", data, 18)
        self.bytes = struct.unpack_from("<H", data, 28)[0] // 8
        self.row = (self.wide * self.bytes + 3) // 4 * 4
        self.data = data

    def at(self, x, y):
        """Red, green and blue."""
        line = y if self.high < 0 else self.high - 1 - y
        b, g, r = self.data[self.start + line * self.row + x * self.bytes:][:3]
        return r, g, b


def main():
    image = Image(sys.argv[1])
    left, top, width, scale = (float(a) for a in sys.argv[2:6])
    full = len(sys.argv) > 6

    def box(x0, x1, wanted, y1=52):
        """The bounds of the pixels between x0 and x1 that are `wanted`, in points from the window's corner."""
        found = [(x, y) for y in range(round(top * scale), round((top + y1) * scale))
                 for x in range(round((left + x0) * scale), min(round((left + x1) * scale), image.wide))
                 if wanted(*image.at(x, y))]
        if not found:
            sys.exit(f"nothing of the wanted color between {x0} and {x1} points")
        xs, ys = [x for x, _ in found], [y for _, y in found]
        return (min(xs) / scale - left, min(ys) / scale - top, (max(xs) + 1) / scale - left, (max(ys) + 1) / scale - top)

    def middle(b):
        return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2

    lights = [] if full else [box(4, 100, color) for color in (
        lambda r, g, b: r > 180 and g < 150 and b < 150 and r - g > 80,
        lambda r, g, b: r > 200 and g > 150 and b < 120,
        lambda r, g, b: g > 150 and r < 130 and b < 130)]
    at = [middle(b) for b in lights]
    end = 0 if full else lights[2][2]
    level = 20 if full else at[0][1]
    side = box(end + 4, end + 40, lambda r, g, b: r + g + b < 500)
    run = box(width - 150, width - 50, lambda r, g, b: r + g + b < 150)

    wrong = []
    for name, b, (x, y) in zip(("close", "minimize", "zoom"), lights, at):
        print(f"{name}: middle {x:.1f}, {y:.1f}, size {b[2] - b[0]:.1f} x {b[3] - b[1]:.1f}")
        if not all(12 <= n <= 15 for n in (b[2] - b[0], b[3] - b[1])):
            wrong.append(f"the {name} button doesn't have macOS's size")
        if y > 22:
            wrong.append(f"the {name} button is {y:.1f} points below the top")
    for a, b in zip(at, at[1:]):
        if not 19 <= b[0] - a[0] <= 24:
            wrong.append(f"the buttons are {b[0] - a[0]:.1f} points apart")
    for name, b in (("sidebar button", side), ("Run all", run)):
        x, y = middle(b)
        print(f"{name}: middle {x:.1f}, {y:.1f}, size {b[2] - b[0]:.1f} x {b[3] - b[1]:.1f}")
        if abs(y - level) > OFF:
            wrong.append(f"{name} is {y - level:+.1f} points off the middle of the title bar")
    if wrong:
        sys.exit("\n".join(wrong))


main()
