"""The toolpath strategies (Spiral, Parallel X, Parallel Y, Contour, Tween Contour) and finishing steps: the correction for
ball-nose tools, spiral entries, the order of the passes.

What is milled is seen from the side it is reached from (`View`): x and y in the plane, z towards the tool's holder. That
turns the strategies into work on outlines in the plane (`Mill`), lifted back onto the faces. Everything between `View.local`
and `View.world` is in the view's coordinates.

"""

import math

import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.geometry import MultiPolygon
from shapely.geometry import Point
from shapely.geometry import Polygon
from shapely.ops import substring
from shapely.ops import unary_union

TOL = 0.001
WALL = 20.0  # wood found this near beyond an edge is a wall; further away it may be the other side of a slot [mm]
CORNER = math.radians(10.0)  # an outline turning by more than this has a corner there
SPIRAL, PARALLEL_X, PARALLEL_Y, CONTOUR, TWEEN = STRATEGIES = ("Spiral", "Parallel X", "Parallel Y", "Contour", "Tween Contour")
WAYS = {  # x and y of each side a cut can be reached from
    "top": ((1, 0, 0), (0, 1, 0)),
    "front": ((1, 0, 0), (0, 0, 1)),
    "back": ((-1, 0, 0), (0, 0, 1)),
    "start": ((0, -1, 0), (0, 0, 1)),
    "end": ((0, 1, 0), (0, 0, 1)),
}


class MillingError(ValueError):
    """What is asked for cannot be milled this way; says why."""


class View(object):
    """A side of the lying beam a cut is reached from. `top` is how high the beam's blank reaches along z."""

    def __init__(self, name, blank):
        self.name = name
        x, y = [np.array(way, dtype=float) for way in WAYS[name]]
        self.axes = np.array([x, y, np.cross(x, y)])
        self.z = self.axes[2]
        self.top = max(self.local(np.array([[a, b, c] for a in (0, blank[0]) for b in (0, blank[1]) for c in (0, blank[2])], dtype=float))[:, 2])

    def local(self, points):
        return np.asarray(points, dtype=float).dot(self.axes.T)

    def world(self, points):
        return np.asarray(points, dtype=float).dot(self.axes)


# ----------------------------------------------------------------------------------------------------------------------
# polylines
# ----------------------------------------------------------------------------------------------------------------------


def _unit(vector):
    size = np.linalg.norm(vector)
    return vector / size if size > 1e-12 else vector


def _cross(a, b):
    """How far b lies to the left of a, times their lengths, in the plane."""
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _lengths(points):
    return np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))])


def _clean(points):
    """Without doubled points, and without those on a straight line between their neighbours."""
    points = points[np.concatenate([[True], np.linalg.norm(np.diff(points, axis=0), axis=1) > 1e-6])]
    if len(points) < 3:
        return points
    before, after = np.diff(points[:-1], axis=0), np.diff(points[1:], axis=0)
    bend = np.arccos(np.clip(np.einsum("ij,ij->i", before, after) / np.linalg.norm(before, axis=1) / np.linalg.norm(after, axis=1), -1, 1))
    return points[np.concatenate([[True], bend > 1e-5, [True]])]


def _corners(points):
    """The places where a polyline has a corner, its ends included."""
    ways = np.diff(points, axis=0)
    ways = ways / np.maximum(np.linalg.norm(ways, axis=1), 1e-12)[:, None]
    turns = np.arccos(np.clip(np.einsum("ij,ij->i", ways[:-1], ways[1:]), -1, 1))
    return [0] + [index + 1 for index in np.nonzero(turns > CORNER)[0]] + [len(points) - 1]


def _from_a_corner(points):
    """A closed outline that starts somewhere along a wall, started at its first corner instead, so that the wall is one."""
    if len(points) < 4 or np.linalg.norm(points[0] - points[-1]) > 1e-6:
        return points
    if len(_corners(np.concatenate([points[-2:-1], points[:2]]))) > 2:  # it starts at a corner
        return points
    marks = _corners(points)[1:-1]
    return np.concatenate([points[marks[0] : -1], points[: marks[0] + 1]]) if marks else points


def _straight(points):
    return np.linalg.norm(points[-1] - points[0]) >= 0.999 * _lengths(points)[-1]


def resample(points, step):
    """Points about `step` apart along a polyline, its corners and ends kept."""
    found = [points[:1]]
    for a, b in zip(*(lambda marks: (marks[:-1], marks[1:]))(_corners(points))):
        piece = points[a : b + 1]
        along = _lengths(piece)
        count = max(1, int(round(along[-1] / step)))
        places = along[-1] * np.arange(1, count + 1) / count
        found.append(np.stack([np.interp(places, along, piece[:, axis]) for axis in range(piece.shape[1])], axis=1))
    return np.concatenate(found)


def end_way(points):
    """The direction a polyline leaves its last point in, as the curve it stands for does."""
    last = points[-1] - points[-2]
    way = _unit(last)
    if len(points) > 2:
        before = points[-2] - points[-3]
        if np.dot(way, _unit(before)) > math.cos(CORNER):
            a, b = np.linalg.norm(last), np.linalg.norm(before)
            way = _unit(way + (way - _unit(before)) * a / (a + b))
    return way


def extend(points, start, end):
    """A polyline made longer at its ends, straight on."""
    found = [points]
    if start > 0.0:
        found.insert(0, [points[0] + end_way(points[::-1]) * start])
    if end > 0.0:
        found.append([points[-1] + end_way(points) * end])
    return _clean(np.concatenate(found))


def _lines(geometry):
    """The lines of a shapely result, as arrays."""
    if geometry.is_empty:
        return []
    return [np.array(part.coords) for part in getattr(geometry, "geoms", [geometry]) if part.geom_type == "LineString" and part.length > 0]


# ----------------------------------------------------------------------------------------------------------------------
# what is milled
# ----------------------------------------------------------------------------------------------------------------------


class Segment(object):
    """A piece of an outline between two corners. `open`: the tool may leave over it; else there is a wall."""

    def __init__(self, points, is_open):
        self.points, self.open = _clean(points), is_open
        self.flat = _clean(self.points[:, :2])

    @property
    def length(self):
        return _lengths(self.flat)[-1]


