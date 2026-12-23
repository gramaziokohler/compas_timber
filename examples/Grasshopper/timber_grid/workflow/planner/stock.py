"""The material left while a beam is milled: what the tools have taken out of its blank so far, and how far that still is
from the design.

The material around the joints is a grid of distances to its surface (negative inside). A tool on its way
from one point to the next takes out all that is nearer than its own surface, so the result is good to about a tenth of
the grid's spacing on smooth faces, and to half of it at sharp edges. `surface` gives the mesh to draw, `Design.off` how far its points are from the finished beam. No window here.

"""

import math

import numpy as np
from scipy.spatial import cKDTree

SPACING = 1.0  # of the grid [mm]
MARGIN = 45.0  # how much of the beam is kept beside what is milled [mm]
EMPTY = 1e3


class Shape(object):
    """The cutting part of a tool as it turns: its radius at heights above the tip, and the ball at its end if it has one."""

    def __init__(self, tool):
        self.ball = tool.radius if tool.ball else 0.0
        self.heights, self.radii = [np.array(values, dtype=np.float32) for values in zip(*tool.profile)]
        self.length, self.widest = float(self.heights[-1]), float(self.radii.max())
        self.even = float(np.ptp(self.radii)) < 1e-6
        slopes = np.diff(self.radii) / np.maximum(np.diff(self.heights), 1e-9)
        self.slope = float(1.0 / math.sqrt(1.0 + np.abs(slopes).max() ** 2)) if len(slopes) else 1.0  # radial to true distance

    def distances(self, across, up):
        """Distances to the tool's surface, negative inside it, `across` from its axis and `up` from its tip."""
        if self.even:
            side = across - self.widest
        else:
            side = (across - np.interp(up, self.heights, self.radii).astype(np.float32)) * self.slope
        return np.maximum(side, np.maximum(self.ball - up, up - self.length))


SLAB = 20  # the surface is worked out again in pieces of so many cells along the beam, where something has changed


class Piece(object):
    """A piece of the material's surface: points, normals, triangles, the number of the cell each point is in, and what is
    told of the points later (`off`)."""

    def __init__(self, points, normals, triangles, cells, before=None):
        self.points, self.normals, self.triangles, self.cells, self.off = points, normals, triangles, cells, None
        self.before = before if before is not None and before.off is not None else None

    def tell(self, off):
        """Sets `off` by a function of points, asked for those only that were not there before."""
        self.off, new = np.zeros(len(self.points)), np.ones(len(self.points), dtype=bool)
        if self.before is not None and len(self.before.cells) and len(self.cells):
            at = np.minimum(np.searchsorted(self.before.cells, self.cells), len(self.before.cells) - 1)
            same = (self.before.cells[at] == self.cells) & (self.before.points[at] == self.points).all(axis=1)
            self.off[same], new = self.before.off[at[same]], ~same
        if new.any():
            self.off[new] = off(self.points[new])
        self.before = None


