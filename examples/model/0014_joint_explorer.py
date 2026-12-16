"""Joint explorer: pick a joint type and play with its design parameters.

An interactive playground for the beam joints of compas_timber, in the COMPAS viewer. Pick a joint from the dropdown
in the side dock and drag the sliders. Every change rebuilds the beams, creates the joint with the current parameters
and runs `process_joinery()` again, so what you see is exactly what the library produces.

* Beams: the cross-sections of the beams and how they meet (angle, tilt, offset), depending on the joint's topology.
* Joint parameters: the arguments of the joint's constructor. Parameters marked "auto" are left to the joint, which
  derives them from the beams; the slider shows the value it picked. Touch the slider to take over, press
  "Reset joint parameters" to hand them back.
* Display: pull the beams apart to look inside the joint, ghost the uncut blanks, show the centerlines (the beams drawn
  as outlines meanwhile), show the BTLx processings: what each one removes from the uncut blank on its own, in a colour
  of its own, which the list of features names, the beams drawn as outlines meanwhile. Processings may overlap, as each is defined on the blank. Exploding
  moves each piece along the direction it is inserted in, which the explorer derives per joint type from the joint's
  own cuts (see "Insertion directions" below). A rotational tenon or lap is swung out about its rotation axis instead,
  which is drawn dash-dotted in magenta, with the circle the tenon's centerline (or the male beam's, on the lap face)
  follows in teal. An extended rotational lap cuts the female beam through in the outer segments of its section, which
  the section's preview hatches; its segments are "auto" at the section's own corners, if it has three or more
  stretches, or else 1 : 1 : 1.
* Graphics: as in the figures of the papers on these joints, the beams are near-white clay on a soft shadow, with ink
  edges, magenta numbers which the list in the side dock repeats, and dashed edges for the blanks.
* "Copy code" puts a script that rebuilds the current state on the clipboard (and prints it).

Needs the `viz` extras (``pip install -e ".[viz]"``). Run with::

    python examples/model/0014_joint_explorer.py

or, to start with another joint than the dovetail, give its name in the dropdown::

    python examples/model/0014_joint_explorer.py "X-Rotational Lap"

Sections of your own for the rotational lap, drawn in Rhino: give the file that
``examples/Grasshopper/rotational_lap_sections.py``, called from a Grasshopper component, writes them to, and they
join the presets in the "Section" dropdown::

    python examples/model/0014_joint_explorer.py --sections "C:/path/to/sections.json"

The explorer watches the file: when a section in it changes, or a new one appears, it is shown, a second or two after
you let go of it in Rhino. The file is JSON, in the order of the dropdown::

    {"sections": [{"name": "Chevron", "points": [[x, y], ...]}, ...]}

X runs along the floor towards the hook, by the rotation axis, Y along the male beam; the joint stretches the section to
the floor's length and the female beam's width.

"""

import argparse
import json
import math
import os
import time

import numpy as np
from compas.colors import Color
from compas.data import Data
from compas.geometry import Circle
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Rotation
from compas.geometry import Sphere
from compas.geometry import Translation
from compas.geometry import Vector
from compas.scene import register
from compas.scene import register_scene_objects
from compas.tolerance import TOL
from compas_brep import Brep
from compas_viewer import Viewer
from compas_viewer.components import Button
from compas_viewer.components import Slider
from compas_viewer.components.booleantoggle import BooleanToggle
from compas_viewer.components.boundcomponent import BoundComponent
from compas_viewer.components.component import Component
from compas_viewer.components.container import Container
from compas_viewer.config import Config
from compas_viewer.scene import Tag
from compas_viewer.scene import TagObject
from compas_viewer.scene import ViewerSceneObject
from PySide6.QtCore import QFileSystemWatcher
from PySide6.QtCore import QPointF
from PySide6.QtCore import QRectF
from PySide6.QtCore import QSize
from PySide6.QtCore import Qt
from PySide6.QtCore import QTimer
from PySide6.QtGui import QBrush
from PySide6.QtGui import QColor
from PySide6.QtGui import QPainter
from PySide6.QtGui import QPainterPath
from PySide6.QtGui import QPalette
from PySide6.QtGui import QPen
from PySide6.QtGui import QPolygonF
from PySide6.QtWidgets import QApplication
from PySide6.QtWidgets import QComboBox
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QSlider
from PySide6.QtWidgets import QVBoxLayout
from PySide6.QtWidgets import QWidget
from scipy.ndimage import gaussian_filter

from compas_timber.connections import BallNodeJoint
from compas_timber.connections import EndMillType
from compas_timber.connections import ISimpleScarf
from compas_timber.connections import LButtJoint
from compas_timber.connections import LFrenchRidgeLapJoint
from compas_timber.connections import LLapJoint
from compas_timber.connections import LMiterJoint
from compas_timber.connections import LTenonMortiseJoint
from compas_timber.connections import TBirdsmouthJoint
from compas_timber.connections import TButtJoint
from compas_timber.connections import TDovetailJoint
from compas_timber.connections import TLapJoint
from compas_timber.connections import TRotationalTenonMortiseJoint
from compas_timber.connections import TStepJoint
from compas_timber.connections import TTenonMortiseJoint
from compas_timber.connections import XLapJoint
from compas_timber.connections import XNotchJoint
from compas_timber.connections import XRotationalLapJoint
from compas_timber.connections import YButtJoint
from compas_timber.elements import Beam
from compas_timber.fabrication import StepShapeType
from compas_timber.fabrication import TenonShapeType
from compas_timber.model import TimberModel

# ==========================================================================
# Parameters
# ==========================================================================


class Param(object):
    """A design parameter, shown as one widget in the side dock.

    Parameters
    ----------
    name : str
        The keyword argument of the joint's constructor (or the name of a beam setting).
    label : str
        The text next to the widget.
    kind : str
        One of "float", "int", "bool" or "choice".
    default : float | int | bool | str | None
        The starting value. None means "auto": the argument is left out and the joint derives it from the beams.
    minimum, maximum, step : float
        The range of a slider.
    choices : list(str), optional
        The options of a "choice" parameter. None among them is drawn as a separator.
    zero_is_none : bool
        If True, a value of 0 is passed to the joint as None (e.g. "no drill hole").
    mapping : dict, optional
        For a "choice" parameter, the argument passed to the joint for each option, if not the option itself (e.g. the
        points of a named section).

    """

    def __init__(self, name, label, kind="float", default=None, minimum=0.0, maximum=100.0, step=1.0, choices=None, zero_is_none=False, mapping=None):
        self.name = name
        self.label = label
        self.kind = kind
        self.default = default
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.choices = choices or []
        self.zero_is_none = zero_is_none
        self.mapping = mapping

    @property
    def is_auto(self):
        return self.default is None

    @property
    def placeholder(self):
        """A value for the widget before the joint has resolved an "auto" parameter."""
        if self.kind == "choice":
            return self.choices[0]
        return max(self.minimum, min(self.maximum, 0.0))

    def to_argument(self, value):
        """Converts the widget's value into the argument passed to the joint."""
        if self.mapping is not None:
            return self.mapping[value]
        if self.kind == "int":
            value = int(round(value))
        elif self.kind == "float":
            value = float(value)
        if self.zero_is_none and not value:
            return None
        return value


def length(name, label, maximum, minimum=0.0, default=None, step=1.0, **kwargs):
    return Param(name, label + " [mm]", "float", default, minimum, maximum, step, **kwargs)


def angle(name, label, minimum, maximum, default=None, step=1.0):
    return Param(name, label + " [deg]", "float", default, minimum, maximum, step)


def integer(name, label, minimum, maximum, default):
    return Param(name, label, "int", default, minimum, maximum, 1)


def toggle(name, label, default=False):
    return Param(name, label, "bool", default)


def choice(name, label, choices, default=None, mapping=None):
    return Param(name, label, "choice", default, choices=choices, mapping=mapping)


TENON_SHAPES = [TenonShapeType.AUTOMATIC, TenonShapeType.SQUARE, TenonShapeType.ROUND, TenonShapeType.ROUNDED, TenonShapeType.RADIUS]
STEP_SHAPES = [StepShapeType.STEP, StepShapeType.HEEL, StepShapeType.TAPERED_HEEL, StepShapeType.DOUBLE]

# the joints fall back to their default when given 0 for most of these, hence the minimum of 1
TENON = [
    length("start_y", "Start y", minimum=-100.0, maximum=100.0),
    length("start_depth", "Start depth", 100.0),
    angle("rotation", "Rotation", -89.0, 89.0),
    length("length", "Tenon length", 400.0, minimum=1.0),
    length("width", "Tenon width", 200.0, minimum=1.0),
    length("height", "Tenon height", 200.0, minimum=1.0),
    choice("tenon_shape", "Tenon shape", TENON_SHAPES),
    length("shape_radius", "Shape radius", 100.0),
]

DOVETAIL = [
    length("start_y", "Start y", minimum=-100.0, maximum=100.0),
    length("start_depth", "Start depth", 100.0),
    angle("rotation", "Rotation", -60.0, 60.0),
    length("length", "Dovetail length", 300.0, minimum=1.0),
    length("width", "Dovetail width", 150.0, minimum=1.0),
    angle("cone_angle", "Cone angle", 1.0, 20.0),
    choice("dovetail_shape", "Dovetail shape", TENON_SHAPES),
    angle("tool_angle", "Tool (flank) angle", 5.0, 25.0),
    length("tool_diameter", "Tool diameter", 100.0, minimum=1.0),
    length("tool_height", "Tool height", 80.0, minimum=1.0),  # must stay below what the dovetail's width allows
]