class Mill(object):
    """The floor of a cut, seen from the side it is reached from: outlines (the outer one first, all with the floor on
    their left) and the height above each point (`lift`)."""

    def __init__(self, rings, plane=None, mesh=None):
        self.rings, self.plane, self._mesh = rings, plane, mesh
        self.region = Polygon(*(lambda loops: (loops[0], loops[1:]))([np.concatenate([segment.points[:-1, :2] for segment in ring]) for ring in rings]))
        if not self.region.is_valid:
            self.region = max(getattr(self.region.buffer(0), "geoms", [self.region.buffer(0)]), key=lambda part: part.area)
        self._tree = None

    # -- made from

    @classmethod
    def from_loops(cls, loops, is_open, plane=None, mesh=None):
        """From outlines given as lists of curves (n x 3) end to end; `is_open(ring's points, middle, tangent)` tells
        the open pieces."""
        rings = []
        for number, loop in enumerate(loops):
            points = np.concatenate([curve[:-1] for curve in loop] + [loop[-1][-1:]])
            area = 0.5 * np.sum(points[:-1, 0] * points[1:, 1] - points[1:, 0] * points[:-1, 1])
            if (area > 0) != (number == 0):
                loop = [curve[::-1] for curve in loop[::-1]]
            if abs(area) > 0.05 and len(points) > 3:  # a sliver is a gap between faces, not a hole
                rings.append((abs(area), loop))
        if not rings or rings[0][0] < 1.0:
            raise MillingError("what is to be milled cannot be seen from this side")
        first = max(range(len(rings)), key=lambda index: rings[index][0])
        if first:  # the outer outline is the largest one seen, not the longest
            loops = [loop for _, loop in rings]
            return cls.from_loops([loops[first]] + loops[:first] + loops[first + 1 :], is_open, plane, mesh)
        mill = cls([[Segment(curve, True) for curve in loop] for _, loop in rings], plane, mesh)
        mill.rings = [mill._cut(loop, is_open) for _, loop in rings]
        return mill

    def _cut(self, loop, is_open):
        """The segments of an outline: cut at its corners, straight ones that go on joined."""
        pieces = []
        for curve in loop:
            curve = _from_a_corner(_clean(curve))
            marks = _corners(curve)
            pieces += [curve[a : b + 1] for a, b in zip(marks[:-1], marks[1:])]
        joined = []
        for piece in pieces:
            if joined and self._goes_on(joined[-1], piece):
                joined[-1] = np.concatenate([joined[-1], piece[1:]])
            else:
                joined.append(piece)
        if len(joined) > 2 and self._goes_on(joined[-1], joined[0]):
            joined[0] = np.concatenate([joined.pop(), joined[0][1:]])
        return [Segment(piece, is_open(self, piece)) for piece in joined]

    @staticmethod
    def _goes_on(a, b):
        return _straight(a) and _straight(b) and np.dot(_unit(a[-1] - a[0]), _unit(b[-1] - b[0])) > math.cos(math.radians(0.5))

    # -- heights

    def lift(self, flat):
        """The points above these places of the view. Beside a curved floor, those of its rim."""
        flat = np.atleast_2d(np.asarray(flat, dtype=float))[:, :2]
        if self.plane is not None:
            a, b, c = self.plane
            return np.column_stack([flat, flat.dot([a, b]) + c])
        return np.column_stack([flat, self._over(flat, self._mesh[0][:, 2:])[:, 0]])

    def normals(self, flat):
        """The normals of the floor above these places, towards the tool."""
        flat = np.atleast_2d(np.asarray(flat, dtype=float))[:, :2]
        if self.plane is not None:
            return np.repeat([_unit(np.array([-self.plane[0], -self.plane[1], 1.0]))], len(flat), axis=0)
        found = self._over(flat, self._mesh[1])
        return found / np.linalg.norm(found, axis=1)[:, None]

    def _over(self, flat, values):
        """Values given at the mesh's points, at these places."""
        points, _, triangles = self._mesh
        if self._tree is None:
            corners = points[triangles][:, :, :2]
            seen = np.abs(_cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])) > 1e-9
            self._seen, self._flat = triangles[seen], corners[seen]
            self._tree = shapely.STRtree(shapely.polygons(self._flat))
            self._middle = points[self._seen][:, :, 2].mean(axis=1)
        places = shapely.points(flat)
        at, over = self._tree.query(places, predicate="intersects")
        chosen = np.full(len(flat), -1)
        for index in np.argsort(self._middle[over]):  # the one nearest to the tool last, so that it stays
            chosen[at[index]] = over[index]
        missing = np.nonzero(chosen < 0)[0]
        if len(missing):
            chosen[missing] = self._tree.nearest(places[missing])
        a, b, c = [self._flat[chosen][:, corner] for corner in range(3)]
        total = _cross(b - a, c - a)
        v, w = _cross(flat - a, c - a) / total, _cross(b - a, flat - a) / total
        weights = np.clip(np.stack([1.0 - v - w, v, w], axis=1), 0.0, None)
        weights /= weights.sum(axis=1)[:, None]
        return np.einsum("ij,ijk->ik", weights, values[self._seen[chosen]])

    @property
    def low(self):
        """The lowest height of the floor."""
        return min(segment.points[:, 2].min() for ring in self.rings for segment in ring) if self._mesh is None else self._mesh[0][:, 2].min()

    def inward(self, segment):
        """(a point in the middle of a segment, the direction on the floor from there inwards)."""
        along = _lengths(segment.flat)
        middle = np.array([np.interp(along[-1] / 2.0, along, segment.flat[:, axis]) for axis in (0, 1)])
        way = _unit(np.array(LineString(segment.flat).interpolate(along[-1] / 2.0 + 0.01).coords[0]) - middle)
        step = middle + 0.1 * np.array([-way[1], way[0]])
        here, there = self.lift([middle, step])
        return here, _unit(there - here)


def _far(lines, zones):
    """The parts of lines outside the zones around walls."""
    for zone in zones:
        lines = [part for line in lines for part in _lines(LineString(line).difference(zone))]
    return lines


# ----------------------------------------------------------------------------------------------------------------------
# the outline the tool's middle may run on
# ----------------------------------------------------------------------------------------------------------------------


def _beside(segment, distance):
    """A wall moved inwards by a distance; None where nothing is left of it."""
    if segment.length < 10 * TOL:
        return None
    if abs(distance) < TOL:
        return segment.flat
    moved = _lines(LineString(segment.flat).offset_curve(distance, quad_segs=90, join_style="mitre", mitre_limit=10.0))
    if not moved:
        return None
    line = max(moved, key=lambda part: _lengths(part)[-1])
    if np.dot(line[-1] - line[0], segment.flat[-1] - segment.flat[0]) < 0:
        line = line[::-1]
    return _clean(line)


