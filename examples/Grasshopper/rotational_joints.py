# r: compas_timber, compas_brep
# ruff: noqa: E402
"""The rotational joints in a workflow of your own: all their parameters set in this one script.

Needs neither the joint explorer nor the Grasshopper components of Timber Design. It works like any script with COMPAS
Timber: centerlines -> beams -> joints -> `process_joinery()` -> geometry and BTLx.

In Grasshopper (Rhino 8), paste it into a Python 3 Script component with these inputs, all of them optional:

    males     list  Line   centerlines of the beams which are turned in, one after the other
    females   list  Line   centerlines of the beams they are turned into
    section   item  Curve  a closed polyline in the XY plane, the section of the cross laps
    path      item  str    the BTLx file to write

and these outputs: `geometry` (Breps), `axes` (the line each male beam turns about) and `report`.

Where a male beam crosses a female one they get an `XRotationalLapJoint`, where it ends at one a
`TRotationalTenonMortiseJoint`. Without `males` and `females`, as when run outside Rhino, it makes a small frame.

"""

import os
import sys

# Until the joints are released: the folder of your clone of compas_timber, with the branch "rotational-joints" checked
# out. "" for the installed compas_timber. Restart Rhino after changing it, or after a `git pull`
COMPAS_TIMBER = ""

if COMPAS_TIMBER and os.path.join(COMPAS_TIMBER, "src") not in sys.path:
    sys.path.insert(0, os.path.join(COMPAS_TIMBER, "src"))

try:
    from compas_timber.connections import TRotationalTenonMortiseJoint
    from compas_timber.connections import XRotationalLapJoint
except ImportError:
    import compas_timber

    raise ImportError("The compas_timber in {} has no rotational joints: set COMPAS_TIMBER and restart Rhino.".format(os.path.dirname(compas_timber.__file__)))

from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Vector
from compas.tolerance import Tolerance

from compas_timber.connections import JointTopology
from compas_timber.elements import Beam
from compas_timber.errors import BeamJoiningError
from compas_timber.fabrication import BTLxWriter
from compas_timber.model import TimberModel

# --------------------------------------------------------------------------
# What to change
# --------------------------------------------------------------------------

# The units of the lines and sizes: "MM" or "M"
UNIT = "MM"

# The sizes of the beams, and which way is up for them (not along a beam)
WIDTH = 100.0
HEIGHT = 100.0
UP = Vector(0, 0, 1)

# Every parameter of the joints, None for a default which suits the beams: see help(XRotationalLapJoint). Only the sides
# (flip_axis, flip_lap_side) are left out: they are chosen below, so that each male beam turns about one axis
CROSS_LAP = {
    "rotation_radius": None,  # from the rotation axis to the male beam's centerline
    "angle": 15.0,  # the tilt of the floor, in degrees
    "cut_plane_bias": 0.5,  # how deep the floor lies, 0 to 1
    "section": [[0, 0], [60, 0], [80, 50], [60, 100], [0, 100], [20, 50]],  # any size: it is fitted. None: a rectangle
    "keep_angles": True,  # False stretches the section to the floor instead, which changes its angles
    "taper_angle": 0.0,  # degrees: play while turning in, tight at the end
    "extended": False,  # True: the outer segments run through the full height of the female beam
    "segments": None,  # with extended, e.g. [1, 2, 1]: the shares of the outer, middle and outer segment
}
TENON = {
    "start_y": None,
    "start_depth": None,
    "rotation": None,
    "length": None,  # how deep the tenon reaches into the cross beam
    "width": None,
    "height": None,
    "tenon_shape": None,  # TenonShapeType.ROUND, SQUARE or RADIUS
    "shape_radius": None,
    "rotation_radius": None,
    "axis_offset": None,
    "taper_angle": None,
    "end_mill": None,  # EndMillType.FLAT or DOVETAIL
    "tool_angle": None,
    "tool_diameter": None,
}

# --------------------------------------------------------------------------
# From here on nothing needs changing
# --------------------------------------------------------------------------


def to_line(item):
    """A COMPAS line from one of COMPAS or Rhino, or from a straight curve of Rhino."""
    if isinstance(item, Line):
        return item
    start, end = (item.From, item.To) if hasattr(item, "From") else (item.PointAtStart, item.PointAtEnd)
    return Line(Point(start.X, start.Y, start.Z), Point(end.X, end.Y, end.Z))