LAP = [
    toggle("flip_lap_side", "Flip lap side"),
    Param("cut_plane_bias", "Cut plane bias", "float", 0.5, 0.05, 0.95, 0.05),
]

MILL_DEPTH = length("mill_depth", "Mill depth", 60.0, default=0.0)

# with a mill depth, mill a pocket that follows the main beam instead of a lap square to the cross beam
POCKET = [toggle("force_pocket", "Force pocket"), toggle("conical_tool", "Conical tool")]

# the parameters of a mortise and tenon, plus those of the rotation
ROTATIONAL_TENON = [
    length("start_y", "Start y", minimum=-150.0, maximum=150.0),
    length("start_depth", "Start depth (and axis)", 100.0),
    Param("rotation", "Rotation (side) [deg]", "float", None, 0.0, 180.0, 180.0),
    length("length", "Tenon length (into cross beam)", 400.0, minimum=1.0),
    length("width", "Tenon width", 200.0, minimum=1.0),
    length("height", "Tenon height (hook reach)", 300.0, minimum=1.0),
    choice("tenon_shape", "Tip shape", TENON_SHAPES),
    length("shape_radius", "Tip corner radius (radius tip)", 100.0, minimum=1.0),
    length("rotation_radius", "Rotation axis radius", 400.0, minimum=1.0),
    length("axis_offset", "Axis offset (above the start)", minimum=-150.0, maximum=150.0),
    angle("taper_angle", "Taper angle (flanks off the arcs, at the tip)", 0.0, 15.0, default=0.0, step=0.5),
    choice("end_mill", "End mill", [EndMillType.FLAT, EndMillType.DOVETAIL]),
    angle("tool_angle", "Tool angle (dovetail)", 1.0, 30.0),
    length("tool_diameter", "Tool diameter (0 = not checked)", 100.0, default=0.0, zero_is_none=True),
]

# sections of a rotational lap, normalized: X from the floor's far end (0) to its near end, by the axis (1), Y across
# the female beam. The rectangle is the joint's default, a plain lap with cylindrical walls; the others make
# hyperboloid walls where their edges run at an angle to the axis, and split the walls into stretches A, B, ... at
# their corners. Every one has some width at both ends of its Y, where the tongue joins the rest of the male beam
SECTIONS = {
    "Rectangle": None,
    "Chevron": [[1.0, 0.0], [0.7113, 0.5], [1.0, 1.0], [0.2887, 1.0], [0.0, 0.5], [0.2887, 0.0]],
    "Arrow, pointed at the hook": [[0.0, 0.0], [0.7, 0.0], [1.0, 0.5], [0.7, 1.0], [0.0, 1.0]],
    "Swallowtail, notched at the far end": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0], [0.3, 0.5]],
    "Hexagon": [[0.25, 0.0], [0.75, 0.0], [1.0, 0.5], [0.75, 1.0], [0.25, 1.0], [0.0, 0.5]],
    "Parallelogram": [[0.0, 0.0], [0.7, 0.0], [1.0, 1.0], [0.3, 1.0]],
}

RECTANGLE = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]

# the proportions of the segments of an extended lap across the female beam, along the section's Y: outer, middle, outer
SEGMENTS = {
    "auto": None,  # at the section's own corners, if it has three or more stretches, or else 1 : 1 : 1
    "1 : 1 : 1": [1.0, 1.0, 1.0],
    "1 : 2 : 1": [1.0, 2.0, 1.0],
    "1 : 3 : 1": [1.0, 3.0, 1.0],
    "2 : 1 : 2": [2.0, 1.0, 2.0],
    "1 : 1 : 2": [1.0, 1.0, 2.0],
    "2 : 1 : 1": [2.0, 1.0, 1.0],
}

# its choices grow by the sections read from a file, after a separator (see `JointExplorer.on_sections`); last in its
# list, so that the outline of the section sits right below it
SECTION = choice("section", "Section", list(SECTIONS), default="Rectangle", mapping=dict(SECTIONS))

ROTATIONAL_LAP = [
    length("rotation_radius", "Rotation axis radius (from the male centerline)", 300.0, minimum=10.0),
    angle("angle", "Floor angle", -30.0, 45.0, default=15.0),
    Param("cut_plane_bias", "Cut plane bias (floor depth)", "float", 0.5, 0.05, 1.0, 0.05),
    toggle("flip_lap_side", "Flip lap side"),
    toggle("flip_axis", "Flip axis (other side of the male beam)"),
    angle("taper_angle", "Taper angle (walls off the arcs, at the floor)", 0.0, 15.0, default=0.0, step=0.5),
    toggle("extended", "Extended (outer segments through)"),
    choice("segments", "Segments (outer : middle : outer)", list(SEGMENTS), default="auto", mapping=SEGMENTS),
    SECTION,
]


# ==========================================================================
# Insertion directions
# ==========================================================================
# The joints don't define how their pieces go together (yet), so the explorer derives an insertion direction per
# joint type from the joint's own cuts, and exploding moves the pieces out along it, i.e. it plays the assembly
# backwards. Every rule was checked for collisions at several angles: moving the pieces apart along it never makes
# them overlap. Each rule maps an element of the joint to how it moves out: a direction it slides in, or a `Swing`
# about an axis; elements left out stay put. `away` maps each beam to the direction along its own axis that points
# away from the joint.


def unit(vector):
    return vector.unitized() if vector.length > 1e-9 else vector


class Slide(object):
    """Moves an element along a direction, by the explode distance."""

    def __init__(self, direction):
        self.direction = unit(direction)

    def at(self, distance):
        return Translation.from_vector(self.direction * distance)


class Swing(object):
    """Rotates an element about an axis, by the angle at which a point at `radius` from the axis travels the explode
    distance, up to `max_angle` degrees."""

    def __init__(self, axis, radius, max_angle=90.0):
        self.axis = axis
        self.radius = radius
        self.max_angle = math.radians(max_angle)

    def at(self, distance):
        angle = min(distance / self.radius, self.max_angle)
        return Rotation.from_axis_and_angle(self.axis.direction, angle, point=self.axis.start)


def about_the_rotation_axis(joint, away):
    """Rotational tenon: the main beam turns about the joint's rotation axis, which runs along it, and the tenon swings
    out of the cross beam's face following its arcs. It stops well past the turn which brings the tenon out, but
    before the tenon comes round to the cross beam again."""
    max_angle = joint.release_angle + 60.0
    if joint.return_angle is not None:
        max_angle = min(max_angle, joint.return_angle - 5.0)
    return {joint.main_beam: Swing(joint.rotation_axis, joint.rotation_radius, max_angle=max_angle)}


def about_the_lap_axis(joint, away):
    """Rotational lap: the male beam turns about the rotation axis, which runs along it on the female beam's lap face,
    and swings out of the pocket. It stops a little past the turn which frees it."""
    return {joint.male_beam: Swing(joint.rotation_axis, joint.rotation_radius, max_angle=joint.release_angle + 30.0)}


def along_main_axis(joint, away):
    """Butt and step joints: the main beam slides out along its own axis."""
    main = joint.elements[0]
    return {main: away[main]}


def off_the_cross_face(joint, away):
    """Tenons: the tenon is square to the cross beam's face at any angle between the beams, so it comes out along that face's normal."""
    return {joint.main_beam: joint.cross_beam.ref_sides[joint.cross_beam_ref_side_index].normal}


def apart_from_the_lap(joint, away):
    """Laps: both beams move off the lap, along the normal of beam b's lap face."""
    beam_a, beam_b = joint.elements
    normal = beam_b.ref_sides[joint.ref_side_index_b].normal
    return {beam_a: normal, beam_b: -normal}


def out_of_the_dovetail(joint, away):
    """Dovetail: the tenon slides out through the open face of the dovetail mortise; pulling it along the main beam is what a dovetail prevents."""
    return {joint.main_beam: joint.main_beam.ref_sides[joint.main_beam_ref_side_index].normal}


def off_the_seat(joint, away):
    """Birdsmouth: the rafter lifts off both faces of the cross beam it sits on."""
    normal = Vector(0, 0, 0)
    for index in joint.cross_ref_side_indices:
        normal += joint.cross_beam.ref_sides[index].normal
    return {joint.main_beam: normal}


def out_of_the_notch(joint, away):
    """Notch: the notched beam lifts off the solid beam, away from the face the notch is cut into."""
    normal = joint.notch_beam.ref_sides[joint.main_ref_side_index].normal
    return {joint.notch_beam: -normal, joint.solid_beam: normal}


def apart_from_the_scarf(joint, away):
    """Scarf: the two halves separate across the scarf, along the normal of the main beam's reference side."""
    normal = joint.main_beam.ref_sides[joint.main_beam_ref_side_index].normal
    return {joint.main_beam: normal, joint.cross_beam: -normal}


