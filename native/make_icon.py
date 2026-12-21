#!/usr/bin/env python3
"""Draws Terminate's icon from the grid below: a small robot of our own with a prompt for a face.
Writes web/icon.svg (the browser's tab icon), web/icon-alert.svg (the same with an amber dot, for
when a session waits for you) and web/icon.png (the desktop app's). Run it after changing a grid;
a test checks that the files still match."""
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
# Laid over the corner of the grid: the dot that says a session waits for you.
BADGE = """
...........kyyyk
..........kyyyyy
..........kyyyyy
..........kyyyyy
...........kyyyk
............kkk.
""".split()
COLOURS = {'k': '#121216', 'L': '#d7d7de', 'H': '#ffffff', 'S': '#8b8b96', 'r': '#f7768e', 'y': '#e0af68'}
SCALE = 16  # each square of the grid in the PNG, which is then 256 pixels across
WEB = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'web')


def svg(alert=False):
    """One rectangle per run of a colour, so it stays sharp at any size."""
    rows = [''.join(over if over != '.' else under for under, over in zip(row, badge))
            for row, badge in zip(GRID, BADGE + ['.' * 16] * 16)] if alert else GRID
    rects = []
    for y, row in enumerate(rows):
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
    with open(os.path.join(WEB, 'icon-alert.svg'), 'w') as f:
        f.write(svg(alert=True))
    with open(os.path.join(WEB, 'icon.png'), 'wb') as f:
        f.write(png())