def to_section(item):
    """The corners of a section, from a list of points or a closed polyline of Rhino."""
    if hasattr(item, "TryGetPolyline"):
        found, polyline = item.TryGetPolyline()
        if not found:
            raise ValueError("The section must be a polyline.")
        item = [[point.X, point.Y] for point in polyline]
    return item


def same_line(a, b, tolerance):
    return all(point.distance_to_line(b) < tolerance for point in (a.start, a.end))


def create(joint_type, model, male, female, axis, parameters, flips):
    """The joint which turns about `axis`, where the male beam has one already: a beam goes in with a single turn, so
    all its joints have to share their axis. On which side of the beam it lies is up to `flip_axis` and, for a lap,
    `flip_lap_side`, and depends on the direction of the beams."""
    for flip in flips:
        try:
            joint = joint_type(male, female, **dict(parameters, **flip))
            if axis is None or same_line(joint.rotation_axis, axis, 1e-3 * WIDTH):
                return joint_type.create(model, male, female, **dict(parameters, **flip))
        except BeamJoiningError:  # process_joinery() reports it
            break
    return joint_type.create(model, male, female, **parameters)


def build(males, females, section=None):
    """The model with its joints cut, the axis per male beam, and what went wrong."""
    model = TimberModel(tolerance=Tolerance(unit=UNIT, absolute=1e-3 if UNIT == "MM" else 1e-6, relative=1e-6))
    beams = []
    for name, lines in (("male", males), ("female", females)):
        for index, line in enumerate(lines):
            beam = Beam.from_centerline(to_line(line), width=WIDTH, height=HEIGHT, z_vector=UP)
            beam.name = "{} {}".format(name, index + 1)
            beam.attributes["male"] = name == "male"
            model.add_element(beam)
            beams.append(beam)

    lap = dict(CROSS_LAP, section=to_section(section) if section is not None else CROSS_LAP["section"])
    axes, problems = {}, []
    model.connect_adjacent_beams(max_distance=0.01 * WIDTH)  # finds which beams meet, and how
    for candidate in list(model.joint_candidates):
        a, b = candidate.elements
        if candidate.topology == JointTopology.TOPO_X and a.attributes["male"] != b.attributes["male"]:
            male, female = (a, b) if a.attributes["male"] else (b, a)
            flips = [{"flip_axis": axis, "flip_lap_side": side} for side in (False, True) for axis in (False, True)]
            joint = create(XRotationalLapJoint, model, male, female, axes.get(male.name), lap, flips)
        elif candidate.topology == JointTopology.TOPO_T and a.attributes["male"]:  # a ends at the side of b
            male = a
            joint = create(TRotationalTenonMortiseJoint, model, a, b, axes.get(a.name), TENON, [{"flip_axis": False}, {"flip_axis": True}])
        else:
            continue
        try:
            axis = axes.setdefault(male.name, joint.rotation_axis)
            if not same_line(joint.rotation_axis, axis, 1e-3 * WIDTH):
                problems.append("{} cannot be turned in: its joints turn about different axes.".format(male.name))
        except BeamJoiningError:  # process_joinery() reports it
            pass

    for error in model.process_joinery():
        problems.append("{}: {}".format(" and ".join(beam.name for beam in error.beams), error.debug_info))
    for beam in beams:
        beam.geometry  # cuts it, which can fail as well
        problems.extend("{}: {}".format(beam.name, error) for error in beam.debug_info)
    return model, axes, problems


given = globals().get  # an input which was not created counts as left empty
males, females, section, path = given("males"), given("females"), given("section"), given("path")
if not males or not females:
    males = [Line(Point(-300, y, 0), Point(1500, y, 0)) for y in (0, 1200)] + [Line(Point(900, 0, 600), Point(900, 1200, 600))]
    females = [Line(Point(x, -300, 0), Point(x, 1500, 0)) for x in (0, 600, 1200)] + [Line(Point(0, y, 600), Point(1500, y, 600)) for y in (0, 1200)]

model, axes, problems = build(males, females, section)
geometry = [beam.geometry for beam in model.beams]
report = "\n".join(["{} beams, {} joints".format(len(list(model.beams)), len(model.joints))] + problems)
if path:
    BTLxWriter().write(model, path)
    report += "\nwritten to {}".format(path)
axes = list(axes.values())
if "Rhino" in sys.modules:
    import Rhino.Geometry as rg

    geometry = [brep.native_brep for brep in geometry]
    axes = [rg.Line(rg.Point3d(*axis.start), rg.Point3d(*axis.end)) for axis in axes]
else:
    print(report)