def _meeting(a, b, near):
    """Where two lines meet, as lengths along them: of several places, the one nearest to a point."""
    a, b = LineString(a), LineString(b)
    crossing = a.intersection(b)
    if crossing.is_empty:
        return None
    places = []
    for part in getattr(crossing, "geoms", [crossing]):
        places += [Point(part.coords[0]), Point(part.coords[-1])]
    place = min(places, key=lambda spot: spot.distance(Point(near)))
    return a.project(place), b.project(place)


def boundary(ring, distance, reach):
    """The outline the tool's middle may run on: the walls moved inwards, the open pieces as they are, each trimmed where
    it meets its neighbours. Gives (piece, open) in order; a piece squeezed out by its neighbours is left out."""
    if len(ring) == 1:
        line = ring[0].flat if ring[0].open else _beside(ring[0], distance)
        return [(line, ring[0].open)] if line is not None else []
    lines = []
    for segment in ring:
        line = segment.flat if segment.open else _beside(segment, distance)
        lines.append(extend(line, reach, reach) if line is not None and len(line) > 1 else None)
    active = [index for index, line in enumerate(lines) if line is not None]
    while len(active) >= 2:
        joints = []
        for place, i in enumerate(active):
            j = active[(place + 1) % len(active)]
            near = ring[i].flat[-1] if j == (i + 1) % len(ring) else (ring[i].flat[-1] + ring[j].flat[0]) / 2.0
            meeting = _meeting(lines[i], lines[j], near)
            if meeting is None:  # they never meet: joined by a straight line
                spot = Point(near)
                ends = LineString(lines[i]).project(spot), LineString(lines[j]).project(spot)
                joints.append((ends[0], ends[1], True))
            else:
                joints.append((meeting[0], meeting[1], False))
        left = [joints[place][0] - joints[place - 1][1] for place in range(len(active))]
        squeezed = left.index(min(left))  # the one squeezed most first, so that it does not matter where the outline starts
        if left[squeezed] >= 2 * TOL:
            pieces = []
            for place, i in enumerate(active):
                start, end = joints[place - 1][1], joints[place][0]
                line = np.array(substring(LineString(lines[i]), start, end).coords)
                if joints[place][2]:
                    j = active[(place + 1) % len(active)]
                    line = np.concatenate([line, [np.array(LineString(lines[j]).interpolate(joints[place][1]).coords[0])]])
                pieces.append((_clean(line), ring[i].open))
            return pieces
        del active[squeezed]
    return []


def _alongside(ring, distance):
    """Each run of walls between open edges, moved inwards on its own."""
    opens = [index for index, segment in enumerate(ring) if segment.open]
    if not opens:
        raise MillingError("the walls go all the way round: they cannot be followed one by one")
    runs, current = [], []
    for segment in ring[opens[0] :] + ring[: opens[0] + 1]:
        if not segment.open:
            current.append(segment)
        elif current:
            runs.append(current)
            current = []
    found = []
    for run in runs:
        lines = [line for line in (_beside(segment, distance) for segment in run) if line is not None]
        for index in range(len(lines) - 1):
            a, b = extend(lines[index], 0.0, 2.0 * distance), extend(lines[index + 1], 2.0 * distance, 0.0)
            meeting = _meeting(a, b, run[index].flat[-1])
            if meeting is not None:
                lines[index] = np.array(substring(LineString(a), 0.0, meeting[0]).coords)
                lines[index + 1] = np.array(substring(LineString(b), meeting[1], LineString(b).length).coords)
        if lines:
            found.append(_clean(np.concatenate(lines)))
    return found


def _runs(pieces, drop):
    """The runs of an outline's pieces left between those dropped, each joined into one line."""
    first = drop.index(True)
    runs, current = [], []
    for (line, _), dropped in zip(pieces[first:] + pieces[:first], drop[first:] + drop[:first]):
        if dropped:
            if current:
                runs.append(current)
            current = []
        else:
            current.append(line)
    if current:
        runs.append(current)
    return [_clean(np.concatenate([run[0]] + [line[1:] if np.linalg.norm(line[0] - last[-1]) < 0.01 else line for last, line in zip(run[:-1], run[1:])])) for run in runs]


# ----------------------------------------------------------------------------------------------------------------------
# the strategies: rows of points on the floor, in the order to be milled
# ----------------------------------------------------------------------------------------------------------------------


class Row(object):
    """A run of the tool over the floor, `closed` for a loop."""

    def __init__(self, points, closed=False):
        self.points, self.closed = points, closed


def _on_floor(mill, line, radius):
    """A line of the view laid onto the floor."""
    if mill.plane is None:
        line = resample(line, max(0.2, min(1.0, 0.05 * radius)))
    return _clean(mill.lift(line))


def _zigzag(rows, way, flip_order, flip_way):
    """Rows (each a list of pieces) run to and fro: along `way`, every second one back."""
    if flip_order:
        rows = rows[::-1]
    way = -way if flip_way else way
    found = []
    for number, pieces in enumerate(rows):
        ahead = way if number % 2 == 0 else -way
        pieces = [piece if np.dot((piece[-1] - piece[0])[:2], ahead) >= 0 else piece[::-1] for piece in pieces]
        found += sorted(pieces, key=lambda piece: np.dot(piece[0][:2], ahead))
    return [Row(piece) for piece in found]


def spiral(mill, radius, stepover, flip_order=False, flip_way=False):
    """Loops one inside the other, the first `radius` from the whole outline, the innermost milled first."""
    levels = _flat_loops(mill, radius, stepover) if mill.plane is not None else _curved_loops(mill, radius, stepover)
    if not levels:
        raise MillingError("no room for the tool inside the outline")
    rows = []
    for level in levels if flip_order else levels[::-1]:
        for loop in sorted(level, key=lambda points: (-round(points[:, 1].mean(), 3), round(points[:, 0].mean(), 3))):
            area = np.sum(loop[:-1, 0] * loop[1:, 1] - loop[1:, 0] * loop[:-1, 1])
            loop = loop[::-1] if (area < 0) != flip_way else loop
            if rows:  # starts where the one before ends
                near = np.linalg.norm(loop[:-1] - rows[-1].points[-1], axis=1).argmin()
                loop = np.concatenate([loop[near:-1], loop[: near + 1]])
            rows.append(Row(loop, True))
    return rows


def _flat_loops(mill, radius, stepover):
    """Offsets of a flat floor's outline, measured in its plane."""
    a, b, c = mill.plane
    normal = _unit(np.array([-a, -b, 1.0]))
    x = _unit(np.cross([0.0, 1.0, 0.0], normal))
    axes = np.array([x, np.cross(normal, x)])
    start = np.array([0.0, 0.0, c])
    outline = Polygon((mill.lift(np.array(mill.region.exterior.coords)) - start).dot(axes.T))
    levels, area = [], outline.buffer(-radius, quad_segs=90, join_style="mitre")
    while not area.is_empty:
        parts = [part for part in getattr(area, "geoms", [area]) if part.exterior.length > 0.5]
        if parts:
            levels.append([_clean(np.array(part.exterior.coords).dot(axes) + start) for part in parts])
        area = area.buffer(-stepover, quad_segs=90, join_style="mitre")
    return levels