class JointSpec(object):
    """A joint type offered in the explorer.

    Parameters
    ----------
    name : str
        The name in the dropdown.
    cls : type
        The joint class.
    topology : str
        One of "L", "T", "X", "I" or "Y": how the beams are laid out.
    params : list(:class:`Param`)
        The arguments of the joint's constructor that get a widget.
    beams : dict, optional
        Overrides of the beam settings this joint needs to work (e.g. a step joint needs an inclined strut).
    roles : tuple(str), optional
        The names of the beams, in the order the joint takes them.
    insertion : callable, optional
        One of the insertion rules above, used to explode the joint. Without one, the beams move apart along their
        own axes.

    """

    def __init__(self, name, cls, topology, params=(), beams=None, roles=("main_beam", "cross_beam"), insertion=None):
        self.name = name
        self.cls = cls
        self.topology = topology
        self.params = list(params)
        self.beams = beams or {}
        self.roles = roles
        self.insertion = insertion

    @property
    def description(self):
        """The first paragraph of the joint's docstring."""
        doc = (self.cls.__doc__ or "").strip()
        return " ".join(line.strip() for line in doc.split("\n\n")[0].splitlines())


AB = ("beam_a", "beam_b")

JOINTS = [
    # LButtJoint passes force_pocket and conical_tool on to ButtJoint through its **kwargs
    JointSpec("L-Butt", LButtJoint, "L", [MILL_DEPTH, toggle("modify_cross", "Modify cross beam", True)] + POCKET, insertion=along_main_axis),
    JointSpec("L-Miter", LMiterJoint, "L", [toggle("cutoff", "Cutoff"), toggle("ref_side_miter", "Miter on ref. sides"), toggle("clean", "Cleaning cuts")], roles=AB),
    JointSpec("L-Lap", LLapJoint, "L", LAP, roles=AB, insertion=apart_from_the_lap),
    JointSpec(
        "L-French Ridge Lap",
        LFrenchRidgeLapJoint,
        "L",
        [LAP[0], length("drillhole_diam", "Drill hole diameter", 40.0, default=0.0, zero_is_none=True)],
        roles=AB,
        insertion=apart_from_the_lap,
    ),
    JointSpec("L-Tenon Mortise", LTenonMortiseJoint, "L", [toggle("modify_cross", "Modify cross beam")] + TENON, insertion=off_the_cross_face),
    JointSpec("T-Butt", TButtJoint, "T", [MILL_DEPTH] + POCKET, insertion=along_main_axis),
    # with the main beam tilted, no straight move takes a T-Lap apart: each notch is cut square to its own beam
    JointSpec("T-Lap", TLapJoint, "T", LAP, insertion=apart_from_the_lap),
    JointSpec("T-Birdsmouth", TBirdsmouthJoint, "T", [MILL_DEPTH], beams={"tilt": 30.0}, insertion=off_the_seat),
    JointSpec("T-Dovetail", TDovetailJoint, "T", DOVETAIL, insertion=out_of_the_dovetail),
    JointSpec(
        "T-Step",
        TStepJoint,
        "T",
        [
            choice("step_shape", "Step shape", STEP_SHAPES, default=StepShapeType.STEP),
            length("step_depth", "Step depth", 100.0),  # 0 for shapes without a step, the joint then uses its default
            length("heel_depth", "Heel depth", 100.0),  # 0 for shapes without a heel, idem
            length("tenon_mortise_height", "Tenon height (0 = none)", 100.0, default=0.0, zero_is_none=True),
        ],
        beams={"angle": 45.0},
        insertion=along_main_axis,
    ),
    JointSpec("T-Tenon Mortise", TTenonMortiseJoint, "T", TENON, insertion=off_the_cross_face),
    # the tenon curls out of a face of the main beam parallel to the plane of both beams: the main beam must not be
    # tilted out of it. At an angle, its end is housed in the cross beam.
    JointSpec(
        "T-Rotational Tenon Mortise",
        TRotationalTenonMortiseJoint,
        "T",
        ROTATIONAL_TENON,
        beams={"tilt": 0.0},
        insertion=about_the_rotation_axis,
    ),
    JointSpec("X-Lap", XLapJoint, "X", LAP, roles=AB, insertion=apart_from_the_lap),
    JointSpec("X-Notch", XNotchJoint, "X", beams={"offset": 120.0}, roles=("notch_beam", "solid_beam"), insertion=out_of_the_notch),
    # the beams must cross at right angles, the male beam within the female beam's height: starts square, as in the
    # Grasshopper definition the joint comes from
    JointSpec(
        "X-Rotational Lap",
        XRotationalLapJoint,
        "X",
        ROTATIONAL_LAP,
        beams={"main_width": 100.0, "main_height": 100.0, "cross_width": 100.0, "cross_height": 100.0, "angle": 90.0, "offset": 0.0},
        roles=("male_beam", "female_beam"),
        insertion=about_the_lap_axis,
    ),
    JointSpec(
        "I-Simple Scarf",
        ISimpleScarf,
        "I",
        [
            length("length", "Scarf length", 800.0, minimum=10.0),
            length("depth_ref_side", "Depth on ref. side", 150.0, minimum=1.0),
            length("depth_opp_side", "Depth on opp. side", 150.0, minimum=1.0),
            integer("num_drill_hole", "Drill holes", 0, 2, 0),
            length("drill_hole_diam", "Drill hole diameter", 40.0, minimum=5.0, default=20.0),
            integer("ref_side_index", "Ref. side index", 0, 3, 0),
        ],
        insertion=apart_from_the_scarf,
    ),
    JointSpec("Y-Butt", YButtJoint, "Y", [MILL_DEPTH], roles=("main_beam", "cross_beam_a", "cross_beam_b")),
    JointSpec("Y-Ball Node", BallNodeJoint, "Y", [length("ball_diameter", "Ball diameter", 300.0, minimum=20.0)], roles=("beam_1", "beam_2", "beam_3")),
]

# ==========================================================================
# Beams
# ==========================================================================

ARM = 800.0  # length of a beam from the joint to its free end
NODE = Point(0, 0, 0)
UP = Vector(0, 0, 1)

TOPOLOGY_NAMES = {"L": "L topology", "T": "T topology", "X": "X topology", "I": "I topology", "Y": "Y topology"}


def beam_params(topology):
    """The settings of the beams that make up a topology."""
    params = [
        length("main_width", "Main beam width", 300.0, minimum=20.0, default=80.0, step=5.0),
        length("main_height", "Main beam height", 400.0, minimum=20.0, default=160.0, step=5.0),
        length("cross_width", "Other beam(s) width", 300.0, minimum=20.0, default=80.0, step=5.0),
        length("cross_height", "Other beam(s) height", 400.0, minimum=20.0, default=160.0, step=5.0),
    ]
    if topology in ("L", "T", "X"):
        params.append(angle("angle", "Angle between beams", 20.0, 160.0, default=90.0))
    if topology == "T":
        params.append(angle("tilt", "Main beam tilt", -60.0, 60.0, default=0.0))
    if topology == "X":
        params.append(length("offset", "Vertical offset", minimum=-300.0, maximum=300.0, default=0.0, step=5.0))
    if topology == "Y":
        params.append(angle("angle", "Branch angle", 60.0, 170.0, default=120.0))
    return params


def direction(angle, tilt=0.0):
    """A unit vector at `angle` degrees from the X axis in the XY plane, tilted `tilt` degrees out of it."""
    a, t = math.radians(angle), math.radians(tilt)
    return Vector(math.cos(a) * math.cos(t), math.sin(a) * math.cos(t), math.sin(t))


def beam_layout(topology, settings):
    """Lays out the centerlines of the beams of a topology.

    Returns
    -------
    list(tuple(:class:`~compas.geometry.Line`, float, float, :class:`~compas.geometry.Vector`))
        Per beam, in the order the joint takes them: centerline, width, height and the direction in which the
        beam moves away from the joint when the view is exploded.

    """
    main = settings["main_width"], settings["main_height"]
    other = settings["cross_width"], settings["cross_height"]
    x = Vector(1, 0, 0)
    zero = Vector(0, 0, 0)

    if topology == "L":
        d = direction(settings["angle"])
        return [(Line(NODE, NODE + d * ARM), *main, d), (Line(NODE, NODE + x * ARM), *other, x)]

    if topology == "T":
        d = direction(settings["angle"], settings["tilt"])
        cross = Line(NODE - x * ARM * 0.75, NODE + x * ARM * 0.75)
        return [(Line(NODE + d * ARM, NODE), *main, d), (cross, *other, zero)]

    if topology == "X":
        offset = UP * settings["offset"]
        d = direction(settings["angle"])
        side = UP if settings["offset"] >= 0 else -UP
        top = Line(NODE + offset - d * ARM * 0.75, NODE + offset + d * ARM * 0.75)
        bottom = Line(NODE - x * ARM * 0.75, NODE + x * ARM * 0.75)
        return [(top, *main, side), (bottom, *other, -side)]

    if topology == "I":
        return [(Line(NODE - x * ARM, NODE), *main, -x), (Line(NODE, NODE + x * ARM), *other, x)]

    if topology == "Y":
        branches = [direction(90.0), direction(90.0 + settings["angle"]), direction(90.0 - settings["angle"])]
        dims = [main, other, other]
        return [(Line(NODE + d * ARM, NODE), *dim, d) for d, dim in zip(branches, dims)]

    raise ValueError("Unknown topology: {}".format(topology))


# ==========================================================================
# UI components
# ==========================================================================


