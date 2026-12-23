"""Beams from centerlines, as COMPAS Timber's `Beam.from_centerline` makes them, in plain Python. A beam's frame
starts at the centerline's start, its x axis along the centerline, its y axis -(x cross z), where z is the z vector given
or, by default, world Z (world X for a vertical beam); the beam's box runs from 0 to its length along x, its width across y
and its height across z, both centred on the centerline.

"""

import math
import re

from . import vectors

ANGULAR = 1e-6  # COMPAS's TOL.angular: a z vector within this angle of the centerline is parallel to it
LETTERS = {"column": "C", "x": "X", "y": "Y", "lock": "L"}
STRAIGHT = 1e-6  # a centerline this close to an axis runs along it
TAG = re.compile(r"^[A-Za-z]+\d+$")  # a category which is a tag, as C01


def default_z_vector(x_vector):
    """COMPAS Timber's z vector for a centerline given none: world Z, or world X for a vertical one."""
    angle = math.acos(max(-1.0, min(1.0, vectors.dot(vectors.unit(x_vector), (0.0, 0.0, 1.0)))))
    if angle < ANGULAR or angle > math.pi - ANGULAR:
        return (1.0, 0.0, 0.0)
    return (0.0, 0.0, 1.0)


def frame(start, end, z_vector=None):
    """The frame of the beam along `start` -> `end`: (origin, x axis, y axis, z axis), unit axes.

    Raises
    ------
    ValueError
        For a centerline of no length, or a z vector along it, as `Beam.from_centerline` does.

    """
    x_vector = vectors.sub(end, start)
    if vectors.length(x_vector) < 1e-9:
        raise ValueError("The given centerline has zero length. Check your endpoints.")
    z_vector = tuple(z_vector) if z_vector is not None and vectors.length(z_vector) > 1e-12 else default_z_vector(x_vector)
    y_vector = vectors.scale(vectors.cross(x_vector, z_vector), -1.0)
    if vectors.length(y_vector) < 1e-9:
        raise ValueError("The given z_vector seems to be parallel to the given centerline.")
    x_axis = vectors.unit(x_vector)
    y_axis = vectors.unit(y_vector)
    return tuple(start), x_axis, y_axis, vectors.cross(x_axis, y_axis)


def type_of(category, start, end):
    """A beam's type, which gives its tag's letter: the category given (a tag such as "X01" counts as its letters),
    else by its direction: "column" (vertical), "x" or "y" (along world X or Y), or "beam"."""
    if category:
        letters = re.sub(r"\d+$", "", str(category).strip())
        if letters:
            return letters.lower()
    direction = vectors.unit(vectors.sub(end, start))
    for name, axis in (("column", 2), ("x", 0), ("y", 1)):
        if abs(abs(direction[axis]) - 1.0) < STRAIGHT:
            return name
    return "beam"


def member(start, end, width, height, z_vector=None, category=None):
    """A beam as data, without its tag: `type`, `start`, `end`, `width`, `height`, `z_vector` (the
    frame's z axis), and `name`, the category if it is a tag (as C01)."""
    _, _, _, z_axis = frame(start, end, z_vector)
    name = str(category).strip() if category is not None and TAG.match(str(category).strip()) else None
    return {
        "name": name,
        "type": type_of(category, start, end),
        "start": vectors.rounded(list(start)),
        "end": vectors.rounded(list(end)),
        "width": float(width),
        "height": float(height),
        "z_vector": vectors.rounded(list(z_axis)),
    }


def letter(kind):
    """The letter of a type's tags."""
    return LETTERS.get(kind, kind[:1].upper())


def tag_in_order(members):
    """Tags the members by type letter and number in the order they come: C01, C02, X01, ... Returns the tags."""
    groups = {}
    for member in members:
        groups.setdefault(letter(member["type"]), []).append(member)
    for name, group in groups.items():
        digits = max(2, len(str(len(group))))
        for number, member in enumerate(group, 1):
            member["tag"] = "{}{:0{}d}".format(name, number, digits)
    return [member["tag"] for member in members]


def position(beam):
    """Beams of a letter are numbered by their lowest end: by Z, then Y, then X."""
    low = min(beam["start"], beam["end"], key=lambda point: (point[2], point[1], point[0]))
    return (round(low[2], 6), round(low[1], 6), round(low[0], 6))


def tag(beams):
    """Tags the beams: by their `name`s if every beam has one and no two the same (the categories were tags, as the
    voxel grid's), else by their type's letter (C for columns, X and Y for beams
    along those axes, B for others, or the category's) and a number, by position. Sets `tag` on each; returns the tags
    in the order the beams come."""
    names = [beam.get("name") for beam in beams]
    if all(names) and len(set(names)) == len(names):
        for beam in beams:
            beam["tag"] = beam["name"]
        return names
    groups = {}
    for beam in beams:
        groups.setdefault(letter(beam["type"]), []).append(beam)
    for name, group in groups.items():
        digits = max(2, len(str(len(group))))
        for number, beam in enumerate(sorted(group, key=position), 1):
            beam["tag"] = "{}{:0{}d}".format(name, number, digits)
    return [beam["tag"] for beam in beams]
