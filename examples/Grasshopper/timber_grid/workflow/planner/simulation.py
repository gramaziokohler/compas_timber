"""Toolpaths over time: where the tool is at a moment, and what material is left then. No window here.

`Timeline` puts toolpaths one after the other. `Material` mills them out of the blank as far as asked, forwards at once and
backwards from what it kept at the start of each toolpath.

"""

import math

import numpy as np
import stock

CELLS = 5e6  # of the material's grid at most: a longer stretch of beam gets a coarser one
SAFE = 120.0  # how high above the beam a tool goes over to another side of it [mm]
LEFT, DEEP = 0.4, 0.4  # what is further than this from the finished beam counts as left on it, or cut too deep [mm]


class Timeline(object):
    """Toolpaths one after the other: the tool's tip and direction at each point, and the time it gets there [s].

    `owners` tells the toolpath of each move (a point to the next), `kinds` what it is: 0 milling, 1 leading in or out,
    2 to and from the beam, 3 over to the next pass, above the beam if that comes from another side."""

    def __init__(self, paths, blank):
        self.paths = list(paths)
        points, axes, owners, kinds, times, self.starts = [], [], [], [], [], []
        for number, path in enumerate(self.paths):
            self.starts.append(0 if not points else sum(len(part) for part in points) - 1)  # the first of its moves
            for run in path.passes:
                if points:  # over to the next pass
                    way, turns = points[-1][-1:], axes[-1][-1:]
                    if np.dot(turns[0], run.axes[0]) < 0.99 or np.abs(np.dot(run.points[0] - way[0], turns[0])) > 50.0:
                        high = blank[2] + SAFE
                        over = np.array([[way[0][0], way[0][1], max(high, way[0][2])], [run.points[0][0], run.points[0][1], max(high, run.points[0][2])]])
                        points.append(over)
                        axes.append(np.array([turns[0], run.axes[0]]))
                        way = np.concatenate([way, over])
                    way = np.concatenate([way, run.points[:1]])
                    owners.append(np.full(len(way) - 1, number))
                    kinds.append(np.full(len(way) - 1, 3))
                    times.append(np.linalg.norm(np.diff(way, axis=0), axis=1) / path.operation["travel"])
                points.append(run.points)
                axes.append(run.axes)
                owners.append(np.full(len(run.points) - 1, number))
                kinds.append(run.moves)
                times.append(np.linalg.norm(np.diff(run.points, axis=0), axis=1) / path.feeds(run))
        self.points, self.axes = (np.concatenate(points), np.concatenate(axes)) if points else (np.zeros((0, 3)), np.zeros((0, 3)))
        self.owners, self.kinds = [np.concatenate(values).astype(int) if values else np.zeros(0, dtype=int) for values in (owners, kinds)]
        self.times = np.concatenate([[0.0], np.cumsum(np.concatenate(times)) * 60.0]) if times else np.zeros(1)

    @property
    def total(self):
        return float(self.times[-1])

    def move_at(self, time):
        """(the number of the move under way, how much of it is done)."""
        move = int(np.clip(np.searchsorted(self.times, time, side="right") - 1, 0, max(len(self.owners) - 1, 0)))
        long = self.times[move + 1] - self.times[move]
        return move, float(np.clip((time - self.times[move]) / long, 0.0, 1.0)) if long > 1e-9 else 1.0

    def at(self, time):
        """The tool at a moment: (tip, direction, the number of its toolpath, what it does)."""
        move, part = self.move_at(time)
        axis = self.axes[move] * (1.0 - part) + self.axes[move + 1] * part
        axis = axis / max(np.linalg.norm(axis), 1e-9)
        return self.points[move] * (1.0 - part) + self.points[move + 1] * part, axis, int(self.owners[move]), int(self.kinds[move])

    def start_of(self, number):
        """The time a toolpath starts, that is when the one before it is done."""
        return float(self.times[self.starts[number]]) if number < len(self.starts) else self.total


