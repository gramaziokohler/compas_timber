"""What the planner draws, as items of the overlay (overlay.py): the beam, toolpaths, their planes, the tool, the material
left, what is picked. Colours and shading are the joint designer's (look.py)."""

import numpy as np
from look import designer as look
from overlay import Item

PICKED = look.TEAL
UNDER_MOUSE = look.TEAL_PALE
LEFT_ON = np.array([0.96, 0.66, 0.16])  # material left on the finished beam
TOO_DEEP = np.array([0.90, 0.20, 0.16])
WOOD = np.array([0.97, 0.93, 0.86])
AIR = np.array(look.GREY.rgb)
LEAD = np.array(look.INK.rgb)
Z_AXIS = np.array([0.13, 0.35, 0.86])  # blue, as in Rhino; x and y in the machine's colours


def tool_color(number, numbers):
    """The colour of a tool among those of a plan."""
    return np.array(look.PROCESSING_COLORS[sorted(set(numbers)).index(number) % len(look.PROCESSING_COLORS)].rgb)


def paler(color, share):
    return np.asarray(color) + (1.0 - np.asarray(color)) * share


def pairs(points):
    """The segments of a line, for an `Item` of lines."""
    points = np.asarray(points, dtype=float)
    return np.stack([points[:-1], points[1:]], axis=1).reshape(-1, 3)


def shaded(points, normals, tint):
    """Colours of a surface's points, lit as the joint designer's solids; `tint`: one colour, or one for each point."""
    white = look.clay_colors(points, normals, look.BEAM_TINTS[0])
    return np.column_stack([white[:, :3] * np.asarray(tint, dtype=float)[..., :3], np.ones(len(points))])


def solid(points, normals, triangles, tint, **kwargs):
    return Item(points, shaded(points, normals, tint), triangles, **kwargs)


def lines(points, color, **kwargs):
    return Item(points, np.asarray(color, dtype=float), **kwargs)


def dashed(segments, color, **kwargs):
    positions, colors, _ = look.strokes(segments, look.Color(*color), look.DASHED)
    return Item(positions, colors, **kwargs)


def box(low, high):
    """The faces of a box: (points, normals, triangles)."""
    points, normals, triangles = [], [], []
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        for side, way in ((low, -1.0), (high, 1.0)):
            corners = np.empty((4, 3))
            corners[:, axis] = side[axis]
            corners[:, u] = [low[u], high[u], high[u], low[u]]
            corners[:, v] = [low[v], low[v], high[v], high[v]]
            normal = np.zeros(3)
            normal[axis] = way
            start = 4 * len(points)
            points.append(corners)
            normals.append(np.repeat([normal], 4, axis=0))
            triangles.append(np.array([[0, 1, 2], [0, 2, 3]]) + start)
    return np.concatenate(points), np.concatenate(normals), np.concatenate(triangles)


def faces(chosen):
    """Several faces of a beam as one mesh: (points, normals, triangles)."""
    found, count = [[], [], []], 0
    for face in chosen:
        points, normals, triangles = face.mesh
        for values, more in zip(found, (points, normals, triangles + count)):
            values.append(more)
        count += len(points)
    return [np.concatenate(values) for values in found] if chosen else (np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), dtype=int))


# ----------------------------------------------------------------------------------------------------------------------
# toolpaths
# ----------------------------------------------------------------------------------------------------------------------


def toolpath(path, color, chosen):
    """A toolpath: milling in its tool's colour, leading in and out dark, through the air grey and dashed. The one chosen is
    thick and shines through the beam."""
    mill, lead, air = [], [], []
    for run in path.passes:
        moves = run.moves
        segments = np.stack([run.points[:-1], run.points[1:]], axis=1)
        mill.append(segments[moves == 0])
        lead.append(segments[moves == 1])
        air.append(segments[moves == 2])
    mill, lead, air = [np.concatenate(parts) for parts in (mill, lead, air)]
    if not chosen:
        return [lines(mill.reshape(-1, 3), paler(color, 0.45), width=1.5, hidden=0.12)]
    found = [lines(mill.reshape(-1, 3), color, width=3.2, hidden=0.35, lift=4.0)]
    if len(lead):
        found.append(lines(lead.reshape(-1, 3), LEAD, width=2.6, hidden=0.35, lift=4.0))
    found.append(dashed(air, AIR, width=1.5, hidden=0.3))
    return found