def _curved_loops(mill, radius, stepover, step=0.5):
    """Lines on a curved floor at equal distances from its outline."""
    from scipy.spatial import cKDTree

    outline = resample(mill.lift(np.array(Polygon(mill.region.exterior).exterior.coords)), 0.1)
    tree = cKDTree(outline)
    left, low, right, high = mill.region.bounds
    us, vs = [np.linspace(a, b, max(3, int(math.ceil((b - a) / step)) + 1)) for a, b in ((left, right), (low, high))]
    grid = np.stack(np.meshgrid(us, vs, indexing="ij"), axis=-1)
    flat = grid.reshape(-1, 2)
    inside = shapely.contains_xy(mill.region, flat[:, 0], flat[:, 1])
    away = np.full(len(flat), -1.0)
    away[inside] = tree.query(mill.lift(flat[inside]))[0]
    away = away.reshape(grid.shape[:2])
    distance = lambda spots: tree.query(mill.lift(spots))[0]  # noqa: E731
    levels, at = [], radius
    while at < away.max():
        loops = _level(grid, away, at, distance)
        if loops:
            levels.append([_clean(mill.lift(loop)) for loop in loops])
        at += stepover
    return levels


def _level(grid, values, at, exact):
    """The closed lines on which a function given on a grid (and `exact` anywhere) has a value."""
    ends = {}
    for first, second in (((0, 0), (1, 0)), ((0, 0), (0, 1)), ((0, 0), (1, 1))):  # the sides of the triangles of the grid
        n, m = values.shape
        i, j = np.meshgrid(np.arange(n - second[0]), np.arange(m - second[1]), indexing="ij")
        a, b = values[i, j], values[i + second[0], j + second[1]]
        for p, q in zip(*np.nonzero((a >= at) != (b >= at))):
            ends[((p, q), (p + second[0], q + second[1]))] = None
    if not ends:
        return []
    keys = list(ends)
    low = np.array([grid[key[0]] for key in keys])
    high = np.array([grid[key[1]] for key in keys])
    up = np.array([values[key[1]] >= at for key in keys])
    low[~up], high[~up] = high[~up].copy(), low[~up].copy()  # from below the value to above it
    for _ in range(18):
        middle = (low + high) / 2.0
        above = exact(middle) >= at
        high[above], low[~above] = middle[above], middle[~above]
    spots = dict(zip(keys, (low + high) / 2.0))
    links = {}
    for key in keys:
        (p, q), (r, s) = key
        around = {
            (1, 0): [((p, q), (p + 1, q), (p + 1, q + 1)), ((p, q - 1), (p, q), (p + 1, q))],
            (0, 1): [((p, q), (p, q + 1), (p + 1, q + 1)), ((p - 1, q), (p, q), (p, q + 1))],
            (1, 1): [((p, q), (p + 1, q), (p + 1, q + 1)), ((p, q), (p, q + 1), (p + 1, q + 1))],
        }[(r - p, s - q)]
        for a, b, c in around:
            for other in ((a, b), (b, c), (a, c)):
                if other != key and other in spots:
                    links.setdefault(key, []).append(other)
    loops, left = [], set(keys)
    while left:
        start = last = left.pop()
        line = [start]
        while True:
            after = next((key for key in links.get(last, []) if key in left), None)
            if after is None:
                break
            left.discard(after)
            line.append(after)
            last = after
        if len(line) > 6 and start in links.get(last, []):
            points = np.array([spots[key] for key in line + [start]])
            loops.append(np.array(LineString(points).simplify(0.002).coords))
    return loops


def parallel(mill, along_x, radius, stepover, flip_order=False, flip_way=False):
    """Rows along x (or y), `stepover` apart, up to the open edges and `radius` from the walls: a wall across a row trims
    it, walls beside the rows set the first and the last one."""
    way = _row_way(mill, along_x)
    aside = np.array([-way[1], way[0]])
    if aside[1 if along_x else 0] < 0:
        aside = -aside
    walls = []
    for ring in mill.rings:
        for index, segment in enumerate(ring):
            if segment.open or segment.length < 10 * TOL:
                continue
            chord = _unit(segment.flat[-1] - segment.flat[0])
            before, after = ring[index - 1].open, ring[(index + 1) % len(ring)].open  # a wall goes on past an open edge
            line = [segment.flat]
            if before:
                line.insert(0, [segment.flat[0] - chord * radius])
            if after:
                line.append([segment.flat[-1] + chord * radius])
            walls.append(np.concatenate(line))
    spans = [(LineString(wall).buffer(radius - TOL, quad_segs=90), wall.dot(aside).min(), wall.dot(aside).max()) for wall in walls]
    outline = np.array(mill.region.exterior.coords)
    along, across = outline.dot(way), outline.dot(aside)
    start, end, low, high = along.min() - 1.0, along.max() + 1.0, across.min(), across.max()
    least = 0.5 * radius  # shorter bits beside a wall's corner are noise

    def row(at):
        """(the pieces of the row at this place, whether no wall beside it is too near)."""
        line = LineString([way * start + aside * at, way * end + aside * at])
        full = [part for part in _lines(line.intersection(mill.region))]
        crossing = [zone for zone, first, last in spans if first < at - TOL and last > at + TOL]
        beside = [zone for zone, first, last in spans if not (first < at - TOL and last > at + TOL)]
        length = lambda parts: sum(_lengths(part)[-1] for part in parts)  # noqa: E731
        pieces = [part for part in _far(full, crossing) if _lengths(part)[-1] > least]
        kept = [part for part in _far(pieces, beside) if _lengths(part)[-1] > least]
        whole = length(kept) > length(pieces) - 10 * TOL
        return (pieces if whole else kept), bool(pieces) and whole

    def first(begin, finish):
        count = max(1, int(math.ceil(abs(finish - begin) / (0.25 * stepover))))
        before = begin
        for number in range(1, count + 1):
            at = begin + (finish - begin) * number / count
            if row(at)[1]:
                a, b = before, at
                for _ in range(18):
                    middle = (a + b) / 2.0
                    a, b = (a, middle) if row(middle)[1] else (middle, b)
                return b
            before = at
        return None

    top = first(high, low)
    if top is None:
        raise MillingError("no room for the tool between the walls")
    bottom = first(low, high) + 10 * TOL
    top -= 10 * TOL
    places = [top - stepover * number for number in range(int(math.ceil((top - bottom) / stepover - 1e-3)))] if top > bottom else []
    rows = [[_on_floor(mill, piece, radius) for piece in row(at)[0]] for at in places + [bottom]]
    return _zigzag([pieces for pieces in rows if pieces], way, flip_order, flip_way)