class RangeSlider(Slider):
    """A compact slider whose range survives floating point steps (e.g. 0.95 / 0.05 -> 18.999...).

    The range is shown as a tooltip instead of below the slider, so that more sliders fit in the dock.

    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.slider.setTickPosition(QSlider.NoTicks)
        self._min_label.hide()
        self._max_label.hide()
        self.layout.setContentsMargins(9, 3, 9, 3)
        self.layout.setSpacing(2)
        self.widget.setToolTip("{} to {}".format(self.min_val, self.max_val))

    @property
    def _scaled_min_val(self):
        return int(round(self.min_val / self.step))

    @property
    def _scaled_max_val(self):
        return int(round(self.max_val / self.step))


class ComboBox(BoundComponent):
    """A labelled dropdown bound to a key of a dict, like the viewer's own sliders and toggles.

    Parameters
    ----------
    obj : dict
        The dict holding the value.
    attr : str
        The key of the value.
    items : list(tuple(str, object))
        The (text, value) pairs to choose from. An item of (None, None) inserts a separator.
    title : str, optional
        The label in front of the dropdown.
    action : callable, optional
        Called with the component and the new value when the user picks an item.

    """

    def __init__(self, obj, attr, items, title=None, action=None):
        super().__init__(obj, attr, action=action, watch_interval=None)
        self._updating = False
        layout = QHBoxLayout()
        layout.setContentsMargins(9, 4, 9, 4)
        self.label = QLabel("{}:".format(title)) if title else None
        if self.label is not None:
            layout.addWidget(self.label)
        self.combo = QComboBox()
        for text, value in items:
            if text is None:
                self.combo.insertSeparator(self.combo.count())
            else:
                self.combo.addItem(text, value)
        layout.addWidget(self.combo, 1)
        self.widget.setLayout(layout)
        self.sync_from_bound_object(self.get_attr())
        self.combo.currentIndexChanged.connect(self.on_index_changed)

    def on_index_changed(self, index):
        if not self._updating:
            self.on_value_changed(self.combo.itemData(index))

    def set_items(self, items):
        """Replaces the items, keeping the bound value selected, without calling the action."""
        self._updating = True
        try:
            self.combo.clear()
            for text, value in items:
                if text is None:
                    self.combo.insertSeparator(self.combo.count())
                else:
                    self.combo.addItem(text, value)
        finally:
            self._updating = False
        self.sync_from_bound_object(self.get_attr())

    def sync_from_bound_object(self, value):
        self._updating = True
        try:
            index = self.combo.findData(value)
            if index >= 0:
                self.combo.setCurrentIndex(index)
        finally:
            self._updating = False


class Label(Component):
    """A block of (rich) text."""

    def __init__(self, text="", style=None):
        super().__init__()
        self.widget = QLabel(text)
        self.widget.setWordWrap(True)
        self.widget.setTextFormat(Qt.RichText)
        self.widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.widget.setStyleSheet(style or "padding: 4px 9px;")

    @property
    def text(self):
        return self.widget.text()

    @text.setter
    def text(self, value):
        self.widget.setText(value)


def heading(text):
    return Label(text, style="font-weight: bold; font-size: 13px; padding: 14px 9px 2px 9px; border-bottom: 1px solid #bbbbbb;")


# ==========================================================================
# Sections from a file
# ==========================================================================


def read_sections(path):
    """The sections in a file, as (name, points) pairs in its order.

    The file is JSON: ``{"sections": [{"name": "Chevron", "points": [[x, y], ...]}, ...]}``, as
    ``examples/Grasshopper/rotational_lap_sections.py`` writes it, called from a Grasshopper component.

    """
    with open(path, encoding="utf-8") as stream:
        data = json.load(stream)
    sections = []
    for entry in data["sections"]:
        sections.append((str(entry["name"]), [[float(point[0]), float(point[1])] for point in entry["points"]]))
    return sections


class SectionFile(object):
    """Watches a file of sections, and calls `loaded` with them when it is written, or `failed` with a message when it
    can't be read.

    Writers often replace a file instead of writing into it, which ends the watch on it: the folder is watched too, and
    the file again whenever it is back. Bursts of changes are read once, when they have settled.

    """

    def __init__(self, path, loaded, failed):
        self.path = os.path.abspath(path)
        self.loaded = loaded
        self.failed = failed
        self.watcher = QFileSystemWatcher()
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.load)
        self.watcher.fileChanged.connect(self.timer.start)
        self.watcher.directoryChanged.connect(self.timer.start)
        self._watch()

    @property
    def name(self):
        return os.path.basename(self.path)

    def _watch(self):
        watched = set(os.path.normcase(os.path.normpath(path)) for path in self.watcher.files() + self.watcher.directories())
        for path, exists in ((os.path.dirname(self.path), os.path.isdir), (self.path, os.path.isfile)):
            if exists(path) and os.path.normcase(path) not in watched:
                self.watcher.addPath(path)

    def load(self):
        self._watch()
        if not os.path.isfile(self.path):
            self.failed("waiting for {}".format(self.path))
            return
        try:
            sections = read_sections(self.path)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:  # e.g. caught halfway through a write
            self.failed("can't read {}: {}".format(self.name, error))
            return
        self.loaded(sections)


class SectionCanvas(QWidget):
    """Draws a section as the joint reads it: stretched to a square, X towards the hook on the right, Y along the male
    beam upwards."""

    def __init__(self):
        super().__init__()
        self.points = RECTANGLE
        self.failed = False
        self.through = []  # the bands of the section's Y, normalized, which reach through the female beam
        self.setMinimumHeight(150)

    def sizeHint(self):
        return QSize(300, 150)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        text = self.palette().color(QPalette.WindowText)
        font = painter.font()
        font.setPointSizeF(8.0)
        painter.setFont(font)

        side = self.height() - 30.0
        left, top = (self.width() - side) / 2.0, 6.0
        pen = QPen(QColor("#999999"))
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.drawRect(QRectF(left, top, side, side))

        xs, ys = [point[0] for point in self.points], [point[1] for point in self.points]
        dx, dy = (max(xs) - min(xs)) or 1.0, (max(ys) - min(ys)) or 1.0
        corners = [QPointF(left + side * (x - min(xs)) / dx, top + side * (1.0 - (y - min(ys)) / dy)) for x, y in zip(xs, ys)]
        painter.setBrush(QColor(TEAL_PALE.hex))
        painter.setPen(QPen(QColor(ERROR_COLOR if self.failed else EDGE_COLOR.hex), 2.0 if self.failed else 1.5))
        painter.drawPolygon(QPolygonF(corners))
        if self.through:
            # the outer segments of an extended lap hatched, and dashed where they meet the middle one
            outline = QPainterPath()
            outline.addPolygon(QPolygonF(corners))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(TEAL.hex), Qt.BDiagPattern))
            for t0, t1 in self.through:
                band = QPainterPath()
                band.addRect(QRectF(left - 1.0, top + side * (1.0 - t1), side + 2.0, side * (t1 - t0)))
                painter.drawPath(outline.intersected(band))
            pen = QPen(QColor(TEAL.hex), 1.0)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            for t in sorted(set(t for band in self.through for t in band) - {0.0, 1.0}):
                painter.drawLine(QPointF(left - 6.0, top + side * (1.0 - t)), QPointF(left + side + 6.0, top + side * (1.0 - t)))
            painter.setPen(QPen(QColor(ERROR_COLOR if self.failed else EDGE_COLOR.hex), 2.0 if self.failed else 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawPolygon(QPolygonF(corners))
        painter.setBrush(QColor(EDGE_COLOR.hex))
        for corner in corners:
            painter.drawEllipse(corner, 2.0, 2.0)

        painter.setPen(text)
        below = QRectF(left - 60.0, top + side + 3.0, side + 120.0, 18.0)
        painter.drawText(below, Qt.AlignLeft | Qt.AlignTop, "     far end")
        painter.drawText(below, Qt.AlignRight | Qt.AlignTop, "hook, by the axis \u2192     ")
        painter.save()
        painter.translate(left - 6.0, top + side)
        painter.rotate(-90.0)
        painter.drawText(QRectF(0.0, -16.0, side, 16.0), Qt.AlignLeft | Qt.AlignBottom, "along the male beam \u2192")
        painter.restore()
        painter.end()


class SectionPreview(Component):
    """The outline of the section picked, and a line on where the sections come from."""

    def __init__(self):
        super().__init__()
        self.widget = QWidget()
        layout = QVBoxLayout()
        layout.setContentsMargins(9, 2, 9, 6)
        layout.setSpacing(2)
        self.canvas = SectionCanvas()
        layout.addWidget(self.canvas)
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        self.caption.setTextFormat(Qt.RichText)
        self.caption.setStyleSheet("font-size: 11px;")
        layout.addWidget(self.caption)
        self.widget.setLayout(layout)

    def show(self, points, failed, caption, through=None):
        self.canvas.points = points or RECTANGLE
        self.canvas.failed = failed
        self.canvas.through = through or []
        self.canvas.update()
        self.caption.setText(caption)


# ==========================================================================
# The explorer
# ==========================================================================

# ==========================================================================
# Graphic style
# ==========================================================================
#
# As in the figures of the papers on these joints: near-white clay solids, lit from above and a little darker towards
# the ground, on a soft shadow, with ink edges and dashed hidden ones; magenta numbers and rotation axis, teal for what
# turns about it.

INK = Color.from_hex("#1d1d1b")
HIDDEN_INK = Color.from_hex("#3c3c3b")
GREY = Color.from_hex("#9d9d9c")
MAGENTA = Color.from_hex("#e8196c")
TEAL = Color.from_hex("#189494")
TEAL_PALE = Color.from_hex("#d3ebeb")

BEAM_TINTS = [Color(1.0, 1.0, 1.0), Color(0.905, 0.955, 0.955), Color(0.97, 0.915, 0.935)]  # the clay of each beam
EDGE_COLOR = INK
FASTENER_TINT = Color(0.8, 0.8, 0.8)
AXIS_COLOR = MAGENTA
CIRCLE_COLOR = TEAL
NUMBER_COLOR = MAGENTA
NUMBER_HEIGHT = 40  # pixels
# a bold sans serif for the numbers where there is one, else the viewer's own
BOLD_FONTS = ("C:/Windows/Fonts/arialbd.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
NUMBER_FONT = next((path for path in BOLD_FONTS if os.path.exists(path)), None)
PROCESSING_COLORS = [Color.from_hex(c) for c in ("#e8196c", "#189494", "#730932", "#72bcbc", "#f08cb4", "#0e5f5f", "#9d9d9c", "#b4447a")]
PROCESSING_FILL = 0.55  # how far towards white the volume of a processing is filled, its edges in the full colour
ERROR_COLOR = "#e5533d"  # readable on the viewer's light and dark themes

# dash and gap lengths along a line [mm]
CENTERLINE_OVERSHOOT = 0.4  # past the ends of a beam, in beam heights
DASHED = (10.0, 7.0)
DASH_DOT = (28.0, 7.0, 1.5, 7.0)

# each vector points towards its light: the one which shades the solids comes from above the viewer's left shoulder,
# the one they cast their shadow along from behind them, at the opening view, as in the figures
SHADE_LIGHT = (0.485, -0.237, 0.85)
SHADES = (0.84, 1.0)  # the shade of a face turned away from the light, and of one facing it
GRADIENT = 0.06  # how much darker a solid is at its bottom than at its top
SHADOW_CASTS = (((-0.3, 0.14, 1.0), 0.3, 0.45), ((0.0, 0.0, 1.0), 0.32, 0.12))  # light, weight, blur [beam heights]
SHADOW_GREY = 0.42
SHADOW_RESOLUTION = 160  # grid points along each side of the ground under the shadow


class Drawing(Data):
    """Geometry in the viewer's own terms: triangles and line segments, with a colour for each of their points.

    Parameters
    ----------
    faces : tuple, optional
        The positions (n, 3), RGBA colours (n, 4) and triangles (m, 3) of the faces, the triangles counterclockwise
        seen from the outside.
    lines : tuple, optional
        The positions (2k, 3), RGBA colours (2k, 4) and segments (k, 2) of the lines.
    two_sided : bool, optional
        Whether the faces are also seen from behind.

    """

    def __init__(self, faces=None, lines=None, two_sided=True, name=None):
        super(Drawing, self).__init__(name=name)
        self.faces = faces
        self.lines = lines
        self.two_sided = two_sided
        self.normals = None  # of the clay of a solid, to shade it again when it turns, see `clay`
        self.tint = None

    @property
    def __data__(self):
        return {}


class DrawingObject(ViewerSceneObject):
    """Hands a :class:`Drawing` to the viewer as it is."""

    def _read_lines_data(self):
        return self.item.lines

    def _read_frontfaces_data(self):
        return self.item.faces

    def _read_backfaces_data(self):
        if self.item.faces is None or not self.item.two_sided:
            return None
        positions, colors, triangles = self.item.faces
        return positions, colors, triangles[:, ::-1]


class Ground(Drawing):
    """The ground the solids stand on, white but for their shadow: it can't be picked, and is seen from above only."""


