"""Grasshopper: between COMPAS Timber's components and the joint designer (compas_timber's joint explorer).
`joints` tags the beams and gives the designer the joint families, `joint_of` gives the joint rules what was designed,
and `launcher` opens the designer. See README.md for the components.

"""

import inspect
import json
import os

import gh_common
import gh_launch
from timber_design.workflow import DirectRule
from timber_grids import beams as beams_module
from timber_grids import exchange
from timber_grids import families
from timber_grids import vectors

from compas_timber.connections import ConnectionSolver
from compas_timber.connections import JointTopology
from compas_timber.connections import LLapJoint
from compas_timber.connections import TLapJoint
from compas_timber.connections import TRotationalTenonMortiseJoint
from compas_timber.connections import XLapJoint
from compas_timber.connections import XRotationalLapJoint

# the joint types of the families (see timber_grids.families), as the joint designer names them
JOINT_TYPES = {
    "X-Rotational Lap": XRotationalLapJoint,
    "X-Lap": XLapJoint,
    "T-Rotational Tenon Mortise": TRotationalTenonMortiseJoint,
    "T-Lap": TLapJoint,
    "L-Lap": LLapJoint,
}
# the profiles drawn in Rhino, which the joint designer offers as sections: written by compas_timber's
# examples/Grasshopper/rotational_lap_sections.py, whose path is to be this file in the exchange folder
PROFILES = "sections.json"
DESIGNER_LOG, DESIGNER_PID = "designer.log", "designer.pid"
TOPOLOGIES = {JointTopology.TOPO_X: "X", JointTopology.TOPO_T: "T", JointTopology.TOPO_L: "L"}


class Outputs(object):
    """The component's outputs, by name."""

    def __init__(self, report):
        self.report = report
        self.beams, self.design, self.rules, self.tags, self.points = [], None, [], [], []
        self.joints, self.joint_ids = [], []


def unwrapped(values):
    """Python objects out of the wrappers Grasshopper may pass them in, without the empty ones."""
    return [getattr(value, "Value", value) for value in values or [] if value is not None]


def _member(beam):
    """A beam as timber_grids takes them."""
    line = beam.centerline
    return beams_module.member(tuple(line.start), tuple(line.end), beam.width, beam.height, tuple(beam.frame.zaxis), beam.attributes.get("category"))


def tag(beams, tags=None):
    """Names the beams: by `tags`, one each, else by their category's letter and a number, by position. The names go
    into the BTLx and the joint designer. Returns the beams as timber_grids takes them, by tag."""
    members = [_member(beam) for beam in beams]
    tags = [str(name) for name in tags or [] if name]
    if len(tags) != len(beams) or len(set(tags)) != len(tags):
        tags = beams_module.tag(members)
    for beam, member, name in zip(beams, members, tags):
        beam.name = member["tag"] = name
    return dict((member["tag"], member) for member in members)


def _normal(first, second):
    """The normal of the plane of two beams, pointing up (or toward +y, +x)."""
    normal = vectors.unit(vectors.cross(vectors.sub(first["end"], first["start"]), vectors.sub(second["end"], second["start"])))
    lead = next((value for value in (normal[2], normal[1], normal[0]) if abs(value) > 1e-9), 1.0)
    return normal if lead > 0 else vectors.scale(normal, -1.0)


def pair(beams, members, first=None, second=None, max_distance=1.0):
    """The joints of the beams, as COMPAS Timber finds them: `id`, `topology`, `male`, `female`, `point`, and `ruled`,
    whether a rule by category decides which beam of an X is male: in the pair of categories (first[i], second[i]) the
    first one. In other X joints, it is the beam that comes later; in a T, the one that ends at the other."""
    order = dict((beam.name, index) for index, beam in enumerate(beams))
    ruled = set(zip([str(name) for name in first or []], [str(name) for name in second or []]))
    solver = ConnectionSolver()
    joints, left = [], []
    for beam_a, beam_b in solver.find_intersecting_pairs(beams, rtree=True, max_distance=max_distance):
        found = solver.find_topology(beam_a, beam_b, max_distance=max_distance)
        topology = TOPOLOGIES.get(found.topology)
        if topology is None:
            if found.topology != JointTopology.TOPO_UNKNOWN:
                left.append("{} and {} meet as {}: no joint for that.".format(beam_a.name, beam_b.name, JointTopology.get_name(found.topology)))
            continue
        male, female = found.beam_a, found.beam_b
        by_category = False
        if topology != "T":
            categories = male.attributes.get("category"), female.attributes.get("category")
            by_category = topology == "X" and (categories in ruled or categories[::-1] in ruled)
            if (categories not in ruled) if by_category else (order[male.name] < order[female.name]):
                male, female = female, male
        joints.append(
            {
                "id": "{}-{}".format(female.name, male.name),
                "topology": topology,
                "male": male.name,
                "female": female.name,
                "normal": _normal(members[male.name], members[female.name]),
                "point": list(found.location),
                "ruled": by_category,
            }
        )
    joints.sort(key=lambda joint: (order[joint["male"]], order[joint["female"]]))
    return joints, left


def joint_of(design, topology, joint_id=None):
    """The joint type (a class of COMPAS Timber) of a topology's family, "X", "T" or "L", and its parameters, from
    what the joint designer sent (`design`: its data, or as JSON text); those of a single joint, given its id."""
    data = json.loads(design) if isinstance(design, str) and design.strip() else (design or {})
    joint_type = JOINT_TYPES[families.joint_type(data, topology)]
    taken = set(inspect.signature(joint_type.__init__).parameters) - {"self", "kwargs"}
    parameters = exchange.joint_parameters(data, topology, joint_id)
    return joint_type, dict((name, value) for name, value in parameters.items() if name in taken and value is not None)


