"""Vectors as tuples of three floats."""

import math


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a, factor):
    return (a[0] * factor, a[1] * factor, a[2] * factor)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def length(a):
    return math.sqrt(dot(a, a))


def unit(a):
    size = length(a)
    if size == 0.0:
        raise ValueError("A vector of length 0 has no direction.")
    return scale(a, 1.0 / size)


def rounded(a, digits=6):
    """A list of the coordinates rounded, without -0.0, for writing to a file."""
    return [round(value, digits) + 0.0 for value in a]


def frame(start, end, z_vector):
    """The directions of a member's centerline (x), width (y) and height (z), as in compas_timber's `Beam`: the height
    along `z_vector`, made square to the centerline."""
    x = unit(sub(end, start))
    z = unit(sub(z_vector, scale(x, dot(z_vector, x))))
    return x, cross(z, x), z


def extent(member, direction):
    """How far a member's cross section reaches along a direction square to its centerline."""
    _, y, z = frame(member["start"], member["end"], member["z_vector"])
    return abs(dot(direction, y)) * member["width"] + abs(dot(direction, z)) * member["height"]


def box(member):
    """The lowest and highest corner of the box around a member."""
    _, y, z = frame(member["start"], member["end"], member["z_vector"])
    corners = []
    for point in (member["start"], member["end"]):
        for sy in (-0.5, 0.5):
            for sz in (-0.5, 0.5):
                corners.append(add(point, add(scale(y, sy * member["width"]), scale(z, sz * member["height"]))))
    return tuple(min(corner[i] for corner in corners) for i in range(3)), tuple(max(corner[i] for corner in corners) for i in range(3))