class GroundObject(DrawingObject):
    def init(self):
        super(GroundObject, self).init()
        self.viewer.scene.instance_colors.pop(self.instance_color.rgb255, None)  # a click on it picks nothing


def register_drawing():
    register_scene_objects()  # the plugins first: they are only collected while nothing else is registered
    register(Drawing, DrawingObject, context="Viewer")
    register(Ground, GroundObject, context="Viewer")


def rgba(color, count):
    return np.tile(np.array(color.rgba, dtype=float), (count, 1))


def clay_colors(vertices, normals, tint):
    """The colour of each vertex of a clay solid: lighter the more it faces the light, which lights a face from straight
    above in full, and darker towards its bottom."""
    light = np.array(SHADE_LIGHT, dtype=float)
    light /= np.linalg.norm(light)
    lit = np.clip(normals.dot(light) / light[2], 0.0, 1.0)
    shade = SHADES[0] + (SHADES[1] - SHADES[0]) * lit
    z = vertices[:, 2]
    if z.max() - z.min() > 1e-9:
        shade = shade * (1.0 - GRADIENT * (1.0 - (z - z.min()) / (z.max() - z.min())))
    colors = np.ones((len(vertices), 4))
    colors[:, :3] = np.clip(shade[:, None] * np.array(tint.rgb, dtype=float)[None, :], 0.0, 1.0)
    return colors


def clay(brep, tint, linecolor=INK):
    """A solid in clay, with its edges.

    The tessellation of a Brep gives each of its faces vertices of their own, so the normal of a vertex, the average of
    the triangles around it, is smooth across a curved face and keeps the edges between faces sharp."""
    mesh, boundaries = brep.to_tesselation(TOL.lineardeflection)
    vertices, triangles = mesh.to_vertices_and_faces(triangulated=True)
    vertices = np.array(vertices, dtype=float).reshape(-1, 3)
    triangles = np.array(triangles, dtype=int).reshape(-1, 3)
    corners = vertices[triangles]
    areas = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])  # normals, as long as twice the area
    normals = np.zeros_like(vertices)
    np.add.at(normals, triangles.ravel(), np.repeat(areas, 3, axis=0))
    lengths = np.linalg.norm(normals, axis=1)
    normals /= np.where(lengths > 1e-12, lengths, 1.0)[:, None]

    segments = [[a, b] for polyline in boundaries for a, b in zip(polyline.points, polyline.points[1:])]
    drawing = Drawing(faces=(vertices, clay_colors(vertices, normals, tint), triangles), lines=strokes(segments, linecolor))
    drawing.normals, drawing.tint = normals, tint
    return drawing


def reshade(drawing, transformation):
    """Shades the clay of a solid for where `transformation` takes it, e.g. a turn which brings its top to the side."""
    matrix = np.array(transformation.matrix, dtype=float)
    vertices, _, triangles = drawing.faces
    moved = vertices.dot(matrix[:3, :3].T) + matrix[:3, 3]
    normals = drawing.normals.dot(matrix[:3, :3].T)
    drawing.faces = (vertices, clay_colors(moved, normals, drawing.tint), triangles)


def dashes(start, end, pattern):
    """The dashes of a line from `start` to `end`, along a pattern of dash and gap lengths which starts at `start`."""
    start, end = np.asarray(start, dtype=float), np.asarray(end, dtype=float)
    length = np.linalg.norm(end - start)
    if length < 1e-9:
        return []
    direction = (end - start) / length
    pieces, position, index = [], 0.0, 0
    while position < length:
        step = pattern[index % len(pattern)]
        if index % 2 == 0:
            pieces.append((start + direction * position, start + direction * min(position + step, length)))
        position += step
        index += 1
    return pieces


def strokes(segments, color, pattern=None):
    """Line segments (pairs of points) in one colour, dashed along `pattern` if given."""
    pieces = [piece for a, b in segments for piece in dashes(a, b, pattern)] if pattern else segments
    positions = np.array(pieces, dtype=float).reshape(-1, 3)
    return positions, rgba(color, len(positions)), np.arange(len(positions)).reshape(-1, 2)


def polyline_segments(points):
    return list(zip(points[:-1], points[1:]))


def convex_hull(points):
    """The convex hull of 2D points, counterclockwise (Andrew's monotone chain)."""
    points = sorted(set(map(tuple, np.round(points, 9))))
    if len(points) < 3:
        return points

    def half(sequence):
        hull = []
        for point in sequence:
            while len(hull) >= 2 and (hull[-1][0] - hull[-2][0]) * (point[1] - hull[-2][1]) - (hull[-1][1] - hull[-2][1]) * (point[0] - hull[-2][0]) <= 0:
                hull.pop()
            hull.append(point)
        return hull

    lower, upper = half(points), half(reversed(points))
    return lower[:-1] + upper[:-1]


