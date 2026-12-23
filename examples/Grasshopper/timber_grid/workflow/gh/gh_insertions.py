"""How each beam goes in: the way its joints with the beams placed before it let it, by the insertion rules of the joint
explorer (compas_timber's examples/model/joint_insertion.py), whose "Explode" plays a joint's assembly backwards."""

import math
import os
import sys

import gh_launch
from compas.geometry import Vector
from timber_grids import vectors

EXAMPLES = os.path.join(gh_launch.COMPAS_TIMBER, "examples", "model")
SAME = 0.999  # two directions this aligned are one


def rules():
    if EXAMPLES not in sys.path:
        sys.path.insert(0, EXAMPLES)
    import joint_insertion

    return joint_insertion


def _span(axis, points):
    """The axis line, from where the first of `points` falls on it to where the last does (the joint's beams' ends):
    the joints give a short one."""
    start, direction = list(axis.start), vectors.unit(vectors.sub(list(axis.end), list(axis.start)))
    along = [vectors.dot(vectors.sub(list(point), start), direction) for point in points]
    low, high = min(along), max(along)
    if high - low < 1.0:
        low, high = -100.0, 100.0
    return vectors.add(start, vectors.scale(direction, low)), vectors.add(start, vectors.scale(direction, high))


def _motion(motion, inverted=False, ends=()):
    """A motion out of a joint as data: {"slide": direction} or {"swing": {"start", "end", "radius",
    "angle"}} (turned by the right-hand rule about start -> end, which span `ends`); `inverted`, the other beam's
    motion relative to it."""
    module = rules()
    if isinstance(motion, module.Swing):
        start, end = _span(motion.axis, ends)
        if inverted:
            start, end = end, start
        return {"swing": {"start": vectors.rounded(start), "end": vectors.rounded(end), "radius": round(motion.radius, 6), "angle": round(math.degrees(motion.max_angle), 6)}}
    direction = motion.direction if isinstance(motion, module.Slide) else module.unit(Vector(*motion))
    if inverted:
        direction = direction * -1.0
    return {"slide": vectors.rounded(list(direction))}


def _same(first, second):
    if "slide" in first and "slide" in second:
        return vectors.dot(first["slide"], second["slide"]) > SAME
    if "swing" in first and "swing" in second:
        a, b = first["swing"], second["swing"]
        da, db = vectors.unit(vectors.sub(a["end"], a["start"])), vectors.unit(vectors.sub(b["end"], b["start"]))
        apart = vectors.sub(b["start"], a["start"])
        off = vectors.length(vectors.sub(apart, vectors.scale(da, vectors.dot(apart, da))))
        return vectors.dot(da, db) > SAME and off < 1.0
    return False


def _away(instance, point):
    """The direction along each beam of a joint which points away from it (some insertion rules need it)."""
    away = {}
    for beam in instance.elements:
        direction = beam.centerline.direction
        middle = beam.centerline.midpoint
        sense = sum((m - p) * d for m, p, d in zip(middle, point, direction))
        away[beam] = direction if sense >= 0 else direction * -1.0
    return away


def insertions(order, joints, beams, instances):
    """The `insertion` of each beam, by tag (None for one placed against no other),
    and the checks: where a beam's joints with the beams before it would move it differently. A joint moves the beam
    as the explorer's rule for it moves it out, backwards; one whose rule moves only the other beam, by the opposite
    of that. `order`: the tags as they go in; `joints`: dicts with `id`, `male`, `female` and `point`; `beams` by tag and
    `instances`, COMPAS Timber's joints, by id."""
    module = rules()
    step = dict((tag, number) for number, tag in enumerate(order))
    found, checks = {}, []
    for tag in order:
        ways = []
        for joint in joints:
            if tag not in (joint["male"], joint["female"]):
                continue
            other = joint["female"] if tag == joint["male"] else joint["male"]
            instance = instances.get(joint["id"])
            if step[other] > step[tag] or instance is None:
                continue
            rule = module.rule_for(instance)
            if rule is None:
                continue
            try:
                motions = rule(instance, _away(instance, joint["point"]))
            except Exception:  # e.g. a joint whose layout failed
                continue
            own, theirs = motions.get(beams[tag]), motions.get(beams[other])
            ends = [point for beam in (beams[tag], beams[other]) for point in (beam.centerline.start, beam.centerline.end)]
            if own is not None:
                ways.append((joint["id"], _motion(own, ends=ends)))
            elif theirs is not None:
                ways.append((joint["id"], _motion(theirs, inverted=True, ends=ends)))
        if not ways:
            found[tag] = None
            continue
        first_id, first = ways[0]
        found[tag] = dict(first, joint=first_id)
        apart = [joint_id for joint_id, way in ways[1:] if not _same(first, way)]
        if apart:
            checks.append("{} goes in as {} has it, which {} would not let it: its joints disagree.".format(tag, first_id, ", ".join(apart)))
    return found, checks
