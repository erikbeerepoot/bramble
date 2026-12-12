#!/usr/bin/env python3
"""Post-route cleanup for bramble_duck_door.kicad_pcb (run with KiCad's Python).

- GND pours: solid connection to SMD pads, thermal reliefs only on THT pads;
  U1's exposed pad and thermal vias always solid.
- A fanout via next to every SMD GND pad (ties pads stranded on top-pour
  islands to the bottom pour).
- A grid of GND stitching vias wherever there is free space.
- Zone fill, then save.
"""
import math
import os

import pcbnew  # must be imported before wx
import wx

import netclasses

APP = wx.App(redirect=False)  # ZONE_FILLER needs a wx app

BOARD_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bramble_duck_door.kicad_pcb')
VIA_DIAMETER = 0.6
VIA_DRILL = 0.3
CLEARANCE = 0.3
EDGE_MARGIN = 1.0
STITCH_PITCH = 4.5
FANOUT_TRACK_WIDTH = 0.4


def to_mm(value):
    return pcbnew.ToMM(value)


def from_mm(value):
    return pcbnew.FromMM(value)


def point_segment_distance(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    length_squared = dx * dx + dy * dy
    t = 0.0 if length_squared == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_squared))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def point_rect_distance(px, py, rect):
    left, top, right, bottom = rect
    dx = max(left - px, 0.0, px - right)
    dy = max(top - py, 0.0, py - bottom)
    return math.hypot(dx, dy)


class Obstacles:
    def __init__(self, board, ground_code):
        self.segments = []   # (ax, ay, bx, by, half_width, is_ground)
        self.rects = []      # (left, top, right, bottom, is_ground, pad_id)
        self.vias = []       # (x, y, radius)
        for track in board.GetTracks():
            is_ground = track.GetNetCode() == ground_code
            if track.GetClass() == 'PCB_VIA':
                position = track.GetPosition()
                self.vias.append((to_mm(position.x), to_mm(position.y), to_mm(track.GetWidth(pcbnew.F_Cu)) / 2))
            else:
                start, end = track.GetStart(), track.GetEnd()
                self.segments.append((to_mm(start.x), to_mm(start.y), to_mm(end.x), to_mm(end.y),
                                      to_mm(track.GetWidth()) / 2, is_ground))
        for footprint in board.GetFootprints():
            for pad in footprint.Pads():
                box = pad.GetBoundingBox()
                self.rects.append((to_mm(box.GetLeft()), to_mm(box.GetTop()), to_mm(box.GetRight()),
                                   to_mm(box.GetBottom()), pad.GetNetCode() == ground_code, id(pad)))
        edges = board.GetBoardEdgesBoundingBox()
        self.board = (to_mm(edges.GetLeft()), to_mm(edges.GetTop()), to_mm(edges.GetRight()), to_mm(edges.GetBottom()))

    def via_is_clear(self, x, y):
        radius = VIA_DIAMETER / 2
        left, top, right, bottom = self.board
        if not (left + EDGE_MARGIN <= x <= right - EDGE_MARGIN and top + EDGE_MARGIN <= y <= bottom - EDGE_MARGIN):
            return False
        for ax, ay, bx, by, half_width, _ in self.segments:
            if point_segment_distance(x, y, ax, ay, bx, by) < radius + half_width + CLEARANCE:
                return False
        for rect in self.rects:
            if point_rect_distance(x, y, rect[:4]) < radius + CLEARANCE:
                return False
        for vx, vy, via_radius in self.vias:
            if math.hypot(x - vx, y - vy) < radius + via_radius + CLEARANCE:
                return False
        return True

    def track_is_clear(self, ax, ay, bx, by, own_pad):
        half = FANOUT_TRACK_WIDTH / 2
        steps = max(2, int(math.hypot(bx - ax, by - ay) / 0.05))
        for i in range(steps + 1):
            x = ax + (bx - ax) * i / steps
            y = ay + (by - ay) * i / steps
            for sax, say, sbx, sby, half_width, is_ground in self.segments:
                if not is_ground and point_segment_distance(x, y, sax, say, sbx, sby) < half + half_width + CLEARANCE:
                    return False
            for left, top, right, bottom, is_ground, pad_id in self.rects:
                if pad_id != own_pad and not is_ground and \
                        point_rect_distance(x, y, (left, top, right, bottom)) < half + CLEARANCE:
                    return False
        return True

    def add_via(self, x, y):
        self.vias.append((x, y, VIA_DIAMETER / 2))