def _row_way(mill, along_x):
    """The direction of the rows: that of the straight edge closest to x (or y), within 45 degrees of it."""
    target = np.array([1.0, 0.0]) if along_x else np.array([0.0, 1.0])
    straight = [segment.flat for ring in mill.rings for segment in ring if segment.length > TOL and _straight(segment.points)]
    if straight:
        longest = max(_lengths(line)[-1] for line in straight)
        ways = [_unit(line[-1] - line[0]) for line in straight if _lengths(line)[-1] >= 0.2 * longest]
        best = max((way if way.dot(target) >= 0 else -way for way in ways), key=lambda way: way.dot(target))
        if best.dot(target) > math.cos(math.radians(45.0)):
            return best
    return target


def _free(end, way, radius, view, solid, nudge):
    """Whether the tool can go on by its diameter past an end without entering the part."""
    beyond = end + way * 2.0 * radius
    tests = [end + way * radius, beyond]
    tests += [beyond + np.array([math.cos(turn), math.sin(turn), 0.0]) * (radius - 0.01) for turn in np.arange(8) * math.pi / 4.0]
    return not solid.inside(view.world(np.array(tests) + nudge)).any()


def _go_on(points, radius, view, solid, nudge):
    """A row extended by the tool's diameter at the ends where that does not take the tool into the part."""
    start = _free(points[0], end_way(points[::-1]), radius, view, solid, nudge)
    end = _free(points[-1], end_way(points), radius, view, solid, nudge)
    return extend(points, 2.0 * radius * start, 2.0 * radius * end)


def contour(mill, radius, view, solid, nudge, flip_way=False, apart=False):
    """Along the walls, `radius` from them, and out past the open edges. With `apart`, each wall as if the others were not
    there, from end to end: for a cutter wider than the slot it goes under the walls of."""
    if apart:
        return [Row(_on_floor(mill, line[::-1] if flip_way else line, radius)) for line in _alongside(mill.rings[0], radius)]
    pieces = boundary(mill.rings[0], radius, 2.0 * radius + 2.0)
    if not pieces:
        raise MillingError("no room for the tool inside the outline")
    drop = [is_open for _, is_open in pieces]
    if all(drop):
        raise MillingError("no walls to follow: every edge is open")
    if not any(drop):
        line = _clean(np.concatenate([line[:-1] for line, _ in pieces] + [pieces[0][0][:1]]))
        return [Row(_on_floor(mill, line[::-1] if flip_way else line, radius), True)]
    runs = _runs(pieces, drop)
    if flip_way:
        runs = [run[::-1] for run in runs[::-1]]
    return [Row(_go_on(_on_floor(mill, run, radius), radius, view, solid, nudge)) for run in runs]


def too_narrow(mill, rows, radius):
    """(how long the walls are that a contour does not reach as another wall is too near, how near); None if there are none."""
    ring = mill.rings[0]
    walls = [(number, resample(segment.flat, 1.0)[:, :2]) for number, segment in enumerate(ring) if not segment.open and segment.length > 10 * TOL]
    runs = shapely.union_all([LineString(np.asarray(row.points)[:, :2]) for row in rows if len(row.points) > 1])
    missed, near = 0.0, math.inf
    for number, points in walls:
        across = [points_of for other, points_of in walls if (other - number) % len(ring) not in (0, 1, len(ring) - 1)]
        if not across:
            continue
        gaps = shapely.distance(shapely.points(points), shapely.union_all([LineString(line) for line in across]))
        lost = (shapely.distance(shapely.points(points), runs) > radius + 0.5) & (gaps < 2.0 * radius - 0.01)
        if lost.any():
            missed += lost.sum() * _lengths(points)[-1] / (len(points) - 1.0)
            near = min(near, float(gaps[lost].min()))
    return (missed, near) if missed > 2.0 else None


def tween(mill, radius, stepover, view, solid, nudge, flip_order=False, flip_way=False):
    """Between the two sides left when the open edges along x are taken away, or all open edges if that leaves only one: along
    them, and evenly in between."""
    pieces = boundary(mill.rings[0], radius, 2.0 * radius)
    drop = []
    for line, is_open in pieces:
        ways = np.diff(line, axis=0)
        drop.append(is_open and bool((np.abs(ways[:, 0]) >= math.cos(math.radians(2.0)) * np.linalg.norm(ways, axis=1)).all()))
    runs = _runs(pieces, drop) if any(drop) and not all(drop) else []
    if len(runs) < 2:  # open at one end only: between its walls
        drop = [is_open for _, is_open in pieces]
        runs = _runs(pieces, drop) if any(drop) and not all(drop) else []
    if len(runs) < 2:
        raise MillingError("Tween Contour needs open edges along x with a side left on either hand of them")
    a, b = sorted(runs, key=lambda run: _lengths(run)[-1])[-2:]
    a = a if a[-1][1] >= a[0][1] else a[::-1]
    b = b if np.dot(b[-1] - b[0], a[-1] - a[0]) >= 0 else b[::-1]
    if LineString(a).interpolate(0.5, normalized=True).x < LineString(b).interpolate(0.5, normalized=True).x:
        a, b = b, a
    walls = [LineString(segment.flat).buffer(radius - 0.2, quad_segs=90) for ring in mill.rings for segment in ring if not segment.open and segment.length > 10 * TOL]
    # an open edge at the end of a side may be too near to the wall across from it
    first_parts, last_parts = [[part for part in _far([line], walls) if _lengths(part)[-1] > 0.5 * radius] or [line] for line in (a, b)]
    a, b = [max(parts, key=lambda part: _lengths(part)[-1]) for parts in (first_parts, last_parts)]
    gap = _gap(mill.lift(a), mill.lift(b))
    count = max(1, int(math.ceil((gap - TOL) / stepover)))
    if len(a) == len(b):
        between = [a + (b - a) * number / count for number in range(1, count)]
    else:
        marks = np.unique(np.concatenate([_lengths(a) / _lengths(a)[-1], _lengths(b) / _lengths(b)[-1]]))
        p, q = [np.array([LineString(line).interpolate(mark, normalized=True).coords[0] for mark in marks]) for line in (a, b)]
        between = [p + (q - p) * number / count for number in range(1, count)]
    # on a bent floor a line in between may cross a wall
    rows = [first_parts] + [[part for part in _far([line], walls) if _lengths(part)[-1] > 0.5 * radius] for line in between] + [last_parts]
    rows = [[_go_on(_on_floor(mill, part, radius), radius, view, solid, nudge) for part in parts] for parts in rows if parts]
    way = _unit(a[-1] - a[0])
    return _zigzag(rows, way, flip_order, flip_way)


