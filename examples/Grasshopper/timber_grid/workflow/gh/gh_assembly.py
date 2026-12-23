"""Grasshopper: the assembly simulation of a COMPAS Timber model. Each beam goes in as its joints with the
beams before it let it, by the insertion rules behind Explode in the joint designer (compas_timber's
examples/model/joint_insertion.py). See README.md for the component.

"""

import math

import gh_common
import gh_insertions
import Rhino
from timber_grids import motion


class Outputs(object):
    """The component's outputs, by name."""

    def __init__(self, report):
        self.report = report
        self.placed, self.moving, self.axis, self.tags, self.points, self.count = [], None, None, [], [], 0


def _wrapped(shape):
    """A Brep as Grasshopper wraps it: the wrapper keeps the mesh it is drawn with, so that the beams in place are not
    meshed again at every move of the slider."""
    try:
        from Grasshopper.Kernel.Types import GH_Brep
    except ImportError:  # in the tests
        return shape
    return GH_Brep(shape) if isinstance(shape, Rhino.Geometry.Brep) else shape


def _direction(values):
    """A direction in words where it runs along an axis: "+z", "-y", else its components."""
    for axis, name in enumerate("xyz"):
        if abs(abs(values[axis]) - 1.0) < 1e-6:
            return ("+" if values[axis] > 0 else "-") + name
    return "({:.2f}, {:.2f}, {:.2f})".format(*values)


def names_of(beams):
    """The beams' names, if no two are the same, else numbers."""
    names = [beam.name for beam in beams]
    return names if len(set(names)) == len(names) else ["{:03d}".format(number) for number in range(1, len(beams) + 1)]


def sequence(names, joints):
    """The names in the order of assembly: as they come, but the first beam of a joint (the male one) after the second.
    Joints which go round in a circle cannot all be kept to: then the next beam as they come."""
    before = dict((name, set()) for name in names)
    for joint in joints:
        before[joint["male"]].add(joint["female"])
    order, left = [], list(names)
    while left:
        name = next((name for name in left if not before[name].intersection(left)), left[0])
        order.append(name)
        left.remove(name)
    return order


def assembled(model):
    """How the model's beams go in: `parts`, for `timber_grids.motion.moment`, `names` by beam, and
    `checks`."""
    beams = list(model.beams)
    names = dict(zip(beams, names_of(beams)))
    joints, instances = [], {}
    for joint in model.joints:
        if len(joint.elements) != 2 or any(element not in names for element in joint.elements):
            continue
        male, female = [names[element] for element in joint.elements]
        joint_id = "{}-{}".format(female, male)
        joints.append({"id": joint_id, "male": male, "female": female, "point": list(joint.location)})
        instances[joint_id] = joint
    order = sequence([names[beam] for beam in beams], joints)
    step = dict((name, number) for number, name in enumerate(order))
    joints.sort(key=lambda joint: (step[joint["male"]], step[joint["female"]]))
    found, checks = gh_insertions.insertions(order, joints, dict((name, beam) for beam, name in names.items()), instances)
    parts = [{"tag": name, "insertion": found[name]} for name in order]
    return {"parts": parts, "names": names, "checks": checks}


def update(component, model=None, geometry=None, progress=None, disassemble=None, distance=None):
    """The beams at a moment of the assembly (`progress` 0 to 1), or of the disassembly: those `placed`, and the one
    `moving`, a swing about its `axis` or a slide by `distance`."""
    model = getattr(model, "Value", model)
    if model is None:
        component.Message = "no model"
        return Outputs("Connect the Model component's Model and Geometry.")
    geometry = list(geometry or [])
    key = "timber_grids:assembly:{}".format(component.InstanceGuid)
    known = gh_common.sticky().get(key)
    if known is None or known["model"] is not model:
        elements = list(model.elements())
        if len(geometry) != len(elements):
            gh_common.fail(component, "{} pieces of geometry for {} elements: connect the same Model component's Geometry.".format(len(geometry), len(elements)))
            return Outputs("Connect the same Model component's Geometry.")
        known = dict(assembled(model), model=model)
        known["shapes"] = dict((known["names"][element], shape) for element, shape in zip(elements, geometry) if element in known["names"])
        known["wrapped"] = dict((name, _wrapped(shape)) for name, shape in known["shapes"].items())
        known["centres"] = dict((name, gh_common.centre(shape)) for name, shape in known["shapes"].items())
        gh_common.sticky()[key] = known
    parts, shapes = known["parts"], known["shapes"]
    time = min(max(float(progress or 0.0), 0.0), 1.0) * len(parts)
    at = motion.moment(parts, time, disassemble=bool(disassemble), distance=500.0 if distance is None else float(distance))
    outputs = Outputs("")
    outputs.count = len(parts)
    for name in at["placed"]:
        outputs.placed.append(known["wrapped"][name])
        outputs.tags.append(name)
        outputs.points.append(known["centres"][name])
    part = at["moving"]
    if part is None:
        return outputs
    insertion = part["insertion"] or {}
    move = Rhino.Geometry.Transform.Translation(gh_common.vector(at["offset"]))
    if "swing" in insertion:
        swing = insertion["swing"]
        direction = gh_common.vector([b - a for a, b in zip(swing["start"], swing["end"])])
        move = Rhino.Geometry.Transform.Rotation(math.radians(at["angle"]), direction, gh_common.point(swing["start"]))
        outputs.axis = gh_common.line(swing["start"], swing["end"])
    outputs.moving = shapes[part["tag"]].Duplicate()
    outputs.moving.Transform(move)
    outputs.tags.append(part["tag"])
    outputs.points.append(gh_common.centre(outputs.moving))
    if "slide" in insertion:
        way = insertion["slide"] if disassemble else [-value for value in insertion["slide"]]
        doing = "slides {} along {}".format("out" if disassemble else "in", _direction(way))
    elif "swing" in insertion:
        doing = "swings {}, {:.1f} of {:.1f} deg".format("out" if disassemble else "in", at["angle"], insertion["swing"]["angle"])
    else:
        doing = "is placed (no joint with a beam before it)"
    number = len(parts) - at["index"] if disassemble else at["index"] + 1
    lines = ["{} {}/{}: {} {}".format("disassembly" if disassemble else "assembly", number, len(parts), part["tag"], doing)]
    if insertion.get("joint"):
        lines.append("as its joint {} lets it, by the joint designer's Explode".format(insertion["joint"]))
    component.Message = part["tag"]
    outputs.report = "\n".join(lines + known["checks"][:5])
    return outputs
