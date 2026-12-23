"""Toolpath plans: a list of operations for each side of a kind of joint, worked out on the beam as it lies on the machine.

An operation is a dict (`OPERATION` has every key and its default): a tool, a strategy, what it mills and the side of the
beam it reaches it from, then the finishing steps. What it mills (`on`):

- "faces": faces of the joint, kept by where they are around it, so that the plan fits every joint of its kind;
- "level":  what the joint takes out of the beam at a level plane, `above` the highest point of the faces picked;
- "plane":  the same at the plane of the face picked;
- "middle": the same at the upright plane in the middle of the beam, seen from the side;
- "contour": along edges picked, beside the part or on the line itself, or inside them if they close;
- "cut":    a BTLx processing: the faces it leaves (`part` "faces"), or, layer by layer, all it takes out ("volume").

toolpaths.json keeps the plans (schema toolpath_plans/1): `kinds`, for all joints of a type and role, and `joints`, for a
single joint of a beam which differs ("<joint>/<beam>").

"""

import json
import math
import os
import time

import beams
import milling
import numpy as np
import solids
from compas.geometry import Box
from compas.geometry import Frame
from compas.geometry import Point
from compas_brep import Brep
from milling import MillingError

SCHEMA = "toolpath_plans/1"
AROUND = 160.0  # the piece of the beam looked at, to each side of the joint [mm]
LINK = 4.0  # rows are joined without lifting the tool where they end this many diameters apart, or less, with nothing between
OPPOSITE = {"front": "back", "back": "front", "start": "end", "end": "start", "top": None}
OPERATION = {
    "tool": 403,
    "strategy": milling.PARALLEL_X,
    "on": "faces",
    "faces": [],
    "edges": [],
    "beside": "free",  # contour: the tool goes beside the part ("free"), on the "other" side, or "on" the line
    "cut": None,
    "part": "volume",
    "above": 0.0,
    "through": False,  # at a plane or a level: only what is open straight across the beam
    "side": "top",
    "both": False,  # from the opposite side as well
    "axis": "side",  # the tool's direction: "side", "face" (square to it) or "walls" (its flank along them)
    "apart": False,  # Contour: each wall on its own, for a cutter wider than the slot
    "lean": 0.0,  # and leaned away from the wall it follows [degrees]
    "stepover": None,  # None: a third of the diameter
    "steps": None,
    "step_depth": None,
    "step_way": "side",  # layers above each other towards the tool's "side" of the beam, or square to the "face"
    "tolerance": 0.0,  # how much deeper into the walls [mm]
    "tolerance_top": None,  # the same at the uppermost layer, changing evenly down to `tolerance`; None: the same
    "deeper": 0.0,  # how much further along the tool [mm]
    "round": 0.0,  # a ball nose rolled over the edges at the rows' ends, to this radius [mm]: see `_over_edge`
    "extend": 0.0,  # how much longer each row, out of the part, at its start [mm]
    "extend_end": None,  # and at its end; None: the same
    "spacing": None,  # of the points along a row; None: a fifth of the diameter
    "ball": True,  # kept clear of the part: a ball nose on faces, the end of a flat tool along a contour
    "shank": 20.0,  # and the piece of the tool of this length above the ball [mm]
    "entry": "straight",  # the lead in, one of `LEADS`
    "entry_length": 10.0,
    "entry_radius": 6.0,
    "entry_pitch": 4.0,  # of a spiral; how high a ramp is
    "entry_other": False,  # from the other side, or turning the other way round
    "entry_feed": None,  # None: the feed
    "exit": "straight",  # the lead out
    "exit_length": 10.0,
    "exit_radius": 6.0,
    "exit_pitch": 4.0,
    "exit_other": False,
    "retract": 17.0,  # how far above the beam a tool starts and ends [mm], as in the programs the recipes come from
    "travel": 10000.0,  # the feed to and from there [mm/min]
    "stay_down": True,  # rows joined without lifting the tool where there is nothing in the way
    "flip_order": False,
    "flip_way": False,
    "feed": None,  # None: the tool's
    "speed": None,
    "active": True,
}
LEADS = ("straight", "spiral", "ramp", "line", "side", "arc")
LIGHT = {"entry", "exit", "retract", "travel", "feed", "speed", "active"}  # what the rows do not depend on, and all that starts with these two
WALL_REACH = 0.5  # how far a ball nose may go into a wall at the end of a longer row, before it is cleared [radius]
STEEP = 0.35  # faces that stand up more than this (sine) are milled with the tool's flank, by Contour
_BLANK_TOL = 0.05


# ----------------------------------------------------------------------------------------------------------------------
# a joint of a lying beam
# ----------------------------------------------------------------------------------------------------------------------