def _gap(a, b):
    """The largest distance between two lines, away from their ends."""
    found = 0.0
    for p, q in ((a, b), (b, a)):
        along = _lengths(p)
        spots = np.stack([np.interp(along[-1] * (0.05 + 0.045 * np.arange(21)), along, p[:, axis]) for axis in range(3)], axis=1)
        for spot in spots:
            start, way = q[:-1], np.diff(q, axis=0)
            at = np.clip(np.einsum("ij,ij->i", spot - start, way) / np.maximum(np.einsum("ij,ij->i", way, way), 1e-12), 0, 1)
            found = max(found, np.linalg.norm(start + way * at[:, None] - spot, axis=1).min())
    return found


def rows_of(strategy, mill, radius, stepover, view, solid, nudge, flip_order=False, flip_way=False, apart=False):
    if strategy == SPIRAL:
        return spiral(mill, radius, stepover, flip_order, flip_way)
    if strategy in (PARALLEL_X, PARALLEL_Y):
        return parallel(mill, strategy == PARALLEL_X, radius, stepover, flip_order, flip_way)
    if strategy == CONTOUR:
        return contour(mill, radius, view, solid, nudge, flip_way, apart)
    if strategy == TWEEN:
        return tween(mill, radius, stepover, view, solid, nudge, flip_order, flip_way)
    raise MillingError("no strategy is called {}".format(strategy))


# ----------------------------------------------------------------------------------------------------------------------
# finishing steps, in the machine's coordinates
# ----------------------------------------------------------------------------------------------------------------------


def clear_ball(points, axes, radius, solid, shank=0.0):
    """Tips moved just as far as needed for a ball-nose tool to clear the part, its direction kept: the ball is
    pushed out of the part, away from the closest point of it, until it only touches; with `shank`, so is the straight piece
    of the tool of that length above the ball. Gives the tips and how many could not be cleared."""
    centers = points + axes * radius
    left = np.arange(len(points))
    heights = np.arange(1, int(math.ceil(shank / (0.25 * radius))) + 1) * 0.25 * radius if shank > 0 else np.zeros(0)
    for turn in range(50):
        if not len(left):
            break
        near, away, _ = solid.closest(centers[left], None if turn == 0 else radius)
        within = solid.inside(centers[left]) if turn == 0 else np.zeros(len(left), dtype=bool)
        cuts = (away < radius - TOL) | within
        sign = np.where(within, -1.0, 1.0)[:, None]
        ways = (centers[left] - near) * sign / np.maximum(away, 1e-9)[:, None]
        ways[away < 1e-6] = axes[left][away < 1e-6]
        centers[left[cuts]] = near[cuts] + ways[cuts] * radius
        busy = cuts.copy()
        if len(heights) and (~cuts).any():
            rest = left[~cuts]
            moves, touching = _clear_shank(centers[rest], axes[rest], radius, heights, solid)
            centers[rest[touching]] += moves[touching]
            busy[np.nonzero(~cuts)[0][touching]] = True
        left = left[busy]
    return centers - axes * radius, len(left)


def clear_end(points, axes, size, solid, most):
    """Tips drawn back along the tool just as far as needed for its flat end, of this radius, to be out of the part, by
    `most` at the most; further than that they stay where they were. Gives the tips and which ones stayed."""
    x = np.cross(axes, [1.0, 0.0, 0.0])
    short = np.linalg.norm(x, axis=1) < 0.1
    x[short] = np.cross(axes[short], [0.0, 1.0, 0.0])
    x /= np.linalg.norm(x, axis=1)[:, None]
    y = np.cross(axes, x)
    rim = np.stack(
        [axes * 0.05] + [axes * 0.05 + (x * math.cos(turn) + y * math.sin(turn)) * size * part for turn in np.arange(12) * math.pi / 6.0 for part in (0.6, 1.0)], axis=1
    )

    def hit(which, back):
        if not len(which):
            return np.zeros(0, dtype=bool)
        spots = points[which][:, None] + rim[which] + axes[which][:, None] * back[:, None, None]
        return solid.inside(spots.reshape(-1, 3)).reshape(len(which), -1).any(axis=1)

    left, free = np.arange(len(points)), np.full(len(points), np.nan)
    for back in np.arange(0.0, most + 1.0, 1.0):
        blocked = hit(left, np.full(len(left), back))
        free[left[~blocked]] = back
        left = left[blocked]
        if not len(left):
            break
    moved = np.nonzero(free > 0.0)[0]
    low, high = free[moved] - 1.0, free[moved]
    for _ in range(5):
        middle = (low + high) / 2.0
        blocked = hit(moved, middle)
        low, high = np.where(blocked, middle, low), np.where(blocked, high, middle)
    back = np.where(np.isnan(free), 0.0, free)
    back[moved] = high
    return points + axes * back[:, None], np.isnan(free)


def _clear_shank(centers, axes, radius, heights, solid):
    count, steps = len(centers), len(heights)
    spots = (centers[:, None] + axes[:, None] * heights[None, :, None]).reshape(-1, 3)
    near = solid.closest(spots, radius)[0]
    from_center = near.reshape(count, steps, 3) - centers[:, None]
    up = np.einsum("ijk,ik->ij", from_center, axes)
    out = from_center - axes[:, None] * up[:, :, None]
    size = np.linalg.norm(out, axis=2)
    depth = np.where((up > 0) & (up <= heights[-1]) & (size < radius - TOL), radius - size, 0.0)
    worst = depth.argmax(axis=1)
    rows = np.arange(count)
    depth, out, size = depth[rows, worst], out[rows, worst], size[rows, worst]
    return out * (-depth / np.maximum(size, 1e-9))[:, None], depth > 0