def joints(component, beams=None, tags=None, first=None, second=None, folder=None, max_distance=None):
    """Tags the beams, finds how they meet, writes the joint families for the joint designer (families.json) and gives
    what it sent back (designs.json), solving again when it sends anew. Returns :class:`Outputs`: the tagged `beams`,
    the `design` for the joint rules, and `rules` for the joints no other rule decides: those designed one by one, and
    the X joints of categories without a rule."""
    folder = gh_common.project_folder(component, folder)
    if folder is None:
        component.Message = "no folder"
        return Outputs("Save the Grasshopper file first, or give the project folder.")
    beams = unwrapped(beams)
    if not beams:
        component.Message = "no beams"
        return Outputs("Connect the beams.")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    outputs = Outputs("")
    outputs.beams = beams
    members = tag(beams, tags)
    outputs.tags = [beam.name for beam in beams]
    outputs.points = [gh_common.point(list(beam.centerline.midpoint)) for beam in beams]
    found, left = pair(beams, members, first, second, max_distance=float(max_distance or 1.0))

    sent = gh_common.load(folder, "designs")
    if sent["error"]:
        gh_common.warn(component, sent["error"])
    design = sent["data"] or {}
    kinds = families.assign(members, found, families.joint_types(design), free=True)
    exchange.write(folder, "families", {"design": "timber_grid", "families": kinds})
    gh_common.follow(component, gh_common.paths(folder, "designs"))

    single = design.get("joints") or {}
    by_name = dict((beam.name, beam) for beam in beams)
    unruled = 0
    for joint in found:
        outputs.joints.append(gh_common.point(joint["point"]))
        outputs.joint_ids.append(joint["id"])
        if single.get(joint["id"]) or (joint["topology"] != "T" and not joint["ruled"]):
            joint_type, parameters = joint_of(design, joint["topology"], joint["id"])
            outputs.rules.append(DirectRule(joint_type, [by_name[joint["male"]], by_name[joint["female"]]], **parameters))
            unruled += joint["topology"] == "X" and not joint["ruled"]
    outputs.design = json.dumps({"families": design.get("families") or {}, "sent": design.get("sent")}, sort_keys=True)

    lines = ["{} beams, {} joints".format(len(beams), len(found))]
    for kind in kinds:
        settings = (design.get("families") or {}).get(kind["name"])
        if settings is None:
            note = ", as it comes: not designed yet"
        else:
            note = ", section {}".format(settings["section_name"]) if settings.get("section_name") else ""
        lines.append("  {}: {} joints, {}{}".format(kind["name"], len(kind["joints"]), kind["joint"], note))
    if design.get("sent"):
        lines.append("sent from the joint designer: {}".format(design["sent"]))
    if any(single.values()):
        lines.append("designed one by one: " + ", ".join(sorted(name for name in single if single[name])))
    if unruled:
        lines.append("{} X joints between categories without a rule: the beam that comes later is male".format(unruled))
    component.Message = "{} beams, {} joints".format(len(beams), len(found))
    outputs.report = "\n".join(lines + left)
    return outputs


def launcher(component, folder=None, pressed=None):
    """Opens the joint designer on the project folder, with the profiles drawn in Rhino (`PROFILES`), when the button is
    pressed. Returns the report. (A component of its own: pressing the button, or closing the designer, then solves
    nothing else again.)"""
    folder = gh_common.project_folder(component, folder)
    if folder is None:
        component.Message = "no folder"
        return "Save the Grasshopper file first, or give the project folder."
    root, python = gh_launch.COMPAS_TIMBER, gh_launch.python()
    if python is None:
        gh_common.fail(component, gh_launch.MISSING)
        return gh_launch.MISSING
    pid_path, log = os.path.join(folder, DESIGNER_PID), os.path.join(folder, DESIGNER_LOG)
    profiles = os.path.join(folder, PROFILES)
    key = "timber_grids:designer:{}".format(component.InstanceGuid)
    was, pressed = gh_common.sticky().get(key, False), bool(pressed)
    gh_common.sticky()[key] = pressed
    running = gh_launch.read_pid(pid_path)
    lines = []
    if pressed and not was and running is None:
        if not os.path.isfile(exchange.path_of(folder, "families")):
            gh_common.warn(component, "No joints to design yet: connect the beams to the Joints component.")
            return "No joints to design yet: connect the beams to the Joints component."
        arguments = [python, "-X", "faulthandler", os.path.join(root, "examples", "model", "0014_joint_explorer.py"), "--designs", folder, "--return-to", str(os.getpid())]
        arguments += ["--sections", profiles]  # not there yet: the designer waits for it
        running = {"pid": gh_launch.spawn(arguments, root, log)}
        gh_launch.write_pid(pid_path, running)
        lines.append("opening; it takes some seconds")
    if running is not None:
        lines.append("The joint designer is open. Pick a family, design its joints, then press 'Send to Grasshopper' there.")
        lines.append(("Your Rhino profiles: {}" if os.path.isfile(profiles) else "No Rhino profiles yet at {}").format(profiles))
    else:
        lines.append("The joint designer is closed: press define joints.")
        said = gh_launch.tail(log, 12)
        if any("Traceback" in line or "Error" in line for line in said):
            lines += ["It stopped with:"] + ["  " + line for line in said[-6:]]
    gh_common.follow(component, [pid_path], check=lambda: gh_launch.read_pid(pid_path) is not None)
    component.Message = "open" if running is not None else "closed"
    return "\n".join(lines)