def shadow(solids, size, floor):
    """The soft shadow of `solids` (the corners of each, model coordinates) on the ground under them and below `floor`,
    as faces: white, the background, where the shadow fades out.

    Each cast, along its light, blurred by its share of `size`, adds its weight. The ground is opaque: with the
    viewer's blending, a see-through one would make the window see-through where the shadow is light."""
    corners = np.array(solids, dtype=float).reshape(len(solids), -1, 3)
    ground = min(corners[:, :, 2].min(), floor) - 0.5
    casts = []
    for light, weight, blur in SHADOW_CASTS:
        light = np.array(light, dtype=float)
        flat = corners[:, :, :2] - light[None, None, :2] * ((corners[:, :, 2] - ground) / light[2])[:, :, None]
        casts.append((flat, weight, blur * size))
    reach = 3.0 * max(sigma for _, _, sigma in casts)
    every = np.concatenate([flat.reshape(-1, 2) for flat, _, _ in casts])
    (x0, y0), (x1, y1) = every.min(axis=0) - reach, every.max(axis=0) + reach

    n = SHADOW_RESOLUTION
    xs, ys = np.linspace(x0, x1, n), np.linspace(y0, y1, n)
    gx, gy = np.meshgrid(xs, ys)  # rows along y
    darkness = np.zeros((n, n))
    for flat, weight, sigma in casts:
        mask = np.zeros((n, n), dtype=bool)
        for outline in flat:
            hull = convex_hull(outline)
            if len(hull) < 3:
                continue
            inside = np.ones((n, n), dtype=bool)
            for (ax, ay), (bx, by) in zip(hull, hull[1:] + hull[:1]):
                inside &= (bx - ax) * (gy - ay) - (by - ay) * (gx - ax) >= 0.0
            mask |= inside
        cell = ((y1 - y0) / (n - 1), (x1 - x0) / (n - 1))
        darkness += weight * gaussian_filter(mask.astype(float), sigma=(sigma / cell[0], sigma / cell[1]), mode="constant")

    positions = np.column_stack([gx.ravel(), gy.ravel(), np.full(n * n, ground)])
    colors = np.ones((n * n, 4))
    colors[:, :3] = 1.0 - (1.0 - SHADOW_GREY) * np.clip(darkness.ravel(), 0.0, 1.0)[:, None]
    index = np.arange(n * n).reshape(n, n)
    a, b, c, d = index[:-1, :-1].ravel(), index[:-1, 1:].ravel(), index[1:, 1:].ravel(), index[1:, :-1].ravel()
    triangles = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])  # counterclockwise from above
    return positions, colors, triangles