def helix(point, axis, way, length, radius, pitch, other=False):
    """The points of a spiral down to the start of a pass, along the tool, ending in the pass's own direction (climb
    milling); `other` turns the other way round."""
    way = way - axis * np.dot(way, axis)
    way = _unit(way) if np.linalg.norm(way) > 1e-6 else _unit(np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0]))
    out = np.cross(way, axis) * (-1.0 if other else 1.0)
    turn = 2.0 * math.pi * length / pitch
    step = min(2.0 * math.acos(max(-1.0, 1.0 - 0.01 / radius)), math.radians(10.0))
    count = max(1, int(math.ceil(turn / step - 1e-9)))
    angles = turn * (count - np.arange(count)) / count
    return point - radius * out + radius * (np.cos(angles)[:, None] * out - np.sin(angles)[:, None] * way) + (pitch * angles / (2.0 * math.pi))[:, None] * axis


def turned(axes, about, angle):
    """Directions turned about an axis, in degrees."""
    angle = math.radians(angle)
    about = _unit(np.asarray(about, dtype=float))
    return axes * math.cos(angle) + np.cross(about, axes) * math.sin(angle) + np.outer(axes.dot(about), about) * (1.0 - math.cos(angle))


def seen_floor(faces, solid, view, radius, helper=False):
    """The `Mill` of faces picked: their outline, with a wall where the part is found just outside an edge. A `helper`
    is a surface that is not one of the part's own: it may face either way."""
    from solids import outlines

    loops = [[view.local(curve) for curve in loop] for loop in outlines(faces)]
    plane = _common_plane(faces, view, helper)
    mesh = None
    if plane is None:
        points, normals, triangles, count = [], [], [], 0
        for face in faces:
            p, n, t = face.mesh
            points.append(view.local(p))
            normals.append(view.local(n))
            triangles.append(t + count)
            count += len(p)
        mesh = np.concatenate(points), np.concatenate(normals), np.concatenate(triangles)
        if (mesh[1][:, 2] < 0).mean() > 0.5:
            if not helper:
                raise MillingError("the face is turned away from this side")
            mesh = mesh[0], -mesh[1], mesh[2][:, ::-1]
    return Mill.from_loops(loops, _open_towards(solid, view, radius), plane, mesh)


def _open_towards(solid, view, radius, all_along=False, tall=False):
    """Tells the pieces of an outline the tool may leave over: those with nothing of the part just outside, in their middle
    or `all_along`; for a `tall` straight tool, nothing above that either."""
    nudge = np.array([0.0, 0.0, max(0.01, 0.01 * radius)])

    def is_open(mill, piece):
        segment = Segment(piece, True)
        if segment.length < 10 * TOL:
            return True
        here, inwards = mill.inward(segment)
        spots = here[None]
        if all_along:
            along = _lengths(segment.flat)
            places = along[-1] * np.linspace(0.08, 0.92, max(3, int(along[-1] / 4.0)))
            spots = mill.lift(np.stack([np.interp(places, along, segment.flat[:, axis]) for axis in (0, 1)], axis=1))
        spots = np.concatenate([spots - inwards * min(radius * reach, WALL) + nudge for reach in (0.25, 1.0, 2.0)])
        if tall:
            spots = np.concatenate([spots + [0.0, 0.0, up] for up in _upwards(view.top - spots[:, 2].min())])
        return not solid.inside(view.world(spots)).any()

    return is_open


def _upwards(height, step=4.0):
    """How far above a floor to look for what leans over it: at the top of the beam too, where it leans most."""
    return np.append(np.arange(0.0, max(height - 0.1, 0.1), step), max(height - 0.1, 0.0))


def outlined_floor(line, solid, view, radius):
    """The `Mill` inside a closed contour (n x 3, in the view's coordinates), which has to be flat."""
    if np.linalg.norm(line[-1] - line[0]) > 0.1:
        raise MillingError("this type of machining fills a closed contour: pick the edges all the way round, or use Contour")
    points = line[:-1]
    (a, b, c), *_ = np.linalg.lstsq(np.column_stack([points[:, :2], np.ones(len(points))]), points[:, 2], rcond=None)
    if np.abs(points[:, :2].dot([a, b]) + c - points[:, 2]).max() > 0.1:
        raise MillingError("the contour is not flat: pick the faces in it instead, or use Contour")
    return Mill.from_loops([[line]], _open_towards(solid, view, radius), (a, b, c))


def floors_in(area, plane, solid, view, radius, tall=False):
    """The `Mill`s of an area seen from the tool (shapely), on a plane, with walls where the part is, see `_open_towards`."""
    a, b, c = plane
    mills = []
    for part in getattr(area, "geoms", [area]):
        if part.is_empty or part.geom_type != "Polygon" or part.area < 1.0:
            continue
        loops = [[np.column_stack([ring, ring.dot([a, b]) + c])] for ring in (np.array(ring.coords) for ring in [part.exterior] + list(part.interiors))]
        mills.append(Mill.from_loops(loops, _open_towards(solid, view, radius, True, tall), plane))
    return mills


class Track(object):
    """A contour the tool goes along, in the place of a `Mill`: a line (n x 3, in the view's coordinates) and the `side`
    of it the tool is on: 1 on its left, -1 on its right, 0 with its middle on the line."""

    plane = None

    def __init__(self, line, side, normal, reach):
        self.line, self.side, self.normal = line, side, normal
        self.flat = _clean(line[:, :2])
        if len(self.flat) < 2 or _lengths(self.flat)[-1] < 1.0:
            raise MillingError("the contour runs along the tool: pick another side to reach it from")
        self.closed = bool(np.linalg.norm(line[-1] - line[0]) < 0.1)
        self.rings = [[Segment(line, False)]]
        self.region = LineString(self.flat).buffer(reach * (side or 1), single_sided=True)
        self.low = line[:, 2].min()

    def lift(self, flat):
        """The points above these places, as high as the nearest point of the line."""
        flat = np.atleast_2d(np.asarray(flat, dtype=float))[:, :2]
        start, way = self.line[:-1, :2], np.diff(self.line[:, :2], axis=0)
        size = np.maximum(np.einsum("ij,ij->i", way, way), 1e-12)
        part = np.clip(np.einsum("ijk,jk->ij", flat[:, None] - start[None], way) / size, 0.0, 1.0)
        away = np.linalg.norm(start[None] + way[None] * part[:, :, None] - flat[:, None], axis=2)
        at = away.argmin(axis=1)
        z = self.line[:-1, 2]
        return np.column_stack([flat, z[at] + np.diff(self.line[:, 2])[at] * part[np.arange(len(flat)), at]])

    def normals(self, flat):
        return np.repeat([self.normal], len(np.atleast_2d(flat)), axis=0)

    def row(self, distance, flip_way=False):
        """The row `distance` beside the line, on its side."""
        if not self.side or abs(distance) < 1e-6:
            points = self.line
        else:
            if self.closed:
                area = Polygon(self.flat)
                inwards = area.exterior.is_ccw == (self.side > 0)
                moved = area.buffer(-distance if inwards else distance, quad_segs=32)
                if moved.is_empty:
                    raise MillingError("no room for the tool inside the contour")
                flat = np.array(max(getattr(moved, "geoms", [moved]), key=lambda part: part.area).exterior.coords)
                area_ = 0.5 * np.sum(flat[:-1, 0] * flat[1:, 1] - flat[1:, 0] * flat[:-1, 1])
                flat = flat if (area_ > 0) == area.exterior.is_ccw else flat[::-1]
            else:
                moved = LineString(self.flat).offset_curve(distance * self.side, quad_segs=32)
                if moved.is_empty:
                    raise MillingError("no room for the tool beside the contour")
                flat = np.array(max(getattr(moved, "geoms", [moved]), key=lambda part: part.length).coords)
                if np.dot(flat[-1] - flat[0], self.flat[-1] - self.flat[0]) < 0:
                    flat = flat[::-1]
            points = self.lift(flat)
        return Row(points[::-1] if flip_way else points, self.closed)