def planes(path, every, size=7.0):
    """The planes of a toolpath, as they go to the machine: every so many points, a small square at the tip with x along the
    way, y across it, and z, longer and with an arrow, up the tool."""
    points, ways, axes = [], [], []
    for run in path.passes:
        tips, up = run.points[1:-1], run.axes[1:-1]
        step = np.gradient(tips, axis=0) if len(tips) > 1 else np.repeat([[1.0, 0.0, 0.0]], len(tips), axis=0)
        first, last = run.lead[0], len(tips) - 1 - run.lead[1]  # of the ways in and out, their ends only
        chosen = np.unique(np.concatenate([[0], np.arange(first, last, max(1, every)), [last, len(tips) - 1]]))
        points.append(tips[chosen])
        ways.append(step[chosen])
        axes.append(up[chosen])
    points, x, z = [np.concatenate(parts) for parts in (points, ways, axes)]
    x = x - z * np.einsum("ij,ij->i", x, z)[:, None]
    short = np.linalg.norm(x, axis=1) < 1e-6
    x[short] = np.cross(z[short], [0.0, 1.0, 0.0]) + 1e-9
    x /= np.linalg.norm(x, axis=1)[:, None]
    y = np.cross(z, x)
    half = 0.5 * size
    square = [points + x * a * half + y * b * half for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))]
    outline = np.stack([end for pair in zip(square[:-1], square[1:]) for end in pair], axis=1).reshape(-1, 3)
    tip = points + z * 2.6 * size
    arrow = [points, tip] + [end for way in (x, -x, y, -y) for end in (tip, tip - z * 0.5 * size + way * 0.2 * size)]
    return [
        lines(outline, paler(LEAD, 0.45), width=1.0, lift=5.0),
        lines(np.stack([points, points + x * size], axis=1).reshape(-1, 3), look.MAGENTA.rgb, width=2.0, lift=6.0),
        lines(np.stack([points, points + y * size], axis=1).reshape(-1, 3), look.TEAL.rgb, width=2.0, lift=6.0),
        lines(np.stack(arrow, axis=1).reshape(-1, 3), Z_AXIS, width=2.0, hidden=0.25, lift=6.0),
    ]


# ----------------------------------------------------------------------------------------------------------------------
# the tool
# ----------------------------------------------------------------------------------------------------------------------


def tool(cutter, color):
    """A tool, its tip at the origin and z up to the holder: what cuts in its colour, the shank and the holder grey."""
    outline = []
    for height, radius in cutter.profile:
        outline.append((radius, height))
    if cutter.ball:
        turns = np.radians(np.linspace(0.0, 90.0, 9))
        outline = [(cutter.radius * np.sin(turn), cutter.radius * (1.0 - np.cos(turn))) for turn in turns] + outline[1:]
    else:
        outline = [(0.0, 0.0)] + outline
    top = outline[-1][1]
    shank = min(outline[-1][0], 12.5)
    # the .too gives the length from the tip to the holder, but nothing of the holder's shape
    far = max(cutter.length, top + 5.0)
    parts = [
        (outline, color),
        ([(outline[-1][0], top), (shank, top), (shank, far)], paler(AIR, 0.35)),
        ([(shank, far), (31.5, far), (31.5, far + 40.0), (0.0, far + 40.0)], paler(AIR, 0.1)),
    ]
    points, normals, colors, triangles, count = [], [], [], [], 0
    turns = np.linspace(0.0, 2.0 * np.pi, 49)
    for line, tint in parts:
        for (r0, z0), (r1, z1) in zip(line[:-1], line[1:]):
            size = np.hypot(r1 - r0, z1 - z0)
            if size < 1e-9:
                continue
            out = np.array([z1 - z0, -(r1 - r0)]) / size
            around = np.column_stack([np.cos(turns), np.sin(turns)])
            rings = [np.column_stack([around * r, np.full(len(turns), z)]) for r, z in ((r0, z0), (r1, z1))]
            normal = np.column_stack([around * out[0], np.full(len(turns), out[1])])
            n = len(turns)
            a = np.arange(n - 1)
            triangles += [np.column_stack([a, a + 1, a + 1 + n]) + count, np.column_stack([a, a + 1 + n, a + n]) + count]
            points += rings
            normals += [normal, normal]
            light = 0.80 + 0.20 * np.clip(normal.dot([0.5, -0.6, 0.62]), -1.0, 1.0)
            colors += [np.clip(light[:, None] * np.asarray(tint), 0.0, 1.0)] * 2
            count += 2 * n
    return Item(np.concatenate(points), np.concatenate(colors), np.concatenate(triangles), opacity=0.55)


def tool_place(tip, axis):
    """The matrix that puts a tool at a tip, along a direction."""
    x = np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0])
    x /= np.linalg.norm(x)
    matrix = np.eye(4)
    matrix[:3, 0], matrix[:3, 1], matrix[:3, 2], matrix[:3, 3] = x, np.cross(axis, x), axis, tip
    return matrix


# ----------------------------------------------------------------------------------------------------------------------
# the material left
# ----------------------------------------------------------------------------------------------------------------------


def left(found, least_left, least_deep):
    """The material left (simulation.Left): wood where it is as designed, amber where more is left, the more the stronger,
    red where it is cut too deep; and the blank where nothing is milled."""
    off = found.off
    tint = np.repeat([WOOD], len(off), axis=0)
    more = np.clip((off - least_left) / 8.0, 0.0, 1.0)[:, None]
    over = off > least_left
    tint[over] = (paler(LEFT_ON, 0.45) * (1.0 - more) + LEFT_ON * more)[over]
    deep = off < -least_deep
    share = np.clip((-off - least_deep) / 1.5, 0.0, 1.0)[:, None]
    tint[deep] = (paler(TOO_DEEP, 0.4) * (1.0 - share) + TOO_DEEP * share)[deep]
    items = {"left": Item(found.points, shaded(found.points, found.normals, tint), found.triangles)}
    marks = [0.0] + [value for stretch in found.stretches for value in stretch] + [found.blank[0]]
    boxes = [box((a, 0.0, 0.0), (b, found.blank[1], found.blank[2])) for a, b in zip(marks[::2], marks[1::2]) if b - a > 0.5]
    for number, (points, normals, triangles) in enumerate(boxes):
        items["left beside {}".format(number)] = Item(points, shaded(points, normals, WOOD), triangles)
    return items
