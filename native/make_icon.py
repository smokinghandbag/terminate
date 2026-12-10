#!/usr/bin/env python3
"""Draws Terminate's icon from the grid below: a small robot of our own with a prompt for a face.
Writes web/icon.svg (the browser's tab icon) and web/icon.png (the desktop app's). Run it after
changing the grid; a test checks that the two files still match it."""
import os
import struct
import zlib

GRID = """
................
.......rr.......
.......SS.......
...kkkkkkkkkk...
..kHHLLLLLLLSk..
..kHLLLLLLLLSk..
kkkLkkkkkkkkSkkk
kSkLkrkkkkkkSkSk
kSkLkkrkkkkkSkSk
kSkLkrkkrrrkSkSk
kkkLkkkkkkkkSkkk
..kLLLLLLLLLSk..
..kLLLkkkkLLSk..
..kSSSSSSSSSSk..
...kkkkkkkkkk...
................
""".split()
COLOURS = {'k': '#121216', 'L': '#d7d7de', 'H': '#ffffff', 'S': '#8b8b96', 'r': '#f7768e'}
SCALE = 16  # each square of the grid in the PNG, which is then 256 pixels across
WEB = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'web')


def svg():
    """One rectangle per run of a colour, so it stays sharp at any size."""
    rects = []
    for y, row in enumerate(GRID):
        x = 0
        while x < len(row):
            end = x
            while end < len(row) and row[end] == row[x]:
                end += 1
            if row[x] != '.':
                rects.append(f'<rect x="{x}" y="{y}" width="{end - x}" height="1" fill="{COLOURS[row[x]]}"/>')
            x = end
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" shape-rendering="crispEdges">'
            + ''.join(rects) + '</svg>\n')


def png():
    size = len(GRID) * SCALE
    pixel = {c: bytes.fromhex(colour[1:]) + b'\xff' for c, colour in COLOURS.items()} | {'.': bytes(4)}
    lines = b''.join((b'\0' + b''.join(pixel[c] * SCALE for c in row)) * SCALE for row in GRID)

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))

    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(lines, 9)) + chunk(b'IEND', b''))


if __name__ == '__main__':
    with open(os.path.join(WEB, 'icon.svg'), 'w') as f:
        f.write(svg())
    with open(os.path.join(WEB, 'icon.png'), 'wb') as f:
        f.write(png())