def beside(line, solid, view, normal, radius, which="free"):
    """The `Track` along a contour, on the side of it that is free of the part; "other": the other one, "on": neither."""
    if which == "on":
        return Track(line, 0, normal, 2.0 * radius + 4.0)
    tracks = [Track(line, side, normal, 2.0 * radius + 4.0) for side in (1, -1)]
    hits = []
    for track in tracks:
        try:
            spots = resample(track.row(min(radius, 4.0)).points, 4.0)
        except MillingError:
            hits.append(np.inf)
            continue
        # what is above the contour is in the tool's way; what is below it tells the side only where nothing is above
        hits.append(sum(weight * solid.inside(view.world(spots + [0.0, 0.0, up])).mean() for up, weight in ((0.4, 1.0), (5.0, 1.0), (-0.4, 0.1))))
    free = int(hits[1] < hits[0])
    return tracks[free if which == "free" else 1 - free]


def linked_lines(curves, tolerance=0.05):
    """Curves joined end to end as far as they go on into each other."""
    lines, left = [], [np.asarray(curve, dtype=float) for curve in curves]
    while left:
        line = left.pop(0)
        going = True
        while going and np.linalg.norm(line[-1] - line[0]) > tolerance:
            going = False
            for number, other in enumerate(left):
                gaps = [np.linalg.norm(a - b) for a, b in ((line[-1], other[0]), (line[-1], other[-1]), (line[0], other[-1]), (line[0], other[0]))]
                at = int(np.argmin(gaps))
                if gaps[at] < tolerance:
                    other = other if at in (0, 2) else other[::-1]
                    line = np.concatenate([line, other[1:]]) if at < 2 else np.concatenate([other, line[1:]])
                    left.pop(number)
                    going = True
                    break
        lines.append(line)
    return lines


def _common_plane(faces, view, helper=False):
    """The plane faces share, as heights a x + b y + c of the view; None if they share none, or it stands upright."""
    if not all(face.plane for face in faces):
        return None
    normal, point = view.local(faces[0].normal), view.local(faces[0].center)
    for face in faces[1:]:
        if abs(np.dot(normal, view.local(face.normal))) < 1 - 1e-6 or abs(np.dot(view.local(face.center) - point, normal)) > 0.01:
            return None
    if abs(normal[2]) < 0.05:
        raise MillingError("the face stands along the tool: take Contour to go along its foot, or reach it from another side")
    if normal[2] < 0 and not helper:
        raise MillingError("the face is turned away from this side")
    a, b = -normal[0] / normal[2], -normal[1] / normal[2]
    return a, b, point[2] - a * point[0] - b * point[1]


def _straight_through(area, blank, view):
    """The strips of an area seen from the top that are open all the way across the beam."""
    if area.is_empty:
        return area
    left, _, right, _ = area.bounds
    places = np.unique(np.concatenate([np.array(ring.coords)[:, 0] for part in getattr(area, "geoms", [area]) for ring in [part.exterior] + list(part.interiors)]))
    strips = []
    for a, b in zip(places[:-1], places[1:]):
        if b - a > 1e-3:
            strip = shapely.box(a, -1.0, b, blank[1] + 1.0)
            if area.intersection(strip).area > (1.0 - 1e-6) * (b - a) * blank[1] - 1e-3:
                strips.append(shapely.box(a, 0.0, b, blank[1]))
    return unary_union(strips) if strips else MultiPolygon()


def cut_floors(pieces, plane, above, blank, view, through=False):
    """The `Mill`s of what was cut out at a plane (outlines from `solids.cut_out`), kept to what lies `above` (a shapely
    area), with walls but where it reaches the outside of the blank; `through` keeps only what a tool can clear going
    straight across the beam. Gives (mills, their area seen)."""
    areas = []
    for loops in pieces:
        flat = [np.concatenate([curve[:-1] for curve in loop])[:, :3] for loop in loops]
        rings = [view.local(ring)[:, :2] for ring in flat]
        area = Polygon(rings[0], rings[1:]).buffer(0)
        areas.append(area)
    area = unary_union(areas) if areas else MultiPolygon()
    if above is not None:
        area = area.intersection(above)
    if through:
        area = _straight_through(area, blank, view)
    mills = []
    a, b, c = plane

    def outside(points):
        spots = view.world(points)
        return [(np.abs(spots[:, axis] - side) < 0.02) for axis in range(3) for side in (0.0, blank[axis])]

    for part in getattr(area, "geoms", [area]):
        if part.is_empty or part.geom_type != "Polygon" or part.area < 1.0:
            continue
        loops = []
        for ring in [part.exterior] + list(part.interiors):
            flat = np.array(ring.coords)
            points = np.column_stack([flat, flat.dot([a, b]) + c])
            on = outside(points)
            free = np.array([any(side[i] and side[i + 1] for side in on) for i in range(len(points) - 1)])
            change = [i for i in range(len(free)) if free[i] != free[i - 1]]
            if change:
                points = np.concatenate([points[change[0] : -1], points[: change[0] + 1]])
                free = np.roll(free, -change[0])
                marks = [0] + [i for i in range(1, len(free)) if free[i] != free[i - 1]] + [len(free)]
                loops.append([points[i : j + 1] for i, j in zip(marks[:-1], marks[1:])])
            else:
                loops.append([points])

        def is_open(_, piece):
            middle = len(piece) // 2 - (len(piece) % 2 == 0)
            ends = piece[[max(middle, 0), min(middle + 1, len(piece) - 1)]]
            return any(side.all() for side in outside(ends))

        mills.append(Mill.from_loops(loops, is_open, plane))
    return mills, area