class JointExplorer(object):
    """Holds the state of the explorer, builds the side dock and redraws the joint.

    Parameters
    ----------
    viewer : :class:`compas_viewer.Viewer`
        The viewer to draw in.
    joint_name : str
        The name of the joint to start with.
    sections_path : str, optional
        A file of sections for the rotational lap to offer besides the presets, watched for changes.

    """

    def __init__(self, viewer, joint_name, sections_path=None):
        register_drawing()
        self.viewer = viewer
        self.state = {"joint": joint_name}
        self.beam_settings = {}
        self.joint_values = {}
        self.auto = set()  # names of the joint parameters left to the joint
        self.display = {"explode": 120.0, "show_blanks": False, "show_centerlines": False, "show_processings": False}
        self.spec = None
        self.joint = None
        self.model = None
        self.layout = []
        self.objects = []  # (scene object, explode direction)
        self.shadow = None  # the scene object of the shadow, and the corners of the solids which cast it, with their motions
        self.processings = {}  # per index of a beam: [(feature, color, pieces in model coordinates, error)]
        self.param_widgets = {}
        self.section_preview = None
        self.file_sections = {}  # name: points, of the sections read from `section_file`
        self.section_note = ""

        self.rebuild_timer = QTimer()
        self.rebuild_timer.setSingleShot(True)
        self.rebuild_timer.setInterval(40)  # coalesce slider drags into one rebuild
        self.rebuild_timer.timeout.connect(self.rebuild)

        self._build_dock()
        self.section_file = None
        if sections_path:
            self.section_file = SectionFile(sections_path, self.on_sections, self.on_sections_failed)
            self.section_file.load()
        self.select_joint(joint_name)

    # ----------------------------------------------------------------------
    # side dock
    # ----------------------------------------------------------------------

    def _build_dock(self):
        dock = self.viewer.ui.sidedock
        dock.widget.setWindowTitle("Joint Explorer")
        dock.widget.setMinimumWidth(340)

        items = []  # grouped by topology, with a separator in between
        for previous, spec in zip([None] + JOINTS[:-1], JOINTS):
            if previous is not None and previous.topology != spec.topology:
                items.append((None, None))
            items.append((spec.name, spec.name))

        dock.add(heading("Joint"))
        dock.add(ComboBox(self.state, "joint", items, title="Type", action=lambda component, name: self.select_joint(name)))
        self.description = Label(style="padding: 2px 9px 4px 9px; font-size: 11px;")
        dock.add(self.description)
        self.info = Label(style="padding: 6px 9px;")
        dock.add(self.info)
        dock.add(Button(text="Copy code", tooltip="Copy a script that rebuilds this joint to the clipboard", action=self.copy_code))

        dock.add(heading("Joint parameters"))
        self.param_container = Container()
        dock.add(self.param_container)
        dock.add(Button(text="Reset joint parameters", tooltip="Hand the parameters back to the joint", action=self.reset_joint_params))

        dock.add(heading("Display"))
        dock.add(RangeSlider(self.display, "explode", title="Explode [mm]", min_val=0.0, max_val=400.0, step=5.0, action=self.on_explode, watch_interval=None))
        for name, title in (("show_blanks", "Ghost uncut blanks"), ("show_centerlines", "Show centerlines"), ("show_processings", "Show BTLx processings")):
            toggle_ = BooleanToggle(self.display, name, title=title, action=lambda component, value: self.rebuild())
            toggle_.stop_watching()
            dock.add(toggle_)

        dock.add(heading("Beams"))
        self.beam_container = Container()
        dock.add(self.beam_container)

    def _make_widget(self, param, values, action):
        if param.kind == "bool":
            component = BooleanToggle(values, param.name, title=param.label, action=action)
            component.stop_watching()
            return component
        if param.kind == "choice":
            return ComboBox(values, param.name, [(c, c) for c in param.choices], title=param.label, action=action)  # None, None: a separator
        return RangeSlider(values, param.name, title=param.label, min_val=param.minimum, max_val=param.maximum, step=param.step, action=action, watch_interval=None)

    def _fill(self, container, params, values, action):
        for child in container.children:
            if isinstance(child, BoundComponent):
                child.stop_watching()
        container.reset()
        widgets = {}
        for param in params:
            widget = self._make_widget(param, values, lambda component, value, param=param: action(param, value))
            container.add(widget)
            widgets[param.name] = widget
        return widgets

    def _mark_auto(self, param):
        """Shows on a widget whether its value is picked by the joint."""
        widget = self.param_widgets.get(param.name)
        text = "{} (auto):".format(param.label) if param.name in self.auto else "{}:".format(param.label)
        if isinstance(widget, Slider):
            widget.value_label.setText(text)
        elif isinstance(widget, ComboBox) and widget.label is not None:
            widget.label.setText(text)

    def _set_widget(self, param, value):
        """Shows `value` on the widget of `param` without triggering its action."""
        widget = self.param_widgets.get(param.name)
        if widget is None:
            return
        if param.kind == "bool":
            widget.checkbox.blockSignals(True)
            widget.checkbox.setChecked(value)
            widget.checkbox.blockSignals(False)
        else:
            widget.sync_from_bound_object(round(value, 2) if isinstance(value, float) else value)

    # ----------------------------------------------------------------------
    # state changes
    # ----------------------------------------------------------------------

    def select_joint(self, name):
        previous = self.spec
        self.spec = next(spec for spec in JOINTS if spec.name == name)
        self.description.text = "<b>{}</b> &middot; {}<br>{}".format(self.spec.cls.__name__, TOPOLOGY_NAMES[self.spec.topology], self.spec.description)

        # beam sizes carry over, the layout of the beams starts over when the topology changes, and what a joint set for
        # itself (e.g. the birdsmouth's tilt) goes back to its default when another joint is picked
        topology_changed = previous is None or previous.topology != self.spec.topology
        overridden_before = set(previous.beams) if previous is not None else set()
        for param in beam_params(self.spec.topology):
            if param.name.startswith(("main_", "cross_")) and param.name in self.beam_settings:
                continue
            if topology_changed or param.name not in self.beam_settings or param.name in overridden_before:
                self.beam_settings[param.name] = param.default
        self.beam_settings.update(self.spec.beams)
        self._fill(self.beam_container, beam_params(self.spec.topology), self.beam_settings, self.on_beam_changed)

        self.joint_values = {}
        self.reset_joint_params(rebuild=False)
        self.param_widgets = self._fill(self.param_container, self.spec.params, self.joint_values, self.on_param_changed)
        self.section_preview = None
        if SECTION in self.spec.params:
            self.section_preview = SectionPreview()
            self.param_container.add(self.section_preview)
        if not self.spec.params:
            self.param_container.display_text("This joint has no parameters.")
        for param in self.spec.params:
            self._mark_auto(param)
        self.rebuild()

    def reset_joint_params(self, rebuild=True):
        self.auto = set(param.name for param in self.spec.params if param.is_auto)
        for param in self.spec.params:
            self.joint_values[param.name] = param.placeholder if param.is_auto else param.default
        if rebuild:
            for param in self.spec.params:
                self._set_widget(param, self.joint_values[param.name])
                self._mark_auto(param)
            self.rebuild()

    def on_beam_changed(self, param, value):
        self.rebuild_timer.start()

    def on_param_changed(self, param, value):
        if param.name in self.auto:
            self.auto.discard(param.name)
            self._mark_auto(param)
        self.rebuild_timer.start()

    def on_sections(self, sections):
        """Offers the sections read from the file besides the presets, and shows the one that changed or is new, if
        any: the one being drawn."""
        named = {}
        for name, points in sections:
            unique, count = name, 1
            while unique in SECTIONS or unique in named:
                count += 1
                unique = "{} ({})".format(name, count)
            named[unique] = points
        changed = [name for name, points in named.items() if self.file_sections.get(name) != points]
        self.file_sections = named
        SECTION.choices = list(SECTIONS) + ([None] + list(named) if named else [])
        SECTION.mapping = dict(SECTIONS, **named)
        SECTION.default = next(iter(named), "Rectangle")
        self.section_note = "{} section(s) from <b>{}</b>, read at {}".format(len(named), self.section_file.name, time.strftime("%H:%M:%S"))
        if self.spec is None or SECTION not in self.spec.params:
            return  # picked up when the rotational lap is selected
        widget = self.param_widgets[SECTION.name]
        widget.set_items([(choice_, choice_) for choice_ in SECTION.choices])
        current = self.joint_values[SECTION.name]
        target = changed[0] if changed else (None if current in SECTION.mapping else SECTION.default)
        if target is not None:
            self.joint_values[SECTION.name] = target
            self.auto.discard(SECTION.name)
            widget.sync_from_bound_object(target)
            self.rebuild_timer.start()
        else:
            self._show_section(failed=self.section_preview.canvas.failed)

    def on_sections_failed(self, message):
        self.section_note = '<span style="color:{}">{}</span>'.format(ERROR_COLOR, self._message(message))
        if self.section_preview is not None:
            self._show_section(failed=self.section_preview.canvas.failed)

    def _show_section(self, failed):
        if self.section_preview is None:
            return
        points = SECTION.mapping.get(self.joint_values.get(SECTION.name))
        note = self.section_note or "Draw your own in Rhino: start the explorer with <tt>--sections &lt;file&gt;</tt>."
        through = []
        if isinstance(self.joint, XRotationalLapJoint) and self.joint.extended:
            # as the joint splits the section
            stretches, flags = self.joint._split_section()
            through = [(stretch[0], stretch[1]) for stretch, flag in zip(stretches, flags) if flag]
            note = "Hatched: the outer segments, through the female beam.<br>" + note
        self.section_preview.show(points, failed, note, through)

    def on_explode(self, component, value):
        for obj, motion in self.objects:
            obj.transformation = motion.at(value)
            obj.update()
            if isinstance(motion, Swing) and isinstance(obj.item, Drawing) and obj.item.normals is not None:
                reshade(obj.item, obj.transformation)  # a turn shows the clay new sides of it
                obj.update(update_transform=False, update_data=True)
        self._update_shadow()
        self.viewer.renderer.update()

    def _shadow_faces(self):
        _, solids, floor = self.shadow
        size = max(self.beam_settings.get("main_height", 100.0), self.beam_settings.get("cross_height", 100.0))
        corners = [motion.at(self.display["explode"]).matrix for _, motion in solids]
        corners = [np.array([list(point) + [1.0] for point in points]).dot(np.array(matrix).T)[:, :3] for (points, _), matrix in zip(solids, corners)]
        return shadow(corners, size, floor)

    def _update_shadow(self):
        if self.shadow is None:
            return
        obj = self.shadow[0]
        obj.item.faces = self._shadow_faces()
        obj.update(update_transform=False, update_data=True)

    # ----------------------------------------------------------------------
    # model
    # ----------------------------------------------------------------------

    def joint_kwargs(self):
        return {p.name: p.to_argument(self.joint_values[p.name]) for p in self.spec.params if p.name not in self.auto}

    def rebuild(self):
        """Builds the beams and the joint from the current state and redraws them."""
        self.rebuild_timer.stop()
        start = time.perf_counter()
        self.layout = beam_layout(self.spec.topology, self.beam_settings)
        self.model = TimberModel()
        beams = []
        for centerline, width, height, _ in self.layout:
            beam = Beam.from_centerline(centerline, width=width, height=height, z_vector=UP)
            self.model.add_element(beam)
            beams.append(beam)

        errors = []
        self.joint = None
        try:
            self.joint = self.spec.cls.create(self.model, *beams, **self.joint_kwargs())
            errors = self.model.process_joinery()
            geometries = [beam.geometry for beam in beams]
        except Exception as error:  # show whatever the joint complains about, and the beams without it
            errors.append(error)
            self.model = TimberModel()
            beams = [Beam.from_centerline(line, width=w, height=h, z_vector=UP) for line, w, h, _ in self.layout]
            for beam in beams:
                self.model.add_element(beam)
            geometries = [beam.geometry for beam in beams]
        self.processings = self._processing_volumes(beams) if self.display["show_processings"] else {}
        elapsed = time.perf_counter() - start

        self._sync_auto_params()
        self._draw(beams, geometries)
        self._report(beams, errors, elapsed)

    @staticmethod
    def _processing_volumes(beams):
        """What each feature of each beam removes when applied on its own to the uncut blank, in model coordinates.

        That is the processing as the BTLx file has it: defined on the blank, independent of the others, which may cover
        the same material. Applied in turn, as the beam's geometry is made, each would only remove what is left.

        """
        volumes = {}
        index = 0
        for beam_index, beam in enumerate(beams):
            to_local = beam.transformation_to_local()
            rows = volumes[beam_index] = []
            for feature in beam.features:
                color = PROCESSING_COLORS[index % len(PROCESSING_COLORS)]
                index += 1
                try:
                    cut = feature.apply(Brep.from_box(beam.blank.transformed(to_local)), beam)
                    pieces = Brep.from_boolean_difference(Brep.from_box(beam.blank.transformed(to_local)), cut)
                    rows.append((feature, color, [piece.transformed(beam.modeltransformation) for piece in pieces], None))
                except Exception as error:  # shown in the list of features
                    rows.append((feature, color, [], error))
        return volumes

    def _sync_auto_params(self):
        """Shows the values the joint picked for the "auto" parameters."""
        if self.joint is None:
            return
        for param in self.spec.params:
            if param.name not in self.auto:
                continue
            value = getattr(self.joint, param.name, None)
            if value is None:
                continue
            self.joint_values[param.name] = value
            self._set_widget(param, value)

    def _fasteners(self):
        """Geometry of the elements the joint generated, e.g. the ball of a ball node."""
        for element in self.model.elements():
            if isinstance(element, Beam):
                continue
            geometry = element.geometry
            if geometry is None and hasattr(element, "ball_diameter"):
                geometry = Sphere(element.ball_diameter / 2.0, point=element.node_point)  # the ball node fastener has no geometry of its own yet
            if geometry is not None:
                yield geometry

    def explode_motions(self, beams):
        """How each beam moves when the view is exploded (a `Slide` or a `Swing`): its insertion, reversed.

        Falls back to pulling the beams apart along their axes for joints without an insertion rule, and when the
        joint failed to build (the beams drawn are then fresh copies the joint doesn't know).
        """
        away = {beam: vector for beam, (_, _, _, vector) in zip(beams, self.layout)}
        fallback = [Slide(away[beam]) for beam in beams]
        if self.spec.insertion is None or self.joint is None:
            return fallback
        if not all(any(beam is element for element in self.joint.elements) for beam in beams):
            return fallback
        try:
            motions = self.spec.insertion(self.joint, away)
        except Exception:  # e.g. a reference side the joint can't resolve for this layout
            return fallback
        result = []
        for beam in beams:
            motion = motions.get(beam, Vector(0, 0, 0))
            result.append(motion if isinstance(motion, (Slide, Swing)) else Slide(motion))
        return result

    def _rotation_axis(self):
        """The rotation axis of the joint and the circle the tenon's centerline follows around it on the shoulder, as
        lines to draw, if the joint has one and it was built."""
        try:
            axis = self.joint.rotation_axis
            radius = self.joint.rotation_radius
        except Exception:  # no such joint, or one which failed to build
            return []
        reach = 2.0 * max(self.beam_settings["main_height"], self.beam_settings["cross_height"])
        circle = Circle(radius, frame=Frame.from_plane(Plane(axis.start, axis.direction)))
        return [Line(axis.start - axis.direction * reach, axis.start + axis.direction * reach), circle.to_polyline(n=96)]

    @staticmethod
    def _number_position(beam):
        """Where the number of a beam goes: on top of it, near its end farther from the joint."""
        start, end = beam.centerline.start, beam.centerline.end
        far, near = (end, start) if Vector(*end).length >= Vector(*start).length else (start, end)
        return Point(*(far + (near - far) * 0.12)) + beam.frame.zaxis * (beam.height * 0.5) + UP * (beam.height * 0.15)

    def _draw(self, beams, geometries):
        volumes, items = [], []
        motions = self.explode_motions(beams)
        # the beams as their edges only, around the volumes of their processings or their centerlines
        outline = bool(self.processings) or self.display["show_centerlines"]
        for index, (beam, geometry, motion) in enumerate(zip(beams, geometries, motions)):
            name = self.spec.roles[index].replace("_", " ")
            tint = BEAM_TINTS[index % len(BEAM_TINTS)]
            if isinstance(geometry, Brep):
                kwargs = dict(name=name, show_faces=not outline, linewidth=1.2 if outline else 1.8, show_points=False)
                items.append((clay(geometry, tint), motion, kwargs))
            else:
                items.append((geometry, motion, dict(name=name, facecolor=tint, linecolor=EDGE_COLOR, show_faces=not outline, show_points=False)))
            if self.display["show_blanks"]:
                blank = beam.blank
                edges = [(blank.points[a], blank.points[b]) for a, b in blank.edges]
                items.append((Drawing(lines=strokes(edges, HIDDEN_INK, DASHED)), motion, dict(name=name + " blank", linewidth=1.0)))
            if self.display["show_centerlines"]:
                line = beam.centerline
                overshoot = line.direction * (CENTERLINE_OVERSHOOT * max(beam.width, beam.height))
                ends = (line.start - overshoot, line.end + overshoot)
                items.append((Drawing(lines=strokes([ends], GREY, DASH_DOT)), motion, dict(name=name + " centerline", linewidth=1.5)))
            number = Tag(str(index + 1), self._number_position(beam), color=NUMBER_COLOR, height=NUMBER_HEIGHT, font=NUMBER_FONT)
            items.append((number, motion, dict(name=name + " number")))
            for feature, volume_color, pieces, _ in self.processings.get(index, []):
                label = "{} {}".format(name, self._feature_label(feature))
                fill = Color(*[c + (1.0 - c) * PROCESSING_FILL for c in volume_color.rgb])
                volumes.extend((clay(piece, fill, linecolor=volume_color), motion, dict(name=label, linewidth=2.0, show_points=False)) for piece in pieces)
        items = volumes + items
        still = Slide(Vector(0, 0, 0))
        for geometry in self._fasteners():
            if isinstance(geometry, Brep):
                items.append((clay(geometry, FASTENER_TINT, linecolor=HIDDEN_INK), still, dict(name="fastener", show_lines=False, show_points=False)))
            else:
                items.append((geometry, still, dict(name="fastener", facecolor=FASTENER_TINT, show_lines=False, show_points=False)))
        lines = self._rotation_axis()
        if lines:
            axis, circle = lines
            items.append((Drawing(lines=strokes([(axis.start, axis.end)], AXIS_COLOR, DASH_DOT)), still, dict(name="rotation axis", linewidth=2.5)))
            items.append((Drawing(lines=strokes(polyline_segments(circle.points), CIRCLE_COLOR)), still, dict(name="rotation circle", linewidth=1.5)))

        scene = self.viewer.scene
        running = self.viewer.running
        self.viewer.running = False  # add and remove objects without rebuilding the GPU buffers for each of them
        try:
            for obj, _ in self.objects:
                scene.remove(obj)
            if self.shadow is not None:
                scene.remove(self.shadow[0])
            self.objects = []
            for item, motion, kwargs in items:
                obj = scene.add(item, **kwargs)
                obj.transformation = motion.at(self.display["explode"])
                if isinstance(motion, Swing) and isinstance(item, Drawing) and item.normals is not None:
                    reshade(item, obj.transformation)
                self.objects.append((obj, motion))
            # under the beams and the lines drawn about the joint, e.g. the circle of the rotation axis
            solids = [([list(point) for point in beam.blank.points], motion) for beam, motion in zip(beams, motions)]
            floor = min([point[2] for line in lines for point in (line.points if hasattr(line, "points") else (line.start, line.end))] or [0.0])
            self.shadow = (None, solids, floor)
            ground = Ground(faces=self._shadow_faces(), two_sided=False)
            self.shadow = (scene.add(ground, name="shadow", show_lines=False, show_points=False), solids, floor)
        finally:
            self.viewer.running = running
        if running:
            renderer = self.viewer.renderer
            renderer.rebuild_buffers()
            # the viewer makes the texture of a tag when it starts only, and leaves the tags out of rebuild_buffers()
            renderer.makeCurrent()
            for obj, _ in self.objects:
                if isinstance(obj, TagObject):
                    obj.init()
            renderer.update()

    def _report(self, beams, errors, elapsed):
        lines = []
        skipped = 0
        for index, beam in enumerate(beams):
            number = '<b style="color:{}">{}</b>&nbsp;&nbsp;'.format(NUMBER_COLOR.hex, index + 1)
            role = self.spec.roles[index].replace("_", " ")
            processings = self.processings.get(index)
            if processings is None:
                features = ", ".join(self._feature_label(feature) for feature in beam.features) or "no features"
                lines.append("{}<b>{}</b>: {}".format(number, role, features))
            else:  # one per line, in the colour of its volume
                lines.append("{}<b>{}</b>:{}".format(number, role, "" if processings else " no features"))
                for feature, volume_color, pieces, error in processings:
                    note = ""
                    if error is not None:
                        note = ' <span style="color:{}">(not shown: {})</span>'.format(ERROR_COLOR, self._message(error))
                    elif not pieces:
                        note = " (removes nothing from the blank)"
                    lines.append('&nbsp;&nbsp;&nbsp;<span style="color:{}">&#9632;</span> {}{}'.format(volume_color.hex, self._feature_label(feature), note))
            # features that fail to apply don't raise, the beam keeps them in `debug_info` and is drawn without them
            for error in beam.debug_info:
                skipped += 1
                lines.append('<span style="color:{}">&nbsp;&nbsp;&nbsp;not applied: {}</span>'.format(ERROR_COLOR, self._message(error)))
        for error in errors:
            lines.append('<span style="color:{}"><b>{}</b>: {}</span>'.format(ERROR_COLOR, type(error).__name__, self._message(error)))
        release = getattr(self.joint, "release_angle", None) if self.joint is not None and not errors else None
        if release is not None:
            lines.append("released after turning {:.1f}&deg; about the rotation axis".format(release))
        self.info.text = "<br>".join(lines)
        self._show_section(failed=bool(errors))
        problems = len(errors) + skipped
        status = "{} problem(s)".format(problems) if problems else "ok"
        self.status("{}: {}  |  rebuilt in {:.0f} ms".format(self.spec.name, status, elapsed * 1000))

    @staticmethod
    def _feature_label(feature):
        """The type of a feature, and its name if it has one of its own (e.g. the face of a joint it makes)."""
        label = type(feature).__name__.replace("Proxy", "")
        name = getattr(feature, "name", None)
        return "{} ({})".format(label, name) if name and name != label else label

    @staticmethod
    def _message(error):
        text = getattr(error, "message", None) or getattr(error, "debug_info", None) or str(error)
        return str(text).replace("<", "&lt;").replace(">", "&gt;")

    def status(self, text):
        """Writes into the viewer's status bar (its "Ready..." label)."""
        label = self.viewer.ui.statusbar.widget.findChild(QLabel)
        if label is not None:
            label.setText(text)
        else:
            self.viewer.ui.statusbar.widget.showMessage(text)

    # ----------------------------------------------------------------------
    # code
    # ----------------------------------------------------------------------

    def code(self):
        """A script that rebuilds the current beams and joint."""

        def point(p):
            return "Point({:.1f}, {:.1f}, {:.1f})".format(p.x, p.y, p.z)

        lines = [
            "from compas.geometry import Line",
            "from compas.geometry import Point",
            "from compas.geometry import Vector",
            "from compas_timber.connections import {}".format(self.spec.cls.__name__),
            "from compas_timber.elements import Beam",
            "from compas_timber.model import TimberModel",
            "",
            "model = TimberModel()",
        ]
        for role, (line, width, height, _) in zip(self.spec.roles, self.layout):
            lines.append(
                "{} = Beam.from_centerline(Line({}, {}), width={:.1f}, height={:.1f}, z_vector=Vector(0, 0, 1))".format(role, point(line.start), point(line.end), width, height)
            )
            lines.append("model.add_element({})".format(role))
        arguments = ["model"] + list(self.spec.roles)
        arguments += ["{}={!r}".format(name, value) for name, value in self.joint_kwargs().items()]
        lines.append("{}.create({})".format(self.spec.cls.__name__, ", ".join(arguments)))
        lines.append("errors = model.process_joinery()")
        return "\n".join(lines)

    def copy_code(self):
        code = self.code()
        QApplication.clipboard().setText(code)
        print(code)
        self.status("Copied the code for {} to the clipboard".format(self.spec.name))