def add_via(board, net, x, y):
    via = pcbnew.PCB_VIA(board)
    via.SetPosition(pcbnew.VECTOR2I(from_mm(x), from_mm(y)))
    via.SetWidth(from_mm(VIA_DIAMETER))
    via.SetDrill(from_mm(VIA_DRILL))
    via.SetNet(net)
    board.Add(via)


def add_track(board, net, ax, ay, bx, by):
    track = pcbnew.PCB_TRACK(board)
    track.SetStart(pcbnew.VECTOR2I(from_mm(ax), from_mm(ay)))
    track.SetEnd(pcbnew.VECTOR2I(from_mm(bx), from_mm(by)))
    track.SetWidth(from_mm(FANOUT_TRACK_WIDTH))
    track.SetLayer(pcbnew.F_Cu)
    track.SetNet(net)
    board.Add(track)


def main():
    board = pcbnew.LoadBoard(BOARD_PATH)
    ground = board.FindNet('GND')
    ground_code = ground.GetNetCode()

    for zone in board.Zones():
        zone.SetPadConnection(pcbnew.ZONE_CONNECTION_THT_THERMAL)
    driver = board.FindFootprintByReference('U1')
    for pad in driver.Pads():
        if pad.GetNumber() == '9':
            pad.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
    # Ribbon GND pin is boxed in by signal traces; give it a solid connection.
    board.FindFootprintByReference('J1').FindPadByNumber('12').SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)

    obstacles = Obstacles(board, ground_code)

    # Fanout via beside each SMD GND pad.
    fanouts = 0
    for footprint in board.GetFootprints():
        for pad in footprint.Pads():
            if pad.GetNetCode() != ground_code or pad.GetAttribute() != pcbnew.PAD_ATTRIB_SMD:
                continue
            if footprint.GetReference() == 'U1':
                continue  # exposed pad already has thermal vias
            center = pad.GetPosition()
            cx, cy = to_mm(center.x), to_mm(center.y)
            placed = False
            for distance in (1.0, 1.3, 1.6, 2.0):
                for angle in range(0, 360, 30):
                    x = cx + distance * math.cos(math.radians(angle))
                    y = cy + distance * math.sin(math.radians(angle))
                    if obstacles.via_is_clear(x, y) and obstacles.track_is_clear(cx, cy, x, y, id(pad)):
                        add_via(board, ground, x, y)
                        add_track(board, ground, cx, cy, x, y)
                        obstacles.add_via(x, y)
                        obstacles.segments.append((cx, cy, x, y, FANOUT_TRACK_WIDTH / 2, True))
                        placed = True
                        fanouts += 1
                        break
                if placed:
                    break
            if not placed:
                print('no fanout via for %s pad %s' % (footprint.GetReference(), pad.GetNumber()))

    # Stitching grid.
    stitches = 0
    left, top, right, bottom = obstacles.board
    y = top + EDGE_MARGIN + STITCH_PITCH / 2
    while y < bottom - EDGE_MARGIN:
        x = left + EDGE_MARGIN + STITCH_PITCH / 2
        while x < right - EDGE_MARGIN:
            if obstacles.via_is_clear(x, y):
                add_via(board, ground, x, y)
                obstacles.add_via(x, y)
                stitches += 1
            x += STITCH_PITCH
        y += STITCH_PITCH

    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    board.Save(BOARD_PATH)
    netclasses.apply()  # a standalone pcbnew save resets the project's net classes
    print('fanout vias %d, stitching vias %d, zones filled' % (fanouts, stitches))


if __name__ == '__main__':
    main()