class Place(object):
    """A joint of a beam as it lies on the machine: its faces and the solid around it.

    Parameters
    ----------
    faces : list of :class:`solids.Face`
        The faces of the whole lying beam.
    shape : OCC shape
        The lying beam.
    blank : tuple
        Its blank's DX, DY and DZ.
    at : float
        Where the joint is along x.
    others : list of float
        Where the beam's other joints are.

    """

    def __init__(self, faces, shape, blank, at, others=()):
        self.blank, self.at, self.others = tuple(blank), at, list(others)
        self.low, self.high = at - AROUND, at + AROUND
        self.solid = solids.Solid(shape, (max(self.low, -1.0), -1.0, -1.0), (min(self.high, blank[0] + 1.0), blank[1] + 1.0, blank[2] + 1.0))
        self.faces = [face for face in faces if self._nearest(face.center[0]) and not self._outside(face)]
        self._keys = self._edges = self._edge_keys = self._cuts = None
        self.make_cuts = None
        self.memory = {}  # rows worked out before, by what they depend on

    def inside(self, points):
        """Which points are in the part: only those in the blank have to be looked at."""
        found = ((points > 0.0) & (points < np.asarray(self.blank))).all(axis=1)
        if found.any():
            found[found] = self.solid.inside(points[found])
        return found

    @property
    def edges(self):
        """The edges of the joint's faces, each once: (points along it, the faces it belongs to)."""
        if self._edges is None:
            found = {}
            for index, face in enumerate(self.faces):
                for _, points in face.edges:
                    along = milling._lengths(points)
                    middle = [np.interp(along[-1] / 2.0, along, points[:, axis]) for axis in range(3)]
                    if along[-1] > 0.5:
                        found.setdefault(tuple(np.round(middle, 1) + 0.0) + (round(float(along[-1]), 1),), (points, []))[1].append(index)
            self._edges = [(points, faces) for points, faces in found.values()]
        return self._edges

    @property
    def cuts(self):
        """What each BTLx processing of the joint takes out of the blank on its own (`Cut`). Slow the first time."""
        if self._cuts is None:
            self._cuts = self.make_cuts(self) if self.make_cuts else []
        return self._cuts

    def _nearest(self, x):
        return abs(x - self.at) <= min([abs(x - other) for other in self.others] + [AROUND])

    def _outside(self, face):
        """Whether a face is one of the blank's own."""
        return any(
            abs(face.box[row][axis] - side) < _BLANK_TOL
            for axis, side in ((0, 0.0), (0, self.blank[0]), (1, 0.0), (1, self.blank[1]), (2, 0.0), (2, self.blank[2]))
            for row in (0,)
            if np.ptp(face.box[:, axis]) < _BLANK_TOL
        )

    # -- faces by where they are

    @property
    def keys(self):
        """For each face, where it is: its middle from the joint's place on the beam's underside, in the middle of its
        width, its area and its normal."""
        if self._keys is None:
            start = np.array([self.at, self.blank[1] / 2.0, 0.0])
            self._keys = [
                {"at": [round(float(v), 2) for v in face.center - start], "area": round(float(face.area), 1), "normal": [round(float(v), 3) for v in face.normal]}
                for face in self.faces
            ]
        return self._keys

    def find(self, key, turn=(1, 1)):
        """The index of the face a key means, seen with x and y turned over (-1) or not; None if it is not here."""
        flip = np.array([turn[0], turn[1], 1.0])
        best = None
        for index, own in enumerate(self.keys):
            off = np.linalg.norm(np.array(own["at"]) - np.array(key["at"]) * flip)
            if off < 2.0 and np.dot(own["normal"], np.array(key["normal"]) * flip) > 0.95 and abs(own["area"] - key["area"]) < 0.05 * key["area"] + 5.0:
                if best is None or off < best[0]:
                    best = (off, index)
        return best[1] if best else None

    @property
    def edge_keys(self):
        """For each edge, where it is, as `keys` tells for faces: its middle, length and direction."""
        if self._edge_keys is None:
            start = np.array([self.at, self.blank[1] / 2.0, 0.0])
            self._edge_keys = []
            for points, _ in self.edges:
                along = milling._lengths(points)
                middle = np.array([np.interp(along[-1] / 2.0, along, points[:, axis]) for axis in range(3)])
                self._edge_keys.append({"at": [round(float(v), 2) for v in middle - start], "length": round(float(along[-1]), 1)})
        return self._edge_keys

    def find_edge(self, key, turn=(1, 1)):
        """The index of the edge a key means, as `find` does for faces."""
        flip = np.array([turn[0], turn[1], 1.0])
        best = None
        for index, own in enumerate(self.edge_keys):
            off = np.linalg.norm(np.array(own["at"]) - np.array(key["at"]) * flip)
            if off < 1.5 and abs(own["length"] - key["length"]) < 0.02 * key["length"] + 0.5 and (best is None or off < best[0]):
                best = (off, index)
        return best[1] if best else None

    def find_cut(self, key, turn=(1, 1)):
        """The index of the BTLx cut a key means: the one of its type and name, the nearest one of several."""
        at = np.array(key["at"]) * np.array([turn[0], turn[1], 1.0])
        alike = [(np.linalg.norm(np.array(cut.key["at"]) - at), index) for index, cut in enumerate(self.cuts) if (cut.key["type"], cut.key["name"]) == (key["type"], key["name"])]
        return min(alike)[1] if alike else None

    def smooth_edges(self, index):
        """An edge with those that go on from its ends without a corner."""
        found, ends = [index], [(self.edges[index][0], 0), (self.edges[index][0], -1)]
        while ends:
            points, end = ends.pop()
            spot = points[end]
            way = milling._unit(points[end] - points[1 if end == 0 else -2])
            best = None
            for other, (line, _) in enumerate(self.edges):
                if other in found:
                    continue
                for side in (0, -1):
                    if np.linalg.norm(line[side] - spot) < 0.05:
                        turn = float(np.dot(way, milling._unit(line[1 if side == 0 else -2] - line[side])))
                        if turn > math.cos(math.radians(8.0)) and (best is None or turn > best[0]):
                            best = (turn, other, side)
            if best:
                found.append(best[1])
                ends.append((self.edges[best[1]][0], -1 if best[2] == 0 else 0))
        return sorted(found)

    def around(self, face):
        """The edges of a face's outer outline."""
        loop = np.concatenate(solids.outlines([self.faces[face]])[0])
        return [index for index, (points, faces) in enumerate(self.edges) if face in faces and np.linalg.norm(loop - points[len(points) // 2], axis=1).min() < 0.05]

    def turn(self, operations):
        """How this joint sits compared to the one the operations were made on: as it is, turned round, or mirrored
        along or across the beam: the way that finds the most of their faces."""
        keys = [(self.find, key) for operation in operations for key in operation["faces"]]
        keys += [(self.find_edge, key) for operation in operations for key in operation.get("edges", ())]
        keys += [(self._at_cut, operation["cut"]) for operation in operations if operation.get("cut")]
        ways = ((1, 1), (-1, -1), (-1, 1), (1, -1))
        return max(ways, key=lambda way: (sum(find(key, way) is not None for find, key in keys), -ways.index(way))) if keys else ways[0]

    def _at_cut(self, key, turn):
        """The cut a key means, if it is where the key says."""
        index = self.find_cut(key, turn)
        off = np.linalg.norm(np.array(self.cuts[index].key["at"]) - np.array(key["at"]) * np.array([turn[0], turn[1], 1.0])) if index is not None else np.inf
        return index if off < 5.0 else None

    def neighbours(self, index):
        """The faces sharing an edge with one: (index, a middle point of the edge)."""
        found = []
        for edge, points in self.faces[index].edges:
            for other, face in enumerate(self.faces):
                if other != index and any(edge.IsSame(own) for own, _ in face.edges):
                    found.append((other, points[len(points) // 2]))
        return found

    def groups(self, indices):
        """Faces that go on smoothly into each other taken together, to be milled as one."""
        left, groups = list(indices), []
        while left:
            group = [left.pop(0)]
            for index in group:
                for other, _ in self.neighbours(index):
                    if other in left and self._smooth(index, other):
                        left.remove(other)
                        group.append(other)
            groups.append(sorted(group))
        return groups

    def _smooth(self, a, b):
        for edge, points in self.faces[a].edges:
            if any(edge.IsSame(own) for own, _ in self.faces[b].edges):
                middle = points[len(points) // 2]
                ways = [normals[np.linalg.norm(spots - middle, axis=1).argmin()] for spots, normals, _ in (self.faces[a].mesh, self.faces[b].mesh)]
                return bool(np.dot(*ways) > math.cos(math.radians(10.0)))
        return False


class Cut(object):
    """What a BTLx processing takes out of the blank on its own, as it lies on the machine."""

    def __init__(self, number, processing, shape, place, side):
        data = processing["data"]
        self.number, self.kind, self.name = number, processing["dtype"].split("/")[-1], data.get("name")
        self.side = side  # of the beam it is written on: "top", "front", "back", "under", "start" or "end"
        self.solid = solids.Solid(shape)
        self.box = np.array([[face.box[0] for face in self.solid.faces], [face.box[1] for face in self.solid.faces]])
        self.box = np.array([self.box[0].min(axis=0), self.box[1].max(axis=0)])
        start = np.array([place.at, place.blank[1] / 2.0, 0.0])
        self.key = {"type": self.kind, "name": self.name, "at": [round(float(v), 1) for v in self.box.mean(axis=0) - start]}
        self.faces = [index for index, face in enumerate(place.faces) if self._leaves(face)]

    @property
    def title(self):
        return "{}: {}".format(self.name, self.kind) if self.name and self.name != self.kind else self.kind

    def _leaves(self, face, slack=0.2):
        """Whether a face of the finished beam is the work of this cut."""
        points, normals, triangles = face.mesh
        corners = points[triangles]
        middles = corners.mean(axis=1)
        sizes = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1)
        chosen = np.argsort(-sizes)[:60]
        near, away, owners = self.solid.closest(middles[chosen], slack)
        on = np.array([distance < slack and self._turned(owner, spot, way) for distance, owner, spot, way in zip(away, owners, near, normals[triangles[chosen]].mean(axis=1))])
        return bool(sizes[chosen][on].sum() > 0.8 * sizes[chosen].sum())

    def _turned(self, owner, spot, way):
        """Whether the cut's surface looks the other way there, into what is left."""
        points, normals, _ = self.solid.faces[owner].mesh
        return bool(np.dot(normals[np.linalg.norm(points - spot, axis=1).argmin()], way) < -0.8)


class Lying(object):
    """A beam as it lies on the machine with one side up: its faces, and the places of the joints open upwards."""

    def __init__(self, folder, data, entry, side):
        shape = data["shapes"][entry["shape"]]
        beam = beams.timber_beam(shape)
        self.tag, self.side, self.blank = entry["tag"], side, beams.size(beam, side)
        self.matrix = beams.lying(beam, side).matrix
        self.beam, self.shape_cuts = beam, shape["cuts"]
        self.shape = solids.moved(solids.read_step(beams.step_of(folder, entry["shape"])), self.matrix)
        self.faces = solids.faces_of(self.shape)
        self.joints = entry["joints"]
        self._places = {}

    @property
    def open(self):
        """The joints that can be milled with this side up."""
        return [index for index, joint in enumerate(self.joints) if self.side in joint["open"]]

    def place(self, index):
        if index not in self._places:
            others = [joint["at"] for number, joint in enumerate(self.joints) if number != index]
            self._places[index] = Place(self.faces, self.shape, self.blank, self.joints[index]["at"], others)
            self._places[index].make_cuts = lambda place: self._cuts_of(index, place)
        return self._places[index]

    def _cuts_of(self, joint, place):
        """The BTLx cuts of a joint, each made by COMPAS Timber on a piece of the blank."""
        turn = np.array(self.matrix, dtype=float)
        start = self.beam._resolve_blank_extensions()[0]
        low, high = max(place.low, 0.0) - start, min(place.high, self.blank[0]) - start
        box = Box(high - low, self.beam.width, self.beam.height, Frame(Point((low + high) / 2.0, 0, 0), [1, 0, 0], [0, 1, 0]))
        found = []
        for number, cut in enumerate(self.shape_cuts):
            if cut["joint"] != joint:
                continue
            blank = Brep.from_box(box)
            pieces = Brep.from_boolean_difference(blank, self.beam.features[number].apply(blank, self.beam))
            if not pieces:
                continue
            normal = turn[:3, :3].dot(np.array(list(self.beam.ref_sides[cut["processing"]["data"]["ref_side_index"]].normal)))
            side = max(
                (("top", normal[2]), ("under", -normal[2]), ("front", -normal[1]), ("back", normal[1]), ("start", -normal[0]), ("end", normal[0])), key=lambda pair: pair[1]
            )[0]
            shape = pieces[0].native_brep if len(pieces) == 1 else solids.together([piece.native_brep for piece in pieces])
            found.append(Cut(number, cut["processing"], solids.moved(shape, self.matrix), place, side))
        return found


# ----------------------------------------------------------------------------------------------------------------------
# working an operation out
# ----------------------------------------------------------------------------------------------------------------------


class Pass(object):
    """The tool from one retract to the next: the tip and the direction (tip to holder) at each point; `travel` tells
    the moves through the air, to and from the retract plane, `over` how far the tool is meant to go into an edge that
    it rounds there [mm], `lead` how many points at the start and at the end lead in and out."""

    def __init__(self, points, axes, travel, over, lead=(0, 0)):
        self.points, self.axes, self.travel, self.over, self.lead = points, axes, travel, over, lead

    @property
    def length(self):
        return float(np.linalg.norm(np.diff(self.points, axis=0), axis=1).sum())

    @property
    def moves(self):
        """What each move is, from a point to the next: 0 milling, 1 leading in or out, 2 through the air."""
        found = np.zeros(len(self.points) - 1, dtype=int)
        found[: 1 + self.lead[0]] = 1
        found[len(found) - 1 - self.lead[1] :] = 1
        found[[0, -1]] = 2
        return found


class Toolpath(object):
    """What an operation comes to: its passes, how it went (`notes`), and the outlines of what it mills."""

    def __init__(self, operation, tool):
        self.operation, self.tool = operation, tool
        self.passes, self.notes, self.outlines = [], [], []
        self.cuts = 0.0  # how far the tool's end goes into the part [mm], see `_cuts`

    def moved(self, along):
        """The same further along the beam."""
        by = np.array([along, 0.0, 0.0])
        other = Toolpath(self.operation, self.tool)
        other.notes, other.cuts = list(self.notes), self.cuts
        other.passes = [Pass(run.points + by, run.axes, run.travel, run.over, run.lead) for run in self.passes]
        other.outlines = [points + by for points in self.outlines]
        return other

    @property
    def feed(self):
        return self.operation["feed"] or self.tool.feed

    @property
    def speed(self):
        return self.operation["speed"] or self.tool.speed

    @property
    def minutes(self):
        """How long it takes, without speeding up and slowing down."""
        return sum(float((np.linalg.norm(np.diff(run.points, axis=0), axis=1) / self.feeds(run)).sum()) for run in self.passes)

    def feeds(self, run):
        """The feed of each move of a pass [mm/min]. Down to its start the tool is as slow as on the way in: it may already be in the wood there."""
        found = np.array([self.feed, self.operation["entry_feed"] or self.feed, self.operation["travel"]], dtype=float)[run.moves]
        found[0] = self.operation["entry_feed"] or self.feed
        return found

    @property
    def tilts(self):
        """The least and the most the tool leans from upright [degrees]."""
        if not self.passes:
            return None
        up = np.concatenate([path.axes[:, 2] for path in self.passes])
        return tuple(float(math.degrees(math.acos(min(1.0, max(-1.0, value))))) for value in (up.max(), up.min()))


def complete(operation):
    """The operation with the defaults of what it leaves out."""
    return dict(OPERATION, **operation)


def work_out(operation, place, tools, turn=(1, 1)):
    """The :class:`Toolpath` of an operation on a joint. `turn`: how the joint sits compared to the one the operation was
    made on, see `Place.turn`. Raises MillingError if it cannot be milled this way."""
    operation = complete(operation)
    if operation["tool"] not in tools:
        raise MillingError("tool {} is not in the tool file".format(operation["tool"]))
    tool = tools[operation["tool"]]
    path = Toolpath(operation, tool)
    side = operation["side"]
    if (side in ("front", "back") and turn[1] < 0) or (side in ("start", "end") and turn[0] < 0):
        side = OPPOSITE[side]
    sides = [(side, turn)]
    if operation["both"] and OPPOSITE[side]:
        across = side in ("front", "back")
        sides.append((OPPOSITE[side], (turn[0], -turn[1]) if across else (-turn[0], turn[1])))
    for name, way in sides:
        try:
            _from_side(path, place, milling.View(name, place.blank), way)
        except MillingError as error:
            if len(sides) == 1:
                raise
            path.notes.append("from the {}: {}".format(name, error))
    if not path.passes:
        raise MillingError("; ".join(path.notes) or "nothing to mill")
    key = "cuts", json.dumps([operation[name] for name in sorted(operation) if name not in ("active", "feed", "speed", "travel", "entry_feed")]), turn
    if key not in place.memory:
        place.memory[key] = _cuts(path, place)
    path.cuts, unwanted, leading = place.memory[key]
    for depth, when in ((unwanted, ""), (leading, " on its way in or out")):
        if depth > max(operation["tolerance"], 0.0) + 0.3:
            path.notes.append("the tool goes {:.1f} mm into the part{}".format(depth, when))
    return path


def _cuts(path, place, step=3.0):
    """How far the tool goes into the part, its ball, or its end face and its sides: at most; along the rows, where
    it does not round an edge; and on the ways in and out."""
    points, axes, over, rows, tool = [], [], [], [], path.tool
    for run in path.passes:
        # a cutter wider at its end than above it cuts on its way out too
        some = slice(None) if tool.dovetail else slice(1, -1)
        tips, ways, rounds = run.points[some], run.axes[some], run.over[some]
        along = milling._lengths(tips)
        at = np.interp(np.linspace(0.0, along[-1], int(math.ceil(along[-1] / step)) + 1), along, np.arange(len(tips)))
        short = np.diff(along)[np.minimum(at.astype(int), len(tips) - 2)] <= step
        at = np.unique(np.where(short, np.round(at), at))  # points of the toolpath itself where they are close enough
        low = np.minimum(at.astype(int), len(tips) - 2)
        part = (at - low)[:, None]
        points.append(tips[low] * (1.0 - part) + tips[low + 1] * part)
        axes.append(ways[low] * (1.0 - part) + ways[low + 1] * part)
        over.append(np.minimum(rounds[low], rounds[low + 1]))
        first, last = [count + 1 if count and tool.dovetail else count for count in run.lead]
        rows.append((at >= first) & (at <= len(tips) - 1 - last))
    points, axes, over, rows, radius = np.concatenate(points), np.concatenate(axes), np.concatenate(over), np.concatenate(rows), tool.radius
    most = lambda depth, where: max(0.0, float(np.where(where, depth, 0.0).max())) if len(depth) else 0.0  # noqa: E731
    if tool.ball:
        centers = points + axes * radius
        away = place.solid.closest(centers, radius)[1]
        inside = place.solid.inside(centers)
        depth = np.where(inside, radius + np.where(np.isfinite(away), away, 0.0), radius - away)
        beyond = depth > over + 0.2
        return most(depth, True), most(depth, beyond & rows), most(depth, beyond & ~rows)
    x = np.cross(axes, [1.0, 0.0, 0.0])
    short = np.linalg.norm(x, axis=1) < 0.1
    x[short] = np.cross(axes[short], [0.0, 1.0, 0.0])
    x /= np.linalg.norm(x, axis=1)[:, None]
    y = np.cross(axes, x)
    rings = [(0.0, 0.6 * radius)] + _rings(points, axes, tool, place.blank)
    rim = np.concatenate(
        [points] + [points + axes * height + (x * math.cos(turn) + y * math.sin(turn)) * size for height, size in rings for turn in np.arange(12) * math.pi / 6.0]
    )
    rows = np.tile(rows, len(rim) // len(points))
    within = place.inside(rim)
    depth, rows = place.solid.closest(rim[within])[1] if within.any() else np.zeros(0), rows[within]
    return most(depth, True), most(depth, rows), most(depth, ~rows)


def _rings(points, axes, tool, blank, step=6.0):
    """Where to look along a tool standing at these points: (how far above its tip, its radius there), all the way up as far
    as it is in the beam, and where it comes out of it, as walls lean over it most there."""
    heights, radii = zip(*tool.profile)
    with np.errstate(divide="ignore", invalid="ignore"):
        ways = np.where(axes > 1e-9, (np.asarray(blank) - points) / axes, np.where(axes < -1e-9, -points / axes, np.inf)).min(axis=1)
    leave = np.clip(ways - 0.05, 0.0, heights[-1])
    top = min(heights[-1], leave.max() + step)
    up = np.unique(np.concatenate([np.arange(0.0, top, step), [height for height in heights if height <= top]]))
    return [(height, float(np.interp(height, heights, radii))) for height in up] + [(leave[:, None], np.interp(leave, heights, radii)[:, None])]


def _from_side(path, place, view, turn):
    operation, tool = path.operation, path.tool
    memory = json.dumps([dict((key, value) for key, value in operation.items() if key.split("_")[0] not in LIGHT), view.name, list(turn)], sort_keys=True)
    if memory not in place.memory:
        while len(place.memory) > 60:
            place.memory.pop(next(iter(place.memory)))
        place.memory[memory] = _runs(operation, tool, place, view, turn)
    outlines, runs, notes = place.memory[memory]
    path.outlines += outlines
    path.notes += notes
    path.passes += [_in_and_out(tips, axes, over, view, operation, place, tool) for tips, axes, over in runs]


def _runs(operation, tool, place, view, turn):
    """What a tool does from one side: the outlines of the floors, the runs on them (tips, directions, how far they round
    an edge), and notes on how it went. MillingError if there are none."""
    path = Toolpath(operation, tool)
    stepover = operation["stepover"] or tool.diameter / 3.0
    nudge = np.array([0.0, 0.0, max(0.01, 0.01 * tool.radius)])
    mirrored = turn[0] * turn[1] < 0
    layers = _layers(operation, place, view, turn, max(tool.radius - operation["tolerance"], 0.5), path)
    problems, done, runs = [], {}, []
    for number, mills in enumerate(layers):
        tolerance = operation["tolerance"]
        if operation["tolerance_top"] is not None and len(layers) > 1:
            tolerance += (operation["tolerance_top"] - tolerance) * (len(layers) - 1 - number) / (len(layers) - 1.0)
        radius = tool.radius - tolerance
        for mill, lift in mills:
            path.outlines += [view.world(np.concatenate([segment.points for segment in ring])) + lift for ring in mill.rings]
            key = id(mill), round(tolerance, 4)
            if key not in done:
                try:
                    if isinstance(mill, milling.Track):
                        rows = [mill.row(radius, operation["flip_way"] != mirrored)]
                    else:
                        rows = milling.rows_of(
                            operation["strategy"], mill, radius, stepover, view, place.solid, nudge, operation["flip_order"], operation["flip_way"] != mirrored, operation["apart"]
                        )
                    done[key] = _finish(path, place, view, mill, rows, tolerance)
                    if operation["strategy"] == milling.CONTOUR and not operation["apart"] and not isinstance(mill, milling.Track):
                        narrow = milling.too_narrow(mill, rows, radius)
                        if narrow:
                            problems.append("{:.0f} mm of the walls are not milled: only {:.1f} mm apart there, the tool needs {:.1f}".format(narrow[0], narrow[1], 2.0 * radius))
                except MillingError as error:
                    problems.append(str(error))
                    done[key] = []
            runs += [(tips + lift, axes, over) for tips, axes, over in done[key]]
    notes = path.notes + sorted(set(problems), key=problems.index)
    if not runs:
        raise MillingError(problems[0] if problems else "nothing to mill")
    return path.outlines, runs, notes


def _layers(operation, place, view, turn, radius, path):
    """The floors to mill, the ones on top first: for each layer, (mill, how far it is moved from where it is)."""
    if operation["on"] == "contour":
        return _along_contours(operation, place, view, turn, radius, path)
    faces, by_cut = [place.find(key, turn) for key in operation["faces"]], operation["on"] == "cut"
    if by_cut:
        cut = place.find_cut(operation["cut"], turn) if operation["cut"] else None
        if cut is None:
            raise MillingError("this joint does not have the BTLx cut picked" if operation["cut"] else "pick the BTLx cut to mill")
        if operation["part"] == "volume":
            return _through_volume(operation, place, view, place.cuts[cut], radius, _straight(operation, path.tool), path.tool.dovetail)
        faces = [index for index in place.cuts[cut].faces if view.local(place.faces[index].normal)[2] > STEEP and place.faces[index].area > 20.0]
        if not faces:
            raise MillingError("no face that this BTLx cut leaves looks to this side")
    elif operation["faces"] and None in faces:
        faces = [index for index in faces if index is not None]
        if not faces:
            raise MillingError("this joint does not have the faces picked")
        path.notes.append("not every face picked is found on this joint")
    if operation["on"] == "faces" or by_cut:
        if not faces:
            raise MillingError("pick the faces to mill")
        mills, problems = [], []
        for group in place.groups(faces):
            try:
                if operation["strategy"] == milling.CONTOUR and max(abs(view.local(place.faces[index].normal)[2]) for index in group) < STEEP:
                    mills += [milling.beside(line, place.solid, view, np.array([0.0, 0.0, 1.0]), radius, operation["beside"]) for line in _foot(place, view, group)]
                    continue
                mill = milling.seen_floor([place.faces[index] for index in group], place.solid, view, radius)
                mills += _clear_of_overhangs(mill, place, view, radius) if _straight(operation, path.tool) else [mill]
            except MillingError as error:
                problems.append(str(error))
        if not mills:
            raise MillingError(problems[0])
        path.notes += problems
        return _repeated(operation, mills, view)

    if operation["on"] == "middle":
        a, b, c = 0.0, 0.0, view.top / 2.0 if view.name in ("back", "end") else view.top - place.blank[1 if view.name == "front" else 0] / 2.0
        if view.name == "front":
            c = -place.blank[1] / 2.0
        elif view.name == "back":
            c = place.blank[1] / 2.0
        else:
            raise MillingError("the middle of the beam is reached from the front or the back")
    else:
        if not faces:
            raise MillingError("pick the face the cut goes down to")
        chosen = [place.faces[index] for index in faces]
        if operation["on"] == "plane":
            a, b, c = milling._common_plane(chosen[:1], view) if chosen[0].plane else (None, None, None)
            if a is None:
                raise MillingError("the face picked is not flat")
        else:
            a, b, c = 0.0, 0.0, max(view.local(points)[:, 2].max() for face in chosen for _, points in face.edges)
    c += operation["above"]
    # down to the lowest place of the plane on the beam
    corners = view.local(np.array([[x, y, z] for x in (place.low, place.high) for y in (0, place.blank[1]) for z in (0, place.blank[2])]))
    height_above = view.top - c - min(corners[:, :2].dot([a, b])) if operation["on"] == "plane" else view.top - c
    count, depth = _steps(operation, height_above)
    normal = view.world(np.array([-a, -b, 1.0]) / math.sqrt(a * a + b * b + 1.0))
    layers, above = [], None
    for number, over in _levels(count, depth, 0.0 if operation["on"] == "middle" else height_above):
        height = c + over
        point = view.world(np.array([0.0, 0.0, height + 0.01]))
        pieces = solids.cut_out(place.solid, place.blank, place.low, place.high, point, normal)
        pieces = [loops for loops in pieces if place._nearest(np.concatenate(loops[0])[:, 0].mean())]
        mills, area = milling.cut_floors(pieces, (a, b, height), above, place.blank, view, operation["through"])
        mills = [mill for mill in mills if mill.region.area > radius * radius]
        if mills or number is None:
            above = milling.unary_union([area.buffer(0.1, join_style="mitre"), _over_the_beam(a, b, view.top - height)]).buffer(-0.1, join_style="mitre")
        if mills and number is not None:
            layers.append([(mill, np.zeros(3)) for mill in mills])
    if not layers:
        raise MillingError("nothing is cut out there")
    return layers


def _foot(place, view, group):
    """The lower edges of faces that stand along the tool, joined: what its end follows while its flank mills them."""
    own = [(view.local(points), len(set(faces) & set(group))) for points, faces in place.edges if set(faces) & set(group)]
    lines = []
    for number, (line, shared) in enumerate(own):
        along = milling._lengths(line)
        if shared > 1 or np.ptp(line[:, 2]) > 0.9 * along[-1]:
            continue
        middle = np.array([np.interp(along[-1] / 2.0, along, line[:, axis]) for axis in range(3)])
        spots = np.concatenate([milling.resample(other, 2.0) for index, (other, _) in enumerate(own) if index != number] or [line])
        near = np.linalg.norm(spots[:, :2] - middle[:2], axis=1) < 2.0
        if not near.any() or middle[2] < spots[near][:, 2].min() + 1.0:
            lines.append(line)
    if not lines:
        raise MillingError("the foot of the face is not found: pick its lower edge as a contour")
    return milling.linked_lines(lines)


def _repeated(operation, mills, view):
    """Floors milled several times, each layer nearer to the part than the one before."""
    count, depth = _steps(operation, view.top - min(mill.low for mill in mills))

    def way(mill):
        if operation["step_way"] != "face":
            return view.z
        spots = np.concatenate([segment.flat for segment in mill.rings[0]])
        return view.world(milling._unit(mill.normals(spots).mean(axis=0)))

    return [[(mill, way(mill) * depth * number) for mill in mills] for number in range(count - 1, -1, -1)]


def _along_contours(operation, place, view, turn, radius, path):
    """The contours picked as `milling.Track`s, or, closed ones with another strategy, the floors in them."""
    edges = [place.find_edge(key, turn) for key in operation["edges"]]
    if None in edges:
        path.notes.append("not every edge picked is found on this joint")
    edges = [index for index in edges if index is not None]
    if not edges:
        raise MillingError("this joint does not have the edges picked" if operation["edges"] else "pick the edges to mill along")
    up, mills = np.array([0.0, 0.0, operation["above"]]), []
    for line in milling.linked_lines([place.edges[index][0] for index in edges]):
        line = view.local(line)
        if operation["strategy"] != milling.CONTOUR:
            mills.append(milling.outlined_floor(line + up, place.solid, view, radius))
            continue
        # the normal of the flattest face along it, for a tool square to the face
        beside = [index for edge in edges for index in place.edges[edge][1] if np.linalg.norm(line - view.local(place.edges[edge][0][0]), axis=1).min() < 0.05]
        normals = view.local(np.array([place.faces[index].normal for index in beside]))
        track = milling.beside(line, place.solid, view, normals[normals[:, 2].argmax()], radius, operation["beside"])
        mills.append(milling.Track(line + up, track.side, track.normal, 2.0 * radius + 4.0))
    return _repeated(operation, mills, view)


def _straight(operation, tool):
    """Whether the tool is a plain cylinder standing square to the side it comes from."""
    return operation["axis"] == "side" and not (tool.ball or tool.dovetail or tool.vee)


def _clear_of_overhangs(mill, place, view, radius):
    """The `Mill`s of a flat floor without what the part hides from a straight tool: where a wall leans over the floor, the
    tool would cut into it higher up."""
    if mill.plane is None:
        return [mill]
    a, b, c = mill.plane
    corners = view.local(np.array([(max(place.low, 0.0), 0.0, 0.0), (min(place.high, place.blank[0]), place.blank[1], place.blank[2])]))[:, :2]
    beam = milling.shapely.box(*corners.min(axis=0), *corners.max(axis=0))
    hidden = []
    for height in np.append(np.arange(math.floor(mill.low) + 1.0, view.top - 0.5, 3.0), view.top - 0.05):
        key = "free", view.name, round(float(height), 3)
        if key not in place.memory:
            pieces = solids.cut_out(place.solid, place.blank, place.low, place.high, view.world(np.array([0.0, 0.0, height])), view.z)
            rings = [[view.local(np.concatenate([curve[:-1] for curve in loop]))[:, :2] for loop in loops] for loops in pieces]
            place.memory[key] = milling.unary_union([milling.Polygon(loops[0], loops[1:]).buffer(0) for loops in rings]) if rings else milling.Polygon()
        part = beam.difference(place.memory[key])
        if math.hypot(a, b) > 1e-6:
            part = part.difference(_over_the_beam(a, b, height - c - 0.05))  # the part below the floor is not in the way
        hidden.append(part)
    left = mill.region.difference(milling.unary_union(hidden))
    if mill.region.difference(left).buffer(-0.05).is_empty:
        return [mill]
    mills = [
        found
        for found in milling.floors_in(left.buffer(-0.02, join_style="mitre").buffer(0.02, join_style="mitre"), mill.plane, place.solid, view, radius, True)
        if found.region.area > radius * radius
    ]
    if not mills:
        raise MillingError("walls lean over the face: a straight tool does not reach it from this side")
    return mills


def _through_volume(operation, place, view, cut, radius, tall=False, under=False):
    """What a BTLx cut takes out, layer by layer from the top: what can be reached straight from above, or, `under` walls
    that lean over, all of it: for a dovetail cutter, which comes in from an open end."""
    heights = np.concatenate([view.local(face.mesh[0])[:, 2] for face in cut.solid.faces])
    low, high = heights.min() + operation["above"], min(heights.max(), view.top)
    count, depth = _steps(operation, high - low)
    corners = view.local(np.array([(0.0, 0.0, 0.0), place.blank]))[:, :2]
    room = milling.shapely.box(*corners.min(axis=0), *corners.max(axis=0))
    layers, above = [], None
    for number, over in _levels(count, depth, high - low):
        height = low + over
        if height > high - 0.05:
            continue
        # a little above a level floor, as nothing is cut out on the floor itself
        pieces = solids.section(cut.solid.shape, view.world(np.array([0.0, 0.0, height + 0.02])), view.z)
        rings = [[view.local(np.concatenate([curve[:-1] for curve in loop]))[:, :2] for loop in loops] for loops in pieces]
        area = milling.unary_union([milling.Polygon(loops[0], loops[1:]).buffer(0) for loops in rings]) if rings else milling.MultiPolygon()
        area = area.intersection(room) if above is None or under else area.intersection(above)
        mills = [mill for mill in milling.floors_in(area, (0.0, 0.0, height), place.solid, view, radius, tall) if mill.region.area > radius * radius]
        if mills or number is None:
            above = area
        if mills and number is not None:
            layers.append([(mill, np.zeros(3)) for mill in mills])
    if not layers:
        raise MillingError("this BTLx cut takes nothing out where the tool comes from")
    return layers


def _over_the_beam(a, b, height):
    """Where a sloping plane, a x + b y, is over a height, that of the beam's top: nothing is in the tool's way there."""
    slope = math.hypot(a, b)
    if slope < 1e-6:
        return milling.Polygon()
    way, far = np.array([a, b]) / slope, 1e5
    aside, start = np.array([-way[1], way[0]]) * far, way * (height / slope)
    return milling.Polygon([start - aside, start + aside, start + aside + way * far, start - aside + way * far])


def _levels(count, depth, height):
    """The layers from the top, as (number, how far above the lowest): and, without a number, places above them where only
    the outline is looked at, as the tool does not get under what leans over."""
    spare = height - depth * (count - 1)
    between = int(math.ceil(spare / 12.0)) if spare > max(depth, 2.0) + 0.01 else 1
    above = [(None, depth * (count - 1) + spare * part / between) for part in range(between - 1, 0, -1)]
    if spare > 1.0:
        above.insert(0, (None, height - 0.1))  # where walls lean over most
    return above + [(number, depth * number) for number in range(count - 1, -1, -1)]


def _steps(operation, height):
    """(the number of passes above each other, how far apart), from one or both given and the height of the material."""
    count, depth = operation["steps"] or 0, operation["step_depth"] or 0.0
    if count and depth:
        return int(count), depth
    if depth:
        return max(1, int(math.ceil((height - 0.001) / depth))), depth
    if count > 1:
        return int(count), height / count
    return 1, 0.0


def _finish(path, place, view, mill, rows, tolerance):
    """Rows on a floor as runs of the tool, (tips, directions, how far into an edge it rounds) each: extended as far as no
    wall is in the way, divided, the tool's direction set, a ball nose cleared of the part, and rows joined where the tool
    need not lift."""
    operation, tool = path.operation, path.tool
    spacing = operation["spacing"] or tool.diameter / 5.0
    runs = []
    edges = _edges_to_round(place, view, mill) if operation["round"] and tool.ball else []
    for row in rows:
        points, before, after, longer = row.points, None, None, (0.0, 0.0)
        if edges and not row.closed:
            points, after = _over_edge(points, mill, edges, tool.radius, operation["round"])
            points, before = _over_edge(points[::-1], mill, edges, tool.radius, operation["round"])
            points = points[::-1]
        wanted = (operation["extend"], operation["extend"] if operation["extend_end"] is None else operation["extend_end"])
        if not row.closed and any(wanted):
            longer = tuple(more if rolled is None else 0.0 for more, rolled in zip(wanted, (before, after)))
            points = milling.extend(points, *longer)
        points = milling.resample(points, spacing)
        axes = _axes(path, place, view, mill, points, row.points)
        if operation["axis"] == "walls":
            points = _against_walls(points, axes, tool.radius - tolerance, mill)
        points, axes = view.world(points), view.world(axes)
        if any(longer):
            kept = _short_of_walls(points, axes, longer, place, tool, tolerance, operation["apart"] and operation["strategy"] == milling.CONTOUR)
            points, axes = points[kept], axes[kept]
        if operation["on"] == "cut" and operation["part"] == "volume" and not row.closed:  # ends beside what other cuts leave
            free = np.nonzero(~_blocked(points, axes, place, tool, tolerance))[0]
            if len(free) < 2:
                continue
            points, axes = points[free[0] : free[-1] + 1], axes[free[0] : free[-1] + 1]
        if operation["ball"] and tool.ball and _on_faces(operation):
            points, stuck = milling.clear_ball(points, axes, tool.radius, place.solid, operation["shank"])
            if stuck:
                path.notes.append("{} points where the ball cannot be cleared of the part".format(stuck))
        elif operation["ball"] and not tool.ball and isinstance(mill, milling.Track):
            points, stuck = milling.clear_end(points, axes, max(tool.radius - max(tolerance, 0.0) - 0.3, 0.2), place.solid, tool.diameter)
            free = np.nonzero(~stuck)[0]
            if len(free) < 2:
                raise MillingError("no room for the tool along this contour")
            if not row.closed:  # as far as it can go into a corner
                points, axes, stuck = [values[free[0] : free[-1] + 1] for values in (points, axes, stuck)]
            if stuck.any():
                path.notes.append("{} points where the tool's end cannot be cleared of the part".format(int(stuck.sum())))
        over = np.zeros(len(points))
        for rolled, end in ((before, 0), (after, -1)):
            if rolled is not None:
                rolled, depth = view.world(rolled[0][:: 1 if end else -1]), np.full(len(rolled[0]), rolled[1])
                ways = np.repeat(axes[[end]], len(rolled), axis=0)
                points, axes = [np.concatenate([a, b] if end else [b, a]) for a, b in ((points, rolled), (axes, ways))]
                over = np.concatenate([over, depth] if end else [depth, over])
        runs.append((points, axes, over))
    if not runs:
        return []
    marks = np.cumsum([0] + [len(run[0]) for run in runs])
    tips, axes, over = [np.concatenate(parts) for parts in zip(*runs)]
    tips = tips - axes * operation["deeper"]
    joined = [0]
    for mark in marks[1:-1]:
        if (
            operation["strategy"] == milling.CONTOUR
            or not operation["stay_down"]
            or not _linked(tips[mark - 1], tips[mark], axes[mark], place, tool, 0.1 + min(over[mark - 1], over[mark]))
        ):
            joined.append(mark)
    joined.append(marks[-1])
    return [(tips[a:b], axes[a:b], over[a:b]) for a, b in zip(joined[:-1], joined[1:])]


def _on_faces(operation):
    """Whether the rows lie on faces of the joint itself."""
    return operation["on"] == "faces" or operation["on"] == "cut" and operation["part"] == "faces"


def _short_of_walls(points, axes, longer, place, tool, tolerance, apart=False):
    """Which points of a row made longer at its ends to keep: up to where it would run into a wall; `apart`: only one ahead,
    as a cutter wider than the slot is always a little in the wall across. A ball nose may come a little into the part here,
    as it is cleared of it afterwards; from further in it could end up on the wall's far side."""
    along = milling._lengths(points)
    inner = np.nonzero((along >= longer[0] - 1e-6) & (along <= along[-1] - longer[1] + 1e-6))[0]
    first, last = (inner[0], inner[-1]) if len(inner) else (0, len(points) - 1)
    ways = None
    if apart:
        ways = np.gradient(points, axis=0) * np.where(np.arange(len(points)) < first, -1.0, 1.0)[:, None]
    blocked = _blocked(points, axes, place, tool, tolerance, ways)
    before, after = np.nonzero(blocked[:first])[0], np.nonzero(blocked[last + 1 :])[0]
    return slice(before[-1] + 1 if len(before) else 0, last + 1 + after[0] if len(after) else len(points))


def _blocked(points, axes, place, tool, tolerance, ways=None):
    """Where the end of the tool is in the part, or any of a straight one; with `ways`, on the side it goes to only."""
    solid = place.solid
    if tool.ball:
        centers = points + axes * tool.radius
        return solid.inside(centers) | (solid.closest(centers, tool.radius)[1] < (1.0 - WALL_REACH) * tool.radius)
    x = np.cross(axes, [1.0, 0.0, 0.0]) if ways is None else ways - axes * np.einsum("ij,ij->i", ways, axes)[:, None]
    short = np.linalg.norm(x, axis=1) < 0.1
    x[short] = np.cross(axes[short], [0.0, 1.0, 0.0])
    x /= np.linalg.norm(x, axis=1)[:, None]
    y, size = np.cross(axes, x), max(tool.radius - tolerance - 0.3, 0.0)
    turns = np.array(range(8) if ways is None else (-1, 0, 1)) * math.pi / 4.0
    heights = [0.2] + ([] if tool.dovetail or tool.vee else [height for height, _ in _rings(points, axes, tool, place.blank)[1:]])
    rim = np.concatenate([points + axes * height + (x * math.cos(turn) + y * math.sin(turn)) * size for height in heights for turn in turns])
    return place.inside(rim).reshape(-1, len(points)).any(axis=0)


def _edges_to_round(place, view, mill):
    """The flat faces that rows on a curved floor may end at, looking up: (a point, the normal, the mesh's points)."""
    found = []
    for face in place.faces:
        if face.plane and face.normal[2] > 0.5 and face.area > 100.0:
            found.append((view.local(face.center), view.local(face.normal), view.local(face.mesh[0])))
    return found


def _over_edge(points, mill, edges, ball, radius):
    """A row whose end is at the edge of the floor of a male part, stopped short of it and gone on over the edge so that
    the edge is rounded: the corner of the female part it goes into is as round as the ball that milled it. Gives the row
    and, or None, (the tips over the edge, how far the tool goes into it), in the view's coordinates."""
    end = points[-1]
    for spot, normal, corners in edges:
        if abs(np.dot(end - spot, normal)) > 1.0 or not (corners.min(axis=0) - 1.0 <= end).all() or not (end <= corners.max(axis=0) + 1.0).all():
            continue
        along = milling._lengths(points)
        places = np.linspace(max(along[-1] - 3.0 * radius, 0.0), along[-1], 121)
        on = np.stack([np.interp(places, along, points[:, axis]) for axis in range(3)], axis=1)
        out = mill.normals(on)
        middles = on - out * radius
        depth = (middles - spot).dot(normal) + radius  # 0 where the rounding just touches the face
        near = np.nonzero(depth >= 0.0)[0]
        if not len(near) or near[0] == 0:
            return points, None
        at = near[0]
        first, last = out[at], normal
        sharpest = max(-0.5, min(1.0, float(min(np.dot(first, normal), np.dot(out[-1], normal)))))
        into = radius * (1.0 / math.cos(0.5 * math.acos(sharpest)) - 1.0)
        if last[2] < 0.0:  # turned away from the tool: only as far as it reaches
            last = milling._unit(last - np.array([0.0, 0.0, last[2]]))
        angle = math.acos(max(-1.0, min(1.0, float(np.dot(first, last)))))
        if angle < math.radians(5.0):
            return points, None
        count = max(2, int(math.ceil(math.degrees(angle) / 6.0)))
        turns = np.linspace(0.0, 1.0, count + 1)[:, None]
        ways = (np.sin((1.0 - turns) * angle) * first + np.sin(turns * angle) * last) / math.sin(angle)
        rolled = middles[at] + ways * (radius + ball) - np.array([0.0, 0.0, ball])
        kept = np.concatenate([points[along < places[at] - 1e-6], on[[at]]])
        return kept, (rolled, into)
    return points, None


def _axes(path, place, view, mill, points, bare):
    """The tool's direction at each point, in the view's coordinates."""
    operation = path.operation
    axes = np.repeat([[0.0, 0.0, 1.0]], len(points), axis=0)
    if operation["axis"] == "face":
        axes = mill.normals(points)
    elif operation["axis"] == "walls":
        axes = _along_walls(place, view, points, bare)
    if operation["lean"]:
        # the floor is on the left of a row that follows a wall
        chord = bare[-1][:2] - bare[0][:2]
        inwards = np.array([-chord[1], chord[0], 0.0]) / max(np.linalg.norm(chord), 1e-9)
        middle = bare[len(bare) // 2][:2]
        if not mill.region.buffer(0.01).contains(milling.Point(middle + inwards[:2] * 2.0)):
            inwards = -inwards
        if view.name != "top":  # level, so that the tool stays above the table
            inwards = np.array([math.copysign(1.0, inwards[0]), 0.0, 0.0])
        about = np.cross([0.0, 0.0, 1.0], inwards)
        axes = milling.turned(axes, about, operation["lean"])
    return axes


def _along_walls(place, view, points, bare):
    """Along the walls beside each point: the straight lines of curved ones, the way up flat ones; beyond the walls as at
    their ends."""
    from scipy.spatial import cKDTree

    spots = milling.resample(bare, 3.0)
    near, _, owners = place.solid.closest(view.world(spots + [0.0, 0.0, 2.0]))
    ways = []
    for number, (spot, owner) in enumerate(zip(near, owners)):
        face = place.solid.faces[owner]
        if face.plane:
            along = spots[min(number + 1, len(spots) - 1)] - spots[max(number - 1, 0)]
            normal = view.local(face.normal)
            way = np.cross(normal, along) if abs(normal[2]) < 0.7 else np.array([0.0, 0.0, 1.0])
            way = way / max(np.linalg.norm(way), 1e-9)
        else:
            way = face.ruling(spot)
            way = view.local(way) if way is not None else np.array([0.0, 0.0, 1.0])
        way = way if way[2] >= 0 else -way
        ways.append(way if way[2] > 0.3 else np.array([0.0, 0.0, 1.0]))
    ways = np.array(ways)
    ways = ways[cKDTree(spots).query(points)[1]]
    if len(ways) > 4:  # turned evenly from one wall to the next
        padded = np.concatenate([ways[:1], ways[:1], ways, ways[-1:], ways[-1:]])
        ways = sum(padded[shift : shift + len(ways)] for shift in range(5)) / 5.0
    return ways / np.linalg.norm(ways, axis=1)[:, None]


def _against_walls(points, axes, radius, mill):
    """Tips moved so that the flank of a leaning tool touches the wall where that of an upright one did, at its foot."""
    ways = np.gradient(points[:, :2], axis=0)
    inwards = np.column_stack([-ways[:, 1], ways[:, 0], np.zeros(len(ways))])
    inwards /= np.maximum(np.linalg.norm(inwards, axis=1), 1e-9)[:, None]
    middle = len(points) // 2
    test = points[middle, :2] + inwards[middle, :2] * 1.0
    if not mill.region.buffer(0.01).contains(milling.Point(test)):  # the walls are on the right of a row turned over
        inwards = -inwards
    out = inwards - axes * np.einsum("ij,ij->i", inwards, axes)[:, None]
    return points + (out / np.maximum(np.linalg.norm(out, axis=1), 1e-9)[:, None] - inwards) * radius


def _linked(end, start, axis, place, tool, slack):
    """Whether the tool may go straight from the end of a row to the start of the next one, staying down."""
    distance = np.linalg.norm(start - end)
    if distance > LINK * tool.diameter:
        return False
    middle = end + (start - end) * np.linspace(0.0, 1.0, max(3, int(distance / 2.0)))[:, None]
    if tool.ball:
        centers = middle + axis * tool.radius
        return not place.solid.inside(centers).any() and place.solid.closest(centers)[1].min() > tool.radius - slack
    x = np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0])
    x /= np.linalg.norm(x)
    y, size = np.cross(axis, x), max(tool.radius - 0.2, 0.0)
    rim = np.array([[0.0, 0.0, 0.0]] + [(x * math.cos(turn) + y * math.sin(turn)) * size for turn in np.arange(24) * math.pi / 12.0])
    heights = [0.2] + ([] if tool.dovetail or tool.vee else [height for height, _ in _rings(middle, np.repeat([axis], len(middle), axis=0), tool, place.blank)[1:]])
    return not any(place.inside((middle[:, None] + (axis * height)[..., None, :] + rim).reshape(-1, 3)).any() for height in heights)


def _in_and_out(tips, axes, over, view, operation, place, tool):
    """A pass with its way in from the retract plane and out to it: along the tool, after the lead in, before the lead out."""
    height = view.top + operation["retract"]

    def out(tip, axis):
        rise = max(height - np.dot(tip, view.z), 1.0) / max(np.dot(axis, view.z), 0.2)
        return tip + axis * rise

    before = _lead(tips, axes[0], operation, "entry", place, tool)
    after = _lead(tips[::-1], axes[-1], operation, "exit", place, tool)[::-1]
    points = np.concatenate([before, tips, after])
    ways = np.concatenate([np.repeat(axes[:1], len(before), axis=0), axes, np.repeat(axes[-1:], len(after), axis=0)])
    points = np.concatenate([[out(points[0], ways[0])], points, [out(points[-1], ways[-1])]])
    ways = np.concatenate([ways[:1], ways, ways[-1:]])
    over = np.concatenate([np.zeros(len(before) + 1), over, np.zeros(len(after) + 1)])
    travel = np.zeros(len(points), dtype=bool)
    travel[[0, -1]] = True
    return Pass(points, ways, travel, over, (len(before), len(after)))


def _lead(tips, axis, operation, which, place, tool):
    """The points of the way to the start of a pass, but for the start itself: down a "spiral", down a "ramp" back along the
    pass, on a "line" straight on from it, from the "side", or on an "arc" that ends in the pass's own direction."""
    kind = operation[which]
    if kind == "straight":
        return np.zeros((0, 3))
    length, radius, pitch, other = [operation[which + "_" + name] for name in ("length", "radius", "pitch", "other")]
    start = tips[0]
    along = milling._lengths(tips)
    ahead = tips[min(int(np.searchsorted(along, 0.5)), len(tips) - 1)] - start
    way = ahead - axis * np.dot(ahead, axis)
    if np.linalg.norm(way) < 1e-6:
        way = np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0])
    way = milling._unit(way)
    if kind == "spiral":
        return milling.helix(start, axis, way, max(length, 0.1), max(radius, 0.1), max(pitch, 0.1), other)
    if kind == "line":
        return np.array([start - way * length])
    if kind == "ramp":  # over the pass's own first piece, there and back until it is long enough
        reach = min(length, along[-1])
        spots = np.unique(np.concatenate([along[along < reach], [0.0, reach]]))
        line = np.stack([np.interp(spots, along, tips[:, column]) for column in range(3)], axis=1)
        return (line + axis * (pitch * spots / max(reach, 1e-9))[:, None])[:0:-1]
    side = np.cross(axis, way)
    if which == "exit":  # walked backwards, so that left stays left
        side = -side
    hits = []
    for sign in (1.0, -1.0):  # from the side where there is less of the part
        reach = (length if kind == "side" else radius) + tool.radius
        spots = start + side * sign * np.linspace(0.3, 1.0, 6)[:, None] * reach + axis * 0.5
        hits.append(int(place.solid.inside(spots).sum()))
    side = side * (-1.0 if (hits[1] < hits[0]) != bool(other) else 1.0)
    if kind == "side":
        return np.array([start + side * length])
    turns = np.linspace(math.pi / 2.0, 0.0, 10)[:-1, None]
    return start + side * radius - side * radius * np.cos(turns) - way * radius * np.sin(turns)


# ----------------------------------------------------------------------------------------------------------------------
# starting recipes: the programs of three test pieces with a dovetail, a tapered dovetail and an inner profile
# ----------------------------------------------------------------------------------------------------------------------


def starting(place, role):
    """The operations to start with, told from the joint's faces: roughing down to the floor with 403, then the walls,
    curved faces and sharp corners."""
    faces, keys = place.faces, place.keys
    male = role == "male"
    found = []

    def add(chosen, **operation):
        operation["faces"] = [keys[i] for i in chosen]
        found.append(operation)

    def add_sides(choose, **operation):
        """Once for the front and the back if they are alike, else once for each."""
        front, back = choose(-1.0), choose(1.0)
        alike = len(front) == len(back) and all(place.find(keys[i], (1, -1)) in back for i in front)
        if front:
            add(front, side="front", both=alike, **operation)
        if back and not alike:
            add(back, side="back", **operation)

    def across(low, high, curved=None, area=300.0):
        """Chooses the faces looking to a side of the beam, by how squarely they do."""
        return lambda way: [i for i, face in enumerate(faces) if low < face.normal[1] * way <= high and (curved is None or curved != face.plane) and face.area > area]

    def cornered(way):
        """The curved faces that end at a cheek on one side only: a sharp corner a round tool leaves full. One between
        two cheeks is a neck, whose corners the other beam has rounded."""
        groups = place.groups(across(0.3, 1.0, curved=True, area=100.0)(way))
        return [i for group in groups if sum(_cheeks(place, group)) == 1 for i in group]

    up = sorted([i for i, face in enumerate(faces) if face.plane and face.normal[2] > 0.7 and face.area > 100.0], key=lambda i: -faces[i].area)
    upright = [i for i, face in enumerate(faces) if abs(face.normal[2]) < 0.6 and abs(face.normal[1]) < 0.3 and face.area > 200.0]
    flat = bool(up) and faces[up[0]].normal[2] > 0.9999
    walled = [i for i, _ in place.neighbours(up[0]) if faces[i].plane and 0.1 < faces[i].normal[2] < 0.7] if flat else []
    if up and male and flat:
        add(up[:1], tool=403, strategy=milling.PARALLEL_Y, on="level", through=True, side="top", stepover=10.0, step_depth=15.0, extend=30.0)
        if walled:
            add(up[:1], tool=403, strategy=milling.CONTOUR, on="faces", side="top", axis="walls", extend=10.0)
    elif up and male:
        add(up[:1], tool=403, strategy=milling.PARALLEL_Y, on="plane", side="top", axis="face", stepover=10.0, step_depth=25.0, extend=30.0)
    elif up:
        add(up[:1], tool=403, strategy=milling.TWEEN, on="level", above=0.0 if flat else 1.0, through=True, side="top", stepover=round(20.0 / 3.0, 3), step_depth=15.0)
    if male:
        for index in up[1:]:
            add([index], tool=403, strategy=milling.PARALLEL_Y, on="faces", side="top", axis="face", stepover=10.0, extend=30.0)
        add_sides(across(0.3, 1.0, curved=True, area=100.0), tool=390, strategy=milling.PARALLEL_Y, on="faces", stepover=4.0, round=8.0, extend=24.0, spacing=2.0)
        for lean in (36.0, 30.0):  # the tip on the corner itself
            add_sides(cornered, tool=301, strategy=milling.CONTOUR, on="faces", lean=lean, tolerance=0.5, extend=15.0, spacing=2.5)
    else:
        if upright:
            add([], tool=390, strategy=milling.CONTOUR, on="middle", side="front", both=True, tolerance=0.5, extend=8.0, deeper=8.0, spacing=round(16.0 / 6.0, 3), axis="walls")
        backs = across(0.98, 1.0, curved=False)
        dovetail = _undercut(place, backs(-1.0) + backs(1.0))
        add_sides(
            backs,
            tool=502 if dovetail else 390,
            strategy=milling.CONTOUR,
            on="faces",
            tolerance=0.5,
            apart=dovetail,
            extend=60.0 if dovetail else 0.0,
            spacing=10.0 if dovetail else 3.0,
        )
        slopes = across(0.5, 0.98, curved=False)
        add_sides(slopes, tool=403, strategy=milling.TWEEN, on="faces", axis="face", stepover=5.0, spacing=round(20.0 / 6.0, 3), tolerance=-2.0)
        add_sides(slopes, tool=301, strategy=milling.CONTOUR, on="faces", lean=30.0, tolerance=1.0, extend=15.0, spacing=2.5)
    if not found:
        for index in sorted(up, key=lambda i: -faces[i].center[2]):
            add([index], tool=403, strategy=milling.PARALLEL_X, on="plane", side="top", stepover=10.0, step_depth=15.0)
    return found


def suggested(place, target):
    """The operation to start with for what was picked: `faces`, `edges` or a `cut` (indices of the place). The side it is
    best reached from, a ball nose for what is curved, along the contour for a contour."""
    if target.get("cut") is not None:
        return _for_cut(place, place.cuts[target["cut"]])
    if target.get("edges"):
        beside = [place.faces[face] for edge in target["edges"] for face in place.edges[edge][1]]
        side = _best_side([face for face in beside])
        spots = np.concatenate([place.edges[edge][0] for edge in target["edges"]])
        flat = np.ptp(spots.dot(milling.View(side, place.blank).z)) > 0.9 * np.linalg.norm(np.ptp(spots, axis=0))
        if flat:  # it stands along the tool: from another side
            side = next(name for name in ("top", "front") if name != side)
        return {"on": "contour", "edges": [place.edge_keys[edge] for edge in target["edges"]], "tool": 403, "strategy": milling.CONTOUR, "side": side}
    faces = [place.faces[index] for index in target["faces"]]
    side = _best_side(faces)
    if all(abs(face.normal.dot(milling.View(side, place.blank).z)) < STEEP for face in faces):  # walls, whichever way they are looked at
        return {"on": "faces", "faces": [place.keys[index] for index in target["faces"]], "tool": 403, "strategy": milling.CONTOUR, "side": side, "axis": "walls"}
    curved = any(not face.plane for face in faces)
    found = {"on": "faces", "faces": [place.keys[index] for index in target["faces"]], "tool": 390 if curved else 403, "strategy": milling.PARALLEL_Y, "side": side}
    found["stepover"] = 4.0 if curved else 10.0
    if not curved and min(abs(face.normal.dot(milling.View(side, place.blank).z)) for face in faces) < 0.999:
        found["axis"] = "face"
    return found


def _best_side(faces):
    """The side of the beam that sees the most of faces: the top, the front or the back; the top for upright walls."""
    seen = {"top": 1e-3, "front": 0.0, "back": 0.0}
    for face in faces:
        _, normals, triangles = face.mesh
        for side, way in (("top", (0, 0, 1)), ("front", (0, -1, 0)), ("back", (0, 1, 0))):
            seen[side] += face.area * float(np.clip(normals[triangles].mean(axis=1).dot(way), 0.0, 1.0).mean())
    total = sum(face.area for face in faces)
    best = max(seen, key=seen.get)
    return best if seen[best] > STEEP * total else "top"


def _for_cut(place, cut):
    """What a BTLx processing asks for: a surface milled in rows, a contour followed through the beam, a pocket or a lap
    cleared layer by layer."""
    side = cut.side
    if side not in ("top", "front", "back"):  # written on a side that is not reached now: from one it goes through to
        out = {"top": cut.box[1][2] > place.blank[2] - 0.1, "front": cut.box[0][1] < 0.1, "back": cut.box[1][1] > place.blank[1] - 0.1}
        side = next((name for name in ("top", "front", "back") if out[name]), "top")
    found = {"on": "cut", "cut": cut.key, "tool": 403, "side": side, "strategy": milling.PARALLEL_X, "part": "volume", "stepover": 10.0, "step_depth": 15.0}
    if cut.kind == "FreeSurface":
        if cut.faces:
            found["side"] = _best_side([place.faces[face] for face in cut.faces])
        found.update(part="faces", tool=390, strategy=milling.PARALLEL_Y, stepover=4.0, step_depth=None, spacing=2.0)
    elif cut.kind == "FreeContour":
        found.update(strategy=milling.CONTOUR, tool=403, stepover=None)
    return found


def from_btlx(place, tools=None):
    """One operation for each BTLx processing of the joint, the roughing first (`_wait`), else in their order."""
    return [_for_cut(place, cut) for cut in sorted(place.cuts, key=lambda cut: _wait(place, cut))]


def _wait(place, cut):
    """How long a BTLx cut has to wait: volumes come first, the more their walls lean over [degrees] the later, as a
    dovetail cutter needs the slot cleared; surfaces are finished at the end."""
    if cut.kind == "FreeSurface":
        return 90
    return int(round(math.degrees(math.asin(min(1.0, max([0.0] + [-float(place.faces[face].normal[2]) for face in cut.faces]))))))


def clears(tool, operation):
    """Whether a toolpath takes the wood out layer by layer, or could, rather than following a surface."""
    return tool.kind in ("Flat", "Ball nose") and not (_of(operation, "on") == "cut" and _of(operation, "part") != "volume")


def into_full_wood(operation, before):
    """Whether a dovetail cutter, which cannot go down into the wood, has to cut what no tool has cleared `before`, as
    (tool, operation). A BTLx cut has to be cleared itself, as the one beside it leaves its wood; a toolpath on faces
    clears the joint."""
    cleared = [other for tool, other in before if clears(tool, other)]
    if _of(operation, "on") != "cut":
        return not cleared
    return not any(_of(other, "on") != "cut" or _of(other, "cut") == _of(operation, "cut") for other in cleared)


def roughing_first(operations, tools):
    """The operations with the roughing first (those of the widest tool that clears, also on the BTLx cuts a dovetail
    cutter finishes), if a dovetail cutter goes into the full wood now; None if there is nothing to suggest."""
    on = [(tools[operation["tool"]], operation) for operation in operations if _of(operation, "active") and operation.get("tool") in tools]
    full = [operation for number, (tool, operation) in enumerate(on) if tool.dovetail and into_full_wood(operation, on[:number])]
    clearing = [(tool, operation) for tool, operation in on if clears(tool, operation)]
    if not full or not clearing:
        return None
    widest = max(tool.diameter for tool, _ in clearing)
    first = [(tool, operation) for tool, operation in clearing if tool.diameter == widest]
    rest = [operation for operation in operations if not any(operation is other for _, other in first)]
    for operation in full:
        if into_full_wood(operation, first):
            first.append((first[0][0], dict(first[0][1], cut=_of(operation, "cut"))))
    return [operation for _, operation in first] + rest


def _of(operation, name):
    return operation.get(name, OPERATION[name])


def _undercut(place, backs):
    """Whether a wall around faces seen from the side leans over them, so that only a dovetail cutter gets under it."""
    for index in backs:
        for other, point in place.neighbours(index):
            face = place.faces[other]
            if other not in backs and abs(face.normal[0]) > 0.5 and np.dot(face.normal, place.faces[index].normal) < -0.1:
                return True
    return False


def _cheeks(place, group):
    """Whether the wood stands up beside faces seen from the front or the back, at their low x and at their high x."""
    boxes = np.array([place.faces[index].box for index in group])
    spots = np.concatenate([place.faces[index].mesh[0] for index in group])
    way = math.copysign(1.0, place.faces[group[0]].normal[1])
    found = []
    for end, out in ((boxes[:, 0, 0].min(), -3.0), (boxes[:, 1, 0].max(), 3.0)):
        spot = spots[np.abs(spots[:, 0] - end) < 0.5].mean(axis=0)
        found.append(bool(place.solid.inside([[end + out, spot[1] + way * 4.0, spot[2]]])[0]))
    return found


# ----------------------------------------------------------------------------------------------------------------------
# toolpaths.json
# ----------------------------------------------------------------------------------------------------------------------


def path_of(folder):
    return os.path.join(folder, "toolpaths.json")


def read(folder):
    """The plans kept for the beams of a folder; empty ones if there are none yet."""
    path = path_of(folder)
    if not os.path.isfile(path):
        return {"schema": SCHEMA, "kinds": {}, "joints": {}}
    with open(path, encoding="utf-8") as stream:
        data = json.load(stream)
    if data.get("schema") != SCHEMA:
        raise ValueError("{} holds {}, not {}".format(path, data.get("schema") or "no schema", SCHEMA))
    return data


def replace(source, target, waits=(0.1, 0.3, 1.0)):
    """os.replace, tried again after some waits [s]: the file may be locked for a moment, by a program that syncs the folder for one."""
    for wait in waits:
        try:
            return os.replace(source, target)
        except PermissionError:
            time.sleep(wait)
    os.replace(source, target)


def write(folder, data, waits=(0.02, 0.05)):
    path, new = path_of(folder), path_of(folder) + ".new"
    with open(new, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, indent=1)
    replace(new, path, waits)