class Stock(object):
    """The material of a lying beam around its joints: a grid for each stretch of the beam that is milled."""

    def __init__(self, blank, stretches, spacing=SPACING):
        self.blank, self.spacing = np.array(blank, dtype=float), spacing
        self.stretches = joined(stretches, self.blank[0])
        self.grids = []
        for low, high in self.stretches:
            start = np.array([low, 0.0, 0.0]) - 2.0 * spacing
            counts = np.ceil((np.array([high, *self.blank[1:]]) + 2.0 * spacing - start) / spacing).astype(int) + 1
            ways = [(start[axis] + spacing * np.arange(counts[axis])).astype(np.float32) for axis in range(3)]
            off = [np.maximum(-ways[axis], ways[axis] - np.float32(self.blank[axis])) for axis in range(3)]
            values = np.maximum(np.maximum(off[0][:, None, None], off[1][None, :, None]), off[2][None, None, :])
            self.grids.append((ways, values))
        self.pieces = [[None] * int(math.ceil(len(ways[0]) / float(SLAB))) for ways, _ in self.grids]
        self.last = [list(pieces) for pieces in self.pieces]  # the piece each was before it changed

    def copy(self):
        """The state now, to go back to."""
        return [values.astype(np.float16) for _, values in self.grids]

    def restore(self, state):
        for (_, values), kept in zip(self.grids, state):
            values[...] = kept
        self.pieces = [[None] * len(pieces) for pieces in self.pieces]

    def mill(self, shape, points, axes):
        """Takes out what a tool does on its way along points, its directions given."""
        for a, b, v, w in zip(points[:-1], points[1:], axes[:-1], axes[1:]):
            turn = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(v, w))))))
            sink = abs(float(np.dot(b - a, v + w))) / 2.0
            # a sloping way is cut in steps, but for a ball, which is as round whichever way it goes
            count = max(1, int(math.ceil(turn / 2.0)), 1 if shape.ball and shape.even else int(math.ceil(sink / (1.5 * self.spacing))))
            for index in range(count):
                part, later = index / count, (index + 1.0) / count
                axis = v + (w - v) * (part + later) / 2.0
                self._sweep(shape, a + (b - a) * part, a + (b - a) * later, axis / np.linalg.norm(axis))

    def _sweep(self, shape, a, b, axis):
        """A tool moved straight on from a to b."""
        ends = np.array([a, b, a + axis * shape.length, b + axis * shape.length])
        reach = shape.widest * np.sqrt(np.maximum(1.0 - axis**2, 0.0)) + 1.5 * self.spacing
        if shape.ball:
            reach = np.maximum(reach, shape.ball * (1.0 - np.minimum(np.abs(axis), 1.0)) + 1.5 * self.spacing)
        low, high = ends.min(axis=0) - reach, ends.max(axis=0) + reach
        for (ways, values), pieces in zip(self.grids, self.pieces):
            cut = tuple(slice(int(np.searchsorted(ways[axis_], low[axis_])), int(np.searchsorted(ways[axis_], high[axis_], side="right"))) for axis_ in range(3))
            if any(part.start >= part.stop for part in cut):
                continue
            x, y, z = [(ways[axis_][cut[axis_]] - np.float32(a[axis_])) for axis_ in range(3)]
            x, y, z = x[:, None, None], y[None, :, None], z[None, None, :]
            u, move = axis.astype(np.float32), (b - a).astype(np.float32)
            up = x * u[0] + y * u[1] + z * u[2]
            rise = float(np.dot(move, u))
            flat = move - rise * u
            size = float(np.dot(flat, flat))
            square = x * x + y * y + z * z
            if size > 1e-9:
                along = x * flat[0] + y * flat[1] + z * flat[2]
                part = np.clip(along / size, 0.0, 1.0)
                across = np.sqrt(np.maximum(square - up * up - 2.0 * part * along + part * part * size, 0.0))
                off = shape.distances(across, up - part * rise)
            else:
                across = np.sqrt(np.maximum(square - up * up, 0.0))
                off = (
                    shape.distances(across, up - min(rise, 0.0) - np.clip(up - min(rise, 0.0), 0.0, abs(rise))) if shape.even and abs(rise) > 1e-6 else shape.distances(across, up)
                )
            if shape.ball:
                r = np.float32(shape.ball)
                total = size + rise * rise
                cx, cy, cz = x - r * u[0], y - r * u[1], z - r * u[2]
                away = cx * cx + cy * cy + cz * cz
                if total > 1e-9:
                    along = cx * move[0] + cy * move[1] + cz * move[2]
                    part = np.clip(along / total, 0.0, 1.0)
                    away = away - 2.0 * part * along + part * part * total
                off = np.minimum(off, np.sqrt(np.maximum(away, 0.0)) - r)
            block = values[cut]
            np.negative(off, out=off)
            changed = np.nonzero((off > block).any(axis=(1, 2)))[0]
            if len(changed):
                np.maximum(block, off, out=block)
                for number in range(max(cut[0].start + changed[0] - 1, 0) // SLAB, min((cut[0].start + changed[-1] + 1) // SLAB, len(pieces) - 1) + 1):
                    pieces[number] = None

    def surface(self):
        """The material's surface, as a list of `Piece`s: the same ones as before where nothing has changed."""
        for (ways, values), pieces, last in zip(self.grids, self.pieces, self.last):
            for number, piece in enumerate(pieces):
                if piece is None:
                    some = slice(max(number * SLAB - 1, 0), (number + 1) * SLAB + 1)
                    pieces[number] = last[number] = Piece(*surface_of(values[some], (ways[0][some], ways[1], ways[2]), self.spacing, number > 0), last[number])
        return [piece for pieces in self.pieces for piece in pieces]

    @property
    def volume(self):
        """How much material there is [mm3]."""
        return float(sum(np.clip(0.5 - values / self.spacing, 0.0, 1.0).sum() for _, values in self.grids)) * self.spacing**3


def joined(stretches, length):
    """Stretches of a beam, those that meet taken together, kept on the beam."""
    found = []
    for low, high in sorted((max(low, 0.0), min(high, length)) for low, high in stretches):
        if found and low <= found[-1][1] + 1.0:
            found[-1] = (found[-1][0], max(found[-1][1], high))
        else:
            found.append((low, high))
    return found


def stretch_of(passes, faces, blank):
    """The stretch of a beam that passes and faces of a joint take: its lowest and its highest x."""
    xs = [face.box[:, 0] for face in faces]
    for run in passes:
        points = run.points[1:-1]
        near = ((points[:, 1:] > -1.0) & (points[:, 1:] < np.array(blank[1:]) + 1.0)).all(axis=1)
        if near.any():
            xs.append(points[near][:, 0])
    if not xs:
        return None
    xs = np.concatenate(xs)
    return float(xs.min()) - MARGIN, float(xs.max()) + MARGIN


def surface_of(values, ways, spacing, later=False):
    """Where a grid of distances is 0: one point in each cell that the surface goes through, in the middle of where it
    crosses the cell's edges, and two triangles for each edge of the grid it crosses. (points, normals, triangles, the points' cells).
    `later`: the edges along x at the start belong to the piece before."""
    inside = values < 0.0
    count = np.zeros([size - 1 for size in values.shape], dtype=np.int8)
    corners = [(i, j, k) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    for i, j, k in corners:
        count += inside[i : i + count.shape[0], j : j + count.shape[1], k : k + count.shape[2]]
    cells = np.nonzero((count > 0) & (count < 8))
    if not len(cells[0]):
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), dtype=int), np.zeros(0, dtype=int)
    at = np.stack([values[cells[0] + i, cells[1] + j, cells[2] + k] for i, j, k in corners], axis=1)
    total, crossed = np.zeros((len(at), 3), dtype=np.float32), np.zeros(len(at), dtype=np.float32)
    for first, a in enumerate(corners):
        for axis in range(3):
            if a[axis]:
                continue
            second = first + (4, 2, 1)[axis]
            p, q = at[:, first], at[:, second]
            cross = (p < 0.0) != (q < 0.0)
            part = np.where(cross, p / np.where(cross, p - q, 1.0), 0.0)
            for other in range(3):
                total[:, other] += np.where(cross, part if other == axis else a[other], 0.0)
            crossed += cross
    points = total / crossed[:, None]
    # the way out of the material: how the distance changes across the cell
    normals = np.stack(
        [at[:, 4:].sum(axis=1) - at[:, :4].sum(axis=1), at[:, [2, 3, 6, 7]].sum(axis=1) - at[:, [0, 1, 4, 5]].sum(axis=1), at[:, 1::2].sum(axis=1) - at[:, ::2].sum(axis=1)],
        axis=1,
    )
    normals = normals / np.maximum(np.linalg.norm(normals, axis=1), 1e-9)[:, None]
    points = np.stack([ways[axis][cells[axis]] + spacing * points[:, axis] for axis in range(3)], axis=1)
    number = np.full(count.shape, -1, dtype=np.int32)
    number[cells] = np.arange(len(cells[0]), dtype=np.int32)
    triangles = []
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        low = [slice(None)] * 3
        high = [slice(None)] * 3
        lowest = 1 if later and axis == 0 else 0
        low[axis], high[axis] = slice(lowest, -1), slice(lowest + 1, None)
        for way in (u, v):  # edges on the grid's rim have no four cells around them
            low[way] = high[way] = slice(1, -1)
        a, b = inside[tuple(low)], inside[tuple(high)]
        for out, spots in ((False, np.nonzero(a & ~b)), (True, np.nonzero(~a & b))):
            spots = [spots[index] + (1 if index != axis else lowest) for index in range(3)]
            around = []
            for du, dv in ((1, 1), (0, 1), (0, 0), (1, 0)):
                place = list(spots)
                place[u], place[v] = spots[u] - du, spots[v] - dv
                around.append(number[tuple(place)])
            p, q, r, s = around
            quads = [np.stack(corner, axis=1) for corner in (((p, r, q), (p, s, r)) if not out else ((p, q, r), (p, r, s)))]
            triangles += quads
    triangles = np.concatenate(triangles)
    # turned so that they look out
    ways_ = np.cross(points[triangles[:, 1]] - points[triangles[:, 0]], points[triangles[:, 2]] - points[triangles[:, 0]])
    wrong = np.einsum("ij,ij->i", ways_, normals[triangles].sum(axis=1)) < 0
    triangles[wrong] = triangles[wrong][:, ::-1]
    return points, normals, triangles, np.ravel_multi_index(cells, count.shape)


