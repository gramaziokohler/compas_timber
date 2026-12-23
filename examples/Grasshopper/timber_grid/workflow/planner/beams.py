"""The beams Grasshopper sent to the toolpath planner (beams.json, written by gh/gh_planner.py), and how each one lies
on the machine.

The machine's coordinates are those of the .hop programs: x along the beam from the start of its blank, y across it, z up
from its underside. Which side is up is counted as BTLx counts the reference sides, 1 to 4, and as easyhops does
(`HOPSJob.from_element`, RSI, from 0): with side n up, x and y are those of its processings.

"""

import json
import os
import re

from compas.data import json_loads
from compas.geometry import Frame
from compas.geometry import Transformation

from compas_timber.elements import Beam

SCHEMA = "toolpath_beams/1"
SIDES = (1, 2, 3, 4)
LONGEST = 5000.0  # the longest beam the machine takes [mm]: change it to yours


def path_of(folder):
    return os.path.join(folder, "beams.json")


def step_of(folder, shape):
    return os.path.join(folder, "beams", shape + ".stp")


def _in_order(tag):
    """Sorts tags as people count: C2 before C10."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.findall(r"\d+|\D+", tag)]


def read(path):
    """The beams sent: `beams` by tag, `shapes` (what beams cut alike share), `sent` and `source`. Raises ValueError for
    another kind of file."""
    with open(path, encoding="utf-8") as stream:
        data = json.load(stream)
    if data.get("schema") != SCHEMA:
        raise ValueError("holds {}, not {}".format(data.get("schema") or "no schema", SCHEMA))
    beams = dict((beam["tag"], beam) for beam in sorted(data["beams"], key=lambda beam: _in_order(beam["tag"])))
    return {"beams": beams, "shapes": data["shapes"], "sent": data.get("sent"), "source": data.get("source"), "design": data.get("design")}


def alike(data, tag):
    """The tags of the beams cut like this one, itself included."""
    shape = data["beams"][tag]["shape"]
    return [name for name, beam in data["beams"].items() if beam["shape"] == shape]


def timber_beam(shape):
    """The beam of COMPAS Timber with this shape, in its own coordinates, with its processings, in the order of the
    shape's `cuts`."""
    beam = Beam(Frame.worldXY(), shape["length"], shape["width"], shape["height"])
    start, end = shape["extension"]
    if start or end:
        beam.add_blank_extension(start, end)
    beam.add_features([json_loads(json.dumps(cut["processing"])) for cut in shape["cuts"]])
    return beam


def size(beam, side):
    """DX, DY and DZ of the program with this side up."""
    across, depth = beam.get_dimensions_relative_to_side(side - 1)
    return beam.blank_length, across, depth


def lying(beam, side):
    """The transformation from the beam's own coordinates to the machine's, with this side up."""
    frame = beam.ref_sides[side - 1]
    depth = size(beam, side)[2]
    return Transformation.from_frame_to_frame(Frame(frame.point - frame.normal * depth, frame.xaxis, frame.yaxis), Frame.worldXY())


def opens(entry, shape):
    """What a beam has to be turned for: for each joint, and each cut of its own, the sides it can be milled from
    above on."""
    needs = [joint["open"] for joint in entry["joints"]]
    needs += [[cut["processing"]["data"]["ref_side_index"] + 1] for cut in shape["cuts"] if cut["joint"] is None]
    return [[side for side in sides if side in SIDES] for sides in needs]


def positions(entry, shape):
    """The sides to be up, one after the other, so that every joint is open upwards once: as few as that takes, first
    the one with the most joints."""
    left = [sides for sides in opens(entry, shape) if sides]
    found = []
    while left:
        best = max(SIDES, key=lambda side: (sum(side in sides for sides in left), -side))
        found.append(best)
        left = [sides for sides in left if best not in sides]
    return found or [3]


def programs(tag, sides):
    """The names of a beam's programs, one per position: X04A, X04B, or just X04 for a beam which lies once."""
    if len(sides) < 2:
        return [tag for _ in sides]
    return [tag + chr(ord("A") + index) for index in range(len(sides))]
