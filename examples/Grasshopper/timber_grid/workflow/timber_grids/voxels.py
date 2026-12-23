"""A multi-resolution voxel model.

A cell is a key ``(level, i, j, k)``: a cube of size ``size / 2**level`` whose lowest corner is at
``origin + (i, j, k) * size / 2**level``. Cells don't overlap: refining a cell replaces it by its eight children.

Nodes and edges are counted on the lattice of the finest level, in integers, so that points shared by cells of
different levels are found exactly. An edge of a coarse cell is split at the corners of finer cells lying on it (the
hanging nodes), so that every edge runs between two neighbouring nodes.

"""

import math

AXES = ("x", "y", "z")


class VoxelModel(object):
    """Cells of a multi-resolution voxel grid.

    Parameters
    ----------
    size : float
        The size of a cell of level 0.
    origin : tuple(float, float, float), optional
        The lowest corner of cell (0, 0, 0, 0).
    cells : iterable(tuple(int, int, int, int)), optional
        The cells, as (level, i, j, k).

    """

    def __init__(self, size, origin=(0.0, 0.0, 0.0), cells=None):
        if size <= 0:
            raise ValueError("The size of a cell must be more than 0, got {}.".format(size))
        self.size = float(size)
        self.origin = tuple(float(value) for value in origin)
        self.cells = set()
        for cell in cells or ():
            self.add(cell)

    @classmethod
    def block(cls, size, counts, origin=(0.0, 0.0, 0.0)):
        """A block of `counts` (nx, ny, nz) cells of level 0."""
        nx, ny, nz = counts
        return cls(size, origin, [(0, i, j, k) for i in range(nx) for j in range(ny) for k in range(nz)])

    @classmethod
    def filled(cls, size, low, high, inside, origin=(0.0, 0.0, 0.0)):
        """The cells of level 0 within the box from `low` to `high` whose centres are `inside`, e.g. a closed shape
        drawn in Rhino.

        Parameters
        ----------
        inside : callable
            Of a point (x, y, z): whether it is inside.

        """
        model = cls(size, origin)
        first = [int(math.floor((low[n] - model.origin[n]) / model.size)) for n in range(3)]
        last = [int(math.ceil((high[n] - model.origin[n]) / model.size)) for n in range(3)]
        for i in range(first[0], last[0]):
            for j in range(first[1], last[1]):
                for k in range(first[2], last[2]):
                    if inside(model.center((0, i, j, k))):
                        model.cells.add((0, i, j, k))
        return model

    @property
    def finest(self):
        """The finest level of any cell, 0 for no cells."""
        return max([cell[0] for cell in self.cells] or [0])

    def cell_size(self, level):
        return self.size / 2**level

    def add(self, cell):
        """Adds a cell, unless it is there already.

        Raises
        ------
        ValueError
            If it overlaps a cell of another level.

        """
        level, i, j, k = [int(value) for value in cell]
        if level < 0:
            raise ValueError("A cell's level must be 0 or more, got {}.".format(level))
        cell = (level, i, j, k)
        if cell in self.cells:
            return
        for other in self.cells:
            if _contains(other, cell) or _contains(cell, other):
                raise ValueError("Cell {} overlaps cell {}.".format(cell, other))
        self.cells.add(cell)

    def remove(self, cell):
        self.cells.discard(tuple(cell))

    def refine(self, cell):
        """Replaces a cell by its eight children, and returns them."""
        level, i, j, k = cell
        if tuple(cell) not in self.cells:
            raise ValueError("No cell {} to refine.".format(tuple(cell)))
        self.cells.remove(tuple(cell))
        children = [(level + 1, 2 * i + a, 2 * j + b, 2 * k + c) for a in (0, 1) for b in (0, 1) for c in (0, 1)]
        self.cells.update(children)
        return children

    def cell_at(self, point):
        """The cell a point lies in, or None. A cell holds its lowest corner and faces, its neighbours the others."""
        for level in sorted(set(cell[0] for cell in self.cells)):
            size = self.cell_size(level)
            cell = (level,) + tuple(int(math.floor((point[n] - self.origin[n]) / size + 1e-9)) for n in range(3))
            if cell in self.cells:
                return cell
        return None

    def cell_of_box(self, low, high, tolerance=1e-3):
        """The cell whose box runs from `low` to `high`, e.g. a box drawn in Rhino.

        Raises
        ------
        ValueError
            If the box is not a cube of the size of a level (`size` halved 0 or more times), or not on its lattice.

        """
        sides = [high[n] - low[n] for n in range(3)]
        side = sum(sides) / 3.0
        if side <= tolerance or max(abs(value - side) for value in sides) > tolerance:
            raise ValueError("The box from {} to {} is not a cube.".format(_short(low), _short(high)))
        level = int(round(math.log(self.size / side, 2)))
        if level < 0 or abs(self.cell_size(level) - side) > tolerance:
            raise ValueError("The box at {} is {:g} wide: a cell is {:g}, or that halved.".format(_short(low), side, self.size))
        size = self.cell_size(level)
        index = []
        for n in range(3):
            value = (low[n] - self.origin[n]) / size
            if abs(value - round(value)) * size > tolerance:
                raise ValueError("The box at {} is off the grid of cells {:g} wide.".format(_short(low), size))
            index.append(int(round(value)))
        return (level,) + tuple(index)

    def box(self, cell):
        """The lowest and the highest corner of a cell."""
        level, i, j, k = cell
        size = self.cell_size(level)
        low = (self.origin[0] + i * size, self.origin[1] + j * size, self.origin[2] + k * size)
        return low, (low[0] + size, low[1] + size, low[2] + size)

    def center(self, cell):
        low, high = self.box(cell)
        return tuple((a + b) / 2.0 for a, b in zip(low, high))

    def point(self, node):
        """The point of a node, given on the lattice of the finest level."""
        step = self.cell_size(self.finest)
        return tuple(self.origin[axis] + node[axis] * step for axis in range(3))

    def corners(self, cell):
        """The eight corners of a cell, on the lattice of the finest level."""
        span = 2 ** (self.finest - cell[0])
        i, j, k = cell[1] * span, cell[2] * span, cell[3] * span
        return [(i + a * span, j + b * span, k + c * span) for a in (0, 1) for b in (0, 1) for c in (0, 1)]

    def nodes(self):
        """The corners of all cells, on the lattice of the finest level, sorted."""
        return sorted(set(corner for cell in self.cells for corner in self.corners(cell)))

    def edges(self):
        """The edges of all cells, split at the nodes lying on them, each once.

        Returns
        -------
        list(dict)
            Sorted, each with `start` and `end`, nodes on the lattice of the finest level, `start` the lower; `axis`,
            0, 1 or 2 for an edge along X, Y or Z; and `level`, the coarsest level of the cells it is an edge of.

        """
        nodes_on_line = {}
        for node in self.nodes():
            for axis in range(3):
                nodes_on_line.setdefault(_line_key(node, axis), set()).add(node[axis])

        pieces = {}
        for cell in self.cells:
            span = 2 ** (self.finest - cell[0])
            low = (cell[1] * span, cell[2] * span, cell[3] * span)
            for axis in range(3):
                others = [other for other in range(3) if other != axis]
                for a in (0, span):
                    for b in (0, span):
                        start = list(low)
                        start[others[0]] += a
                        start[others[1]] += b
                        key = _line_key(start, axis)
                        stops = sorted(value for value in nodes_on_line[key] if low[axis] <= value <= low[axis] + span)
                        for first, second in zip(stops, stops[1:]):
                            begin, end = list(start), list(start)
                            begin[axis], end[axis] = first, second
                            piece = (tuple(begin), tuple(end), axis)
                            pieces[piece] = min(pieces.get(piece, cell[0]), cell[0])
        return [{"start": start, "end": end, "axis": axis, "level": level} for (start, end, axis), level in sorted(pieces.items())]


def _short(point):
    return "({})".format(", ".join("{:g}".format(value) for value in point))


def _contains(outer, inner):
    """Whether a cell lies inside another of a coarser or the same level."""
    if inner[0] < outer[0]:
        return False
    span = 2 ** (inner[0] - outer[0])
    return all(inner[n] // span == outer[n] for n in (1, 2, 3))


def _line_key(node, axis):
    """The line through a node along an axis: the axis and the node's other two coordinates."""
    return (axis,) + tuple(node[other] for other in range(3) if other != axis)