GAP = 1.0  # how far apart the points on the finished beam's faces may be [mm]


class Design(object):
    """The finished beam, as many points on its faces, to tell how far something is from it."""

    def __init__(self, solid, spacing=0.7):
        self.solid = solid
        points, normals = [], []
        for face in solid.faces:
            corners, triangles = face.mesh[0], face.mesh[2]
            ways = face.mesh[1]
            if not len(triangles):
                continue
            a, b, c = [corners[triangles[:, index]] for index in range(3)]
            sizes = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
            counts = np.ceil(sizes / spacing**2).astype(int)
            owner = np.repeat(np.arange(len(triangles)), counts)
            order = np.arange(len(owner)) - np.repeat(np.cumsum(counts) - counts, counts)
            # spread evenly over each triangle
            p, q = (order * 0.7548776662466927 + 0.5) % 1.0, (order * 0.5698402909980532 + 0.5) % 1.0
            fold = p + q > 1.0
            p, q = np.where(fold, 1.0 - p, p)[:, None], np.where(fold, 1.0 - q, q)[:, None]
            points.append(a[owner] + (b - a)[owner] * p + (c - a)[owner] * q)
            n = [ways[triangles[:, index]][owner] for index in range(3)]
            normals.append(n[0] * (1.0 - p - q) + n[1] * p + n[2] * q)
            # and along their sides: in a sliver there are too few points otherwise
            for i, j in ((0, 1), (1, 2), (2, 0)):
                start, end = corners[triangles[:, i]], corners[triangles[:, j]]
                counts = np.ceil(np.linalg.norm(end - start, axis=1) / spacing).astype(int)
                owner = np.repeat(np.arange(len(triangles)), counts)
                part = ((np.arange(len(owner)) - np.repeat(np.cumsum(counts) - counts, counts)) / counts[owner])[:, None]
                points.append(start[owner] * (1.0 - part) + end[owner] * part)
                normals.append(ways[triangles[:, i]][owner] * (1.0 - part) + ways[triangles[:, j]][owner] * part)
        self.points, self.normals = np.concatenate(points), np.concatenate(normals)
        self.normals /= np.maximum(np.linalg.norm(self.normals, axis=1), 1e-9)[:, None]
        self.tree = cKDTree(self.points)

    def off(self, points, reach=60.0):
        """How far points are out of the finished beam, or, negative, in it."""
        away, index = self.tree.query(points, distance_upper_bound=reach, workers=4)
        near = np.isfinite(away)
        found = np.full(len(points), reach)
        out = np.einsum("ij,ij->i", points[near] - self.points[index[near]], self.normals[index[near]])
        # the nearest of the points is up to GAP beside the nearest spot of the face
        found[near] = np.copysign(np.sqrt(np.maximum(out**2, away[near] ** 2 - GAP**2)), out)
        # beside an edge the normal of one face does not tell the side
        unsure = np.nonzero(near)[0][(np.abs(out) < 0.95 * away[near]) & (found[near] ** 2 > 0.36)]
        if len(unsure):
            # a little off the face, as many of these points lie in its plane
            found[unsure] = np.abs(found[unsure]) * np.where(self.solid.inside(points[unsure] + 0.1 * self.normals[index[unsure]]), -1.0, 1.0)
        return found