class Material(object):
    """The material left on a lying beam while a timeline is milled."""

    def __init__(self, blank, timeline, places):
        self.timeline, self.places = timeline, list(places)
        stretches = []
        for place in self.places:
            runs = [run for path in timeline.paths for run in path.passes if abs(np.median(run.points[1:-1, 0]) - place.at) < 200.0]
            found = stock.stretch_of(runs, place.faces, blank)
            if found:
                stretches.append(found)
        spacing = stock.SPACING
        cells = sum(high - low for low, high in stock.joined(stretches, blank[0])) * blank[1] * blank[2]
        spacing = max(spacing, math.ceil((cells / CELLS) ** (1.0 / 3.0) * 4.0) / 4.0)
        self.stock = stock.Stock(blank, stretches, spacing)
        self.full = self.stock.volume
        self.shapes = [stock.Shape(path.tool) for path in timeline.paths]
        self.move, self.part = 0, 0.0
        self.kept = [((0, 0.0), self.stock.copy())]

    def to(self, time):
        """Mills up to a moment."""
        move, part = self.timeline.move_at(time)
        if (move, part) < (self.move, self.part):
            (self.move, self.part), state = max(((at, state) for at, state in self.kept if at <= (move, part)), key=lambda pair: pair[0])
            self.stock.restore(state)
        line = self.timeline
        while (self.move, self.part) < (move, part) and len(line.owners):
            at = self.move
            until = part if at == move else 1.0
            a, b, v, w = line.points[at], line.points[at + 1], line.axes[at], line.axes[at + 1]
            first, last = [(a + (b - a) * share, v + (w - v) * share) for share in (self.part, until)]
            if line.kinds[at] != 3:
                self.stock.mill(self.shapes[line.owners[at]], (first[0], last[0]), (first[1], last[1]))
            self.move, self.part = (at, until) if at == move else (at + 1, 0.0)
            if self.part == 0.0 and self.move in line.starts and all(place != (self.move, 0.0) for place, _ in self.kept):
                self.kept.append(((self.move, 0.0), self.stock.copy()))

    def alone(self, number):
        """What is left if only one of the toolpaths is milled, out of the full blank."""
        state, pieces = self.stock.copy(), self.stock.pieces
        self.stock.restore(self.kept[0][1])
        for run in self.timeline.paths[number].passes:
            self.stock.mill(self.shapes[number], run.points, run.axes)
        found = self.surface()
        self.stock.restore(state)
        self.stock.pieces = pieces
        return found

    def surface(self):
        """The surface of what is left, as `Left`."""
        return Left(self)


class Left(object):
    """The material left, to draw: its surface, and how far each point of it is from the finished beam (`off`, negative
    where it is cut too deep)."""

    def __init__(self, material):
        pieces = material.stock.surface()
        for piece in pieces:
            if piece.off is None:
                piece.tell(lambda points: self._off(points, material.places))
        count = np.cumsum([0] + [len(piece.points) for piece in pieces])
        self.points, self.normals, self.off = [np.concatenate([getattr(piece, name) for piece in pieces]) for name in ("points", "normals", "off")]
        self.triangles = np.concatenate([piece.triangles + start for piece, start in zip(pieces, count)])
        self.stretches, self.blank, self.volume = material.stock.stretches, material.stock.blank, material.stock.volume

    @staticmethod
    def _off(points, places):
        found = np.zeros(len(points))
        for place in places:
            near = np.abs(points[:, 0] - place.at) < 159.0  # the piece of the beam a place knows
            for other in places:
                if other is not place:
                    near &= np.abs(points[:, 0] - place.at) <= np.abs(points[:, 0] - other.at)
            if near.any():
                if getattr(place, "design", None) is None:
                    place.design = stock.Design(place.solid)
                found[near] = place.design.off(points[near])
        return found

    @property
    def most(self):
        """(how much is left on the finished beam at most, how much is cut too deep at most) [mm]."""
        return (max(0.0, float(self.off.max())), max(0.0, float(-self.off.min()))) if len(self.off) else (0.0, 0.0)