def make_viewer():
    config = Config()
    config.window.title = "compas_timber Joint Explorer"
    config.window.width = 1500
    config.window.height = 950
    config.ui.sidedock.show = True
    config.ui.sidebar.show = False
    config.renderer.show_grid = False  # the solids stand on their shadow
    config.renderer.backgroundcolor = Color.white()
    config.renderer.selectioncolor = MAGENTA
    config.camera.fov = 30.0  # nearer to the parallel views of the figures

    viewer = Viewer(config=config)
    viewer.renderer.camera.near = 10.0  # not the default 0.1: in front of a face, its edges would flicker
    viewer.renderer.camera.far = 1000000.0
    viewer.renderer.camera.position = [2600.0, 1610.0, 1860.0]  # looking into the joint, from the side of the main beam
    viewer.renderer.camera.target = [0.0, 0.0, 0.0]
    viewer.renderer.camera.pandelta = 0.05
    return viewer


if __name__ == "__main__":
    viewer = make_viewer()

    parser = argparse.ArgumentParser(description="Pick a joint type and play with its design parameters.")
    parser.add_argument("joint", nargs="?", help='the joint to start with, as named in the dropdown, e.g. "X-Rotational Lap"')
    parser.add_argument("--sections", help="a JSON file of sections for the rotational lap, watched for changes")
    arguments = parser.parse_args()
    joint = arguments.joint or ("X-Rotational Lap" if arguments.sections else "T-Dovetail")

    explorer = JointExplorer(viewer, joint, sections_path=arguments.sections)
    viewer.show()
