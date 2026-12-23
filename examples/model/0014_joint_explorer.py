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

X runs along the floor towards the hook, by the rotation axis, Y along the male beam. The section keeps its angles, so that
one drawn after a dovetail cutter's flank can be milled with it: it is scaled evenly to the female beam's width, and only
the distance between its two sides changes, to fit the floor. Without "Keep the section's angles", it is stretched to the
floor's length and the female beam's width. The preview shows the section as it lies on the floor, and lists the angles
of its slanting walls.

The joints of a whole structure, grouped into families which share a design: give the folder of its families.json, as
a builder of the structure writes it::

    python examples/model/0014_joint_explorer.py --designs "C:/path/to/project" --sections "C:/path/to/sections.json"

A "Family" dropdown picks the joints of one topology ("X", "T" or "L", as COMPAS Timber names them) and sets their
beams, which are locked, as are the parameters the structure sets (e.g. the lap side and the side of the rotation axis,
which follow from how each beam is assembled). The "Type" dropdown then picks the family's joint type among those the
structure offers for it (e.g. "X-Rotational Lap" or the conventional "X-Lap"), which decides how its parts go in: the
builder plans the assembly again with it. What you change is
kept as the family's design or, with a single joint of it picked in the "Joint" dropdown, as how that joint differs
from its family; "Send to Grasshopper" saves it all to designs.json in the same folder, which the builder builds, and
brings Grasshopper's window forward (that of the Rhino given with ``--return-to``, if any). families.json is JSON::

    {"families": [{"name": "X", "joint": "X-Rotational Lap", "choices": ["X-Rotational Lap", "X-Lap"],
                   "beams": {"main_width": 100.0, ...}, "locked": ["flip_lap_side", "flip_axis"],
                   "locked_by": {"X-Lap": ["flip_lap_side"], ...}, "joints": ["C01-X01", ...]}, ...]}

and designs.json::

    {"schema": "joint_designs/1", "families": {"X": {"joint": "X-Rotational Lap", "angle": 15.0, ...}},
     "joints": {"C01-X01": {...}}, "sent": "2026-12-19 14:00:00"}

"""

import argparse
import ctypes
import json
import math
import os
import sys
import time

import numpy as np
from compas.colors import Color
from compas.data import Data
from compas.geometry import Circle
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Vector
from compas.scene import register
from compas.scene import register_scene_objects
from compas.tolerance import TOL
from compas.tolerance import Tolerance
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
from compas_timber.errors import BeamJoiningError
from compas_timber.fabrication import StepShapeType
from compas_timber.fabrication import TenonShapeType
from compas_timber.fasteners import BallNodeFastenerParameters
from compas_timber.fasteners import FastenerPart
from compas_timber.model import TimberModel

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the insertion rules beside this file
from joint_insertion import Slide  # noqa: E402
from joint_insertion import Swing  # noqa: E402
from joint_insertion import about_the_lap_axis  # noqa: E402
from joint_insertion import about_the_rotation_axis  # noqa: E402
from joint_insertion import along_main_axis  # noqa: E402
from joint_insertion import apart_from_the_lap  # noqa: E402
from joint_insertion import apart_from_the_scarf  # noqa: E402
from joint_insertion import off_the_cross_face  # noqa: E402
from joint_insertion import off_the_seat  # noqa: E402
from joint_insertion import out_of_the_dovetail  # noqa: E402
from joint_insertion import out_of_the_notch  # noqa: E402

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
    toggle("keep_angles", "Keep the section's angles (not stretched)", default=True),
    SECTION,
]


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
    parameters : type, optional
        The class of the object the joint takes its parameters in, as its argument `parameters`, where it does not take
        them as arguments of their own.

    """

    def __init__(self, name, cls, topology, params=(), beams=None, roles=("main_beam", "cross_beam"), insertion=None, parameters=None):
        self.name = name
        self.cls = cls
        self.topology = topology
        self.params = list(params)
        self.beams = beams or {}
        self.roles = roles
        self.insertion = insertion
        self.parameters = parameters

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
    JointSpec(
        "Y-Ball Node",
        BallNodeJoint,
        "Y",
        [
            length("ball_diameter", "Ball diameter", 300.0, minimum=20.0, default=80.0),
            length("rods_length", "Rods length", 300.0, minimum=10.0, default=100.0),
            length("plate_thickness", "Plate thickness", 40.0, minimum=2.0, default=10.0),
            length("plate_depth", "Plate depth", 300.0, minimum=10.0, default=100.0),
        ],
        roles=("beam_1", "beam_2", "beam_3"),
        parameters=BallNodeFastenerParameters,
    ),
]

# ==========================================================================
# Beams
# ==========================================================================

ARM = 800.0  # length of a beam from the joint to its free end
NODE = Point(0, 0, 0)
UP = Vector(0, 0, 1)
MILLIMETRES = Tolerance(unit="MM", absolute=1e-3, relative=1e-3)  # of the model: by default its sizes are metres, and its BTLx a thousand times too large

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


def read_families(path):
    """The joint families in a file, as dicts in its order.

    The file is JSON: ``{"families": [{"name": "X", "joint": "X-Rotational Lap", "choices": [...], "beams":
    {"main_width": ...}, "locked": ["flip_lap_side", ...], "locked_by": {...}, "joints": ["C01-X01", ...]}, ...]}``:
    the joints of a structure grouped by the design they share, the joint type as named in the dropdown and those it
    may take instead, the beam settings of the joint, and the joint parameters the structure sets for each joint
    (for each joint type), which the design leaves alone. Families of joint types the explorer doesn't have are left
    out.

    """
    with open(path, encoding="utf-8") as stream:
        data = json.load(stream)
    names = set(spec.name for spec in JOINTS)
    families = []
    for entry in data["families"]:
        if entry["joint"] not in names:
            continue
        families.append(
            {
                "name": str(entry["name"]),
                "joint": entry["joint"],
                "beams": {key: float(value) for key, value in entry.get("beams", {}).items()},
                "locked": list(entry.get("locked", [])),
                "choices": [name for name in entry.get("choices", [entry["joint"]]) if name in names],
                "locked_by": dict((name, list(locked)) for name, locked in entry.get("locked_by", {}).items()),
                "joints": [str(joint) for joint in entry.get("joints", [])],
            }
        )
    return families


DESIGNS_SCHEMA = "joint_designs/1"
DESIGNS_REVISION = 2  # since 2, sections keep their angles unless a design says otherwise, see `read_designs`
NO_FAMILY = "(none: free play)"


def bring_forward(pid=None):
    """Brings the windows of Rhino, and over it Grasshopper's, to the front: those of the process `pid`, or, without
    it, any titled "Grasshopper". True if it found one. Windows only: elsewhere, nothing."""
    if os.name != "nt":
        return False
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found = {"rhino": [], "grasshopper": []}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        if not user32.IsWindowVisible(window):
            return True
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        length = user32.GetWindowTextLengthW(window)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(window, title, length + 1)
        if title.value.startswith("Grasshopper") and (pid is None or owner.value == pid):
            found["grasshopper"].append(window)
        elif pid is not None and owner.value == pid and "Rhino" in title.value:
            found["rhino"].append(window)
        return True

    user32.EnumWindows(look, 0)
    windows = found["rhino"][:1] + found["grasshopper"][:1]
    for window in windows:
        if user32.IsIconic(window):
            user32.ShowWindow(window, 9)  # SW_RESTORE
        user32.SetForegroundWindow(window)
    return bool(windows)


def read_designs(path):
    """The designs of the joint families in a file, ``{"families": {name: {parameter: value}}, "joints": {id:
    {parameter: value}}}``: those of each family, and those in which single joints differ from their family's. An
    empty one if there is no such file.

    In designs saved before sections kept their angles by default, stretching them was nobody's choice: they keep them
    now, and are marked as `updated`, to be sent again."""
    if not os.path.isfile(path):
        return {"families": {}, "joints": {}}
    with open(path, encoding="utf-8") as stream:
        data = json.load(stream)
    designs = {"families": dict(data.get("families", {})), "joints": dict(data.get("joints", {}))}
    if data.get("sent"):
        designs["sent"] = data["sent"]  # when they were last sent to Grasshopper: the builder cuts the joints then
    if data.get("revision", 1) < DESIGNS_REVISION:
        for design in designs["families"].values():
            if design.get("section") and not design.get("keep_angles"):
                design["keep_angles"] = designs["updated"] = True
        for design in designs["joints"].values():
            if design.get("keep_angles") is False:
                del design["keep_angles"]
                designs["updated"] = True
    return designs


def write_designs(path, designs):
    """Writes the designs, replacing the file in one go, so that a program watching it never reads half of it."""
    data = {"schema": DESIGNS_SCHEMA, "revision": DESIGNS_REVISION, "families": designs["families"], "joints": designs["joints"]}
    if designs.get("sent"):
        data["sent"] = designs["sent"]
    text = json.dumps(data, indent=1)
    temporary = path + ".writing"
    with open(temporary, "w", encoding="utf-8") as stream:
        stream.write(text)
    for attempt in range(50):  # Windows refuses while another program (the builder, Grasshopper) is reading the file
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.1)


def same_points(a, b):
    return a is not None and b is not None and len(a) == len(b) and all(abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) < 1e-6 for p, q in zip(a, b))


def to_json(value):
    """A joint argument as written to a file of designs."""
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (list, tuple)):
        return [to_json(item) for item in value]
    return value


class WatchedFile(object):
    """Watches a file, and calls `loaded` with what `read` makes of it when it is written, or `failed` with a message
    when it can't be read.

    Writers often replace a file instead of writing into it, which ends the watch on it: the folder is watched too, and
    the file again whenever it is back. Bursts of changes are read once, when they have settled, and changes to other
    files of the folder not at all.

    """

    def __init__(self, path, read, loaded, failed):
        self.path = os.path.abspath(path)
        self.read = read
        self.loaded = loaded
        self.failed = failed
        self.stamp = None  # when the file read last was written, and its size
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
            self.stamp = None
            self.failed("waiting for {}".format(self.path))
            return
        status = os.stat(self.path)
        stamp = (status.st_mtime_ns, status.st_size)
        if stamp == self.stamp:
            return
        try:
            data = self.read(self.path)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:  # e.g. caught halfway through a write
            self.failed("can't read {}: {}".format(self.name, error))
            return
        self.stamp = stamp
        self.loaded(data)


class SectionFile(WatchedFile):
    """Watches a file of sections (see `read_sections`)."""

    def __init__(self, path, loaded, failed):
        super().__init__(path, read_sections, loaded, failed)


def section_on_floor(joint):
    """The section as it lies on the joint's floor: its corners, X from the floor's far end and Y from the female beam's
    side, and the floor's size along both. None if the joint has no layout."""
    try:
        layout = joint._layout()
    except BeamJoiningError:
        return None
    length, width = math.dist(layout["near"], layout["far"]), layout["female_width"]
    far = [(s * length, t * width) for stretch in layout["stretches"] for s, t in ((stretch[2], stretch[0]), (stretch[3], stretch[1]))]
    near = [(s * length, t * width) for stretch in layout["stretches"] for s, t in ((stretch[4], stretch[0]), (stretch[5], stretch[1]))]
    corners = []
    for corner in far + near[::-1]:
        if not corners or math.dist(corners[-1], corner) > 1e-6:
            corners.append(corner)
    return corners, (length, width)


def wall_angles(joint):
    """The angles between the walls and the rotation axis, in degrees, as (drawn, cut) pairs without repeats: as the
    section is drawn, and as the joint has them, which is what the flank of a cutter turning along the axis must have."""
    layout = joint._layout()
    section = joint.section or RECTANGLE
    xs, ys = [point[0] for point in section], [point[1] for point in section]
    proportion = (max(xs) - min(xs)) / (max(ys) - min(ys))

    def radius(s, center):
        near, far = layout["near"], layout["far"]
        return math.dist((far[0] + (near[0] - far[0]) * s, far[1] + (near[1] - far[1]) * s), center)

    pairs = set()
    for drawn, cut in zip(joint._split_section()[0], layout["stretches"]):
        for index, center in ((2, layout["far_center"]), (4, layout["near_center"])):
            if abs(drawn[index + 1] - drawn[index]) > 1e-9:
                slope = abs(drawn[index + 1] - drawn[index]) * proportion / (drawn[1] - drawn[0])
                turned = abs(radius(cut[index + 1], center) - radius(cut[index], center)) / ((cut[1] - cut[0]) * layout["female_width"])
                pairs.add((round(math.degrees(math.atan(slope)), 1), round(math.degrees(math.atan(turned)), 1)))
    return sorted(pairs)


def section_widths(joint):
    """How wide a section keeping its angles is drawn, at the size of the beams, and how wide it is on the floor, between
    the walls."""
    layout = joint._layout()
    section = joint.section or RECTANGLE
    xs, ys = [point[0] for point in section], [point[1] for point in section]
    nearest = max(max(stretch[4:6]) for stretch in layout["stretches"])
    return (max(xs) - min(xs)) * layout["female_width"] / (max(ys) - min(ys)), nearest * math.dist(layout["near"], layout["far"])


class SectionCanvas(QWidget):
    """Draws a section as it lies on the floor of the joint, to scale, X towards the hook on the right, Y along the male
    beam upwards; stretched to a square if the joint cannot be made."""

    def __init__(self):
        super().__init__()
        self.points = RECTANGLE
        self.floor = None  # the size of the floor the points are on, if they are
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
        xs, ys = [point[0] for point in self.points], [point[1] for point in self.points]
        if self.floor:
            x0, y0, (dx, dy) = 0.0, 0.0, self.floor
        else:
            x0, y0, dx, dy = min(xs), min(ys), (max(xs) - min(xs)) or 1.0, (max(ys) - min(ys)) or 1.0
        across = min(side * dx / dy, self.width() - 60.0) if self.floor else side
        left, top = (self.width() - across) / 2.0, 6.0
        pen = QPen(QColor("#999999"))
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.drawRect(QRectF(left, top, across, side))

        corners = [QPointF(left + across * (x - x0) / dx, top + side * (1.0 - (y - y0) / dy)) for x, y in zip(xs, ys)]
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
                band.addRect(QRectF(left - 1.0, top + side * (1.0 - t1), across + 2.0, side * (t1 - t0)))
                painter.drawPath(outline.intersected(band))
            pen = QPen(QColor(TEAL.hex), 1.0)
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            for t in sorted(set(t for band in self.through for t in band) - {0.0, 1.0}):
                painter.drawLine(QPointF(left - 6.0, top + side * (1.0 - t)), QPointF(left + across + 6.0, top + side * (1.0 - t)))
            painter.setPen(QPen(QColor(ERROR_COLOR if self.failed else EDGE_COLOR.hex), 2.0 if self.failed else 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawPolygon(QPolygonF(corners))
        painter.setBrush(QColor(EDGE_COLOR.hex))
        for corner in corners:
            painter.drawEllipse(corner, 2.0, 2.0)

        painter.setPen(text)
        below = QRectF(left - 60.0, top + side + 3.0, across + 120.0, 18.0)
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

    def show(self, points, failed, caption, through=None, floor=None):
        self.canvas.points = points or RECTANGLE
        self.canvas.floor = floor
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
    designs_path : str, optional
        A folder with families.json, the joint families of a structure (see `read_families`), watched for changes:
        picking a family sets the joint type and the beams, and the parameters it is given are saved to designs.json
        in the same folder, as the family's design or, with a joint of it picked, as how that joint differs from it.

    """

    def __init__(self, viewer, joint_name, sections_path=None, designs_path=None, return_to=None):
        register_drawing()
        self.viewer = viewer
        self.state = {"joint": joint_name, "family": "", "family_joint": ""}
        self.families = {}  # by name, read from `family_file`
        self.families_seen = False
        self.design_sections = {}  # name: points, of the sections of saved designs which are not among the others
        self.design_folder = None
        self.return_to = return_to  # the process id of the Rhino whose Grasshopper "Send to Grasshopper" brings forward
        self.draft = None  # the designs as changed here and not yet sent to designs.json, else None
        if designs_path:
            self.design_folder = designs_path if os.path.isdir(designs_path) else os.path.dirname(os.path.abspath(designs_path))
        self.save_timer = QTimer()
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(500)  # keep a slider drag once, when it ends
        self.save_timer.timeout.connect(self.save_design)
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
        self.family_file = None
        if self.design_folder:
            self.family_file = WatchedFile(os.path.join(self.design_folder, "families.json"), read_families, self.on_families, self.on_families_failed)
            self.family_file.load()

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

        if self.design_folder:
            dock.add(heading("Joint families"))
            self.family_box = ComboBox(self.state, "family", [(NO_FAMILY, "")], title="Family", action=lambda component, name: self.select_family(name))
            dock.add(self.family_box)
            self.family_joint_box = ComboBox(
                self.state, "family_joint", [("all joints", "")], title="Joint", action=lambda component, name: self.select_family(self.state["family"], keep_joint=True)
            )
            dock.add(self.family_joint_box)
            self.family_status = Label(style="padding: 2px 9px 6px 9px; font-size: 11px;")
            dock.add(self.family_status)
            self.send_button = Button(
                text="Send to Grasshopper", tooltip="Save the designs to designs.json, which the builder builds, and bring Grasshopper forward", action=self.send_designs
            )
            dock.add(self.send_button)

        dock.add(heading("Joint"))
        self.type_box = ComboBox(self.state, "joint", items, title="Type", action=lambda component, name: self.on_type_picked(name))
        dock.add(self.type_box)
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

    def on_type_picked(self, name):
        """A joint type picked by hand becomes the family's, if it is one of those the family may take (its design
        then starts over, as the parameters differ); another leaves the family being designed."""
        family = self.families.get(self.state["family"])
        if family is not None and name in family["choices"]:
            if name != self._family_type(family):
                if self.save_timer.isActive():
                    self.save_timer.stop()
                designs = json.loads(json.dumps(self._designs()))  # a copy
                designs["families"][family["name"]] = {"joint": name}
                for joint in family["joints"]:  # how single joints differed was for the other type
                    designs["joints"].pop(joint, None)
                self.draft = designs
                self.select_family(family["name"], keep_joint=True)
                self._show_unsent()
                self.family_status.text = "<b>{}</b> joints are now <b>{}</b>: <b>Send to Grasshopper</b> to plan the assembly with them and cut them.".format(
                    family["name"], name
                )
            return
        if family is not None:
            self.state["family"] = ""
            self.family_box.sync_from_bound_object("")
            self.select_family("", rebuild=False)
        self.select_joint(name)

    def select_joint(self, name, rebuild=True):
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
        if rebuild:
            self.rebuild()

    def reset_joint_params(self, rebuild=True):
        self.auto = set(param.name for param in self.spec.params if param.is_auto)
        for param in self.spec.params:
            self.joint_values[param.name] = param.placeholder if param.is_auto else param.default
        if rebuild:
            for param in self.spec.params:
                self._set_widget(param, self.joint_values[param.name])
                self._mark_auto(param)
            if self.state["family"]:
                self.save_timer.start()
            self.rebuild()

    def on_beam_changed(self, param, value):
        self.rebuild_timer.start()

    def on_param_changed(self, param, value):
        if param.name in self.auto:
            self.auto.discard(param.name)
            self._mark_auto(param)
        if self.state["family"]:
            self.save_timer.start()
        self.rebuild_timer.start()

    # ----------------------------------------------------------------------
    # joint families of a design folder
    # ----------------------------------------------------------------------

    def on_families(self, families):
        """Offers the families read from families.json, and shows the one being designed again, as the structure
        may have changed its beams or joints."""
        if self.save_timer.isActive():  # what was changed last is saved before the design is read back
            self.save_timer.stop()
            self.save_design()
        self.families = {family["name"]: family for family in families}
        self.family_box.set_items([(NO_FAMILY, "")] + [(name, name) for name in self.families])
        note = "{} famil{} from <b>{}</b>, read at {}".format(len(families), "y" if len(families) == 1 else "ies", self.family_file.name, time.strftime("%H:%M:%S"))
        if self.state["family"] in self.families:
            self.select_family(self.state["family"], keep_joint=True, note=note)
        elif self.state["family"] or (families and not self.families_seen):
            # the family was dropped, or the first families came in: start with the first
            self.state["family"] = families[0]["name"] if families else ""
            self.family_box.sync_from_bound_object(self.state["family"])
            self.select_family(self.state["family"], note=note)
        else:
            self.family_status.text = note
        self.families_seen = True

    def on_families_failed(self, message):
        self.family_status.text = '<span style="color:{}">{}</span>'.format(ERROR_COLOR, self._message(message))

    def select_family(self, name, keep_joint=False, rebuild=True, note=None):
        """Sets the joint type and the beams of a family, and its design, or that of the joint of it picked; or, with
        no family, frees the beams."""
        self.state["family"] = name
        family = self.families.get(name)
        if not keep_joint or family is None or self.state["family_joint"] not in family["joints"]:
            self.state["family_joint"] = ""
        if family is None:
            self.family_joint_box.set_items([("all joints", "")])
            self.family_status.text = note or "Pick a family to design its joints; <b>Send to Grasshopper</b> saves them to designs.json."
            self._lock(self._fill(self.beam_container, beam_params(self.spec.topology), self.beam_settings, self.on_beam_changed), [])
            self._lock(self.param_widgets, [])
            if rebuild:
                self.rebuild()
            return
        count = len(family["joints"])
        self.family_joint_box.set_items([("all {} joints".format(count), "")] + [(joint, joint) for joint in family["joints"]])
        # the parameters' widgets are made anew, to be set from the design
        joint_type = self._family_type(family)
        self.state["joint"] = joint_type
        self.type_box.sync_from_bound_object(joint_type)
        self.select_joint(joint_type, rebuild=False)
        self.beam_settings.update(family["beams"])
        beam_widgets = self._fill(self.beam_container, beam_params(self.spec.topology), self.beam_settings, self.on_beam_changed)
        self._lock(beam_widgets, list(beam_widgets))
        self._load_design(family)
        target = self.state["family_joint"] or "all {} joints".format(count)
        others = [name for name in family["choices"] if name != joint_type]
        self.family_status.text = "{}Designing <b>{}</b> ({}): {}. The beams and the greyed parameters are set by the structure.{}".format(
            (note + "<br>") if note else "",
            family["name"],
            joint_type,
            target,
            " Type: also {}.".format(" or ".join(others)) if others else "",
        )
        if self._designs().get("updated"):
            self.family_status.text += "<br><b>New: sections keep the angles they are drawn with. Send to Grasshopper</b> to cut the joints so."
        self._show_unsent()
        if rebuild:
            self.rebuild()

    def _family_type(self, family):
        """The joint type of a family: the one its design picks, if it may take it, else the one it was planned with."""
        chosen = self._designs()["families"].get(family["name"], {}).get("joint")
        return chosen if chosen in family["choices"] else family["joint"]

    def _locked(self, family):
        """The parameters the structure sets for the family's joints, for its joint type."""
        return family["locked_by"].get(self._family_type(family), family["locked"])

    @staticmethod
    def _lock(widgets, names):
        for name, widget in widgets.items():
            widget.widget.setEnabled(name not in names)
            if name in names:
                widget.widget.setToolTip("Set by the structure")

    def _load_design(self, family):
        """Shows the family's design from designs.json, and over it that of the joint picked; parameters it leaves out
        are back to auto or their defaults."""
        designs = self._designs()
        values = dict(designs["families"].get(family["name"], {}))
        if self.state["family_joint"]:
            values.update(designs["joints"].get(self.state["family_joint"], {}))
        self.auto = set(param.name for param in self.spec.params if param.is_auto)
        for param in self.spec.params:
            self.joint_values[param.name] = param.placeholder if param.is_auto else param.default
            if param.name in self._locked(family) or param.name not in values:
                continue
            if param is SECTION:
                value = self._section_choice(values["section"], values.get("section_name"))
            elif param.mapping is not None:
                value = next((key for key, mapped in param.mapping.items() if mapped == values[param.name]), None)
            else:
                value = values[param.name]
            if value is None:
                continue
            self.joint_values[param.name] = value
            self.auto.discard(param.name)
        for param in self.spec.params:
            self._set_widget(param, self.joint_values[param.name])
            self._mark_auto(param)
        self._lock(self.param_widgets, self._locked(family))

    def _section_choice(self, points, name):
        """The choice of the section dropdown showing a saved section: the one of its name, if it still has those
        points, or else one of the others which has, or else a new one."""
        if points is None:
            return "Rectangle"
        if name in SECTION.mapping and same_points(SECTION.mapping[name], points):
            return name
        for key, mapped in SECTION.mapping.items():
            if same_points(mapped, points):
                return key
        label, count = "{} (saved)".format(name or "Section"), 1
        while label in SECTION.mapping:
            count += 1
            label = "{} (saved {})".format(name or "Section", count)
        self.design_sections[label] = points
        self._offer_sections()
        return label

    def _offer_sections(self):
        """Fills the section dropdown: the presets, then the sections of the file, then those of saved designs."""
        extra = list(self.file_sections) + list(self.design_sections)
        SECTION.choices = list(SECTIONS) + ([None] + extra if extra else [])
        SECTION.mapping = dict(SECTIONS, **self.file_sections, **self.design_sections)
        widget = self.param_widgets.get(SECTION.name)
        if widget is not None and self.spec is not None and SECTION in self.spec.params:
            widget.set_items([(choice_, choice_) for choice_ in SECTION.choices])

    def _designs(self):
        """The designs being edited: those not yet sent, else those of designs.json."""
        if self.draft is not None:
            return self.draft
        try:
            return read_designs(os.path.join(self.design_folder, "designs.json"))
        except (OSError, ValueError) as error:
            self.family_status.text = '<span style="color:{}">can\'t read designs.json: {}</span>'.format(ERROR_COLOR, error)
            return {"families": {}, "joints": {}}

    def _sent(self):
        """Whether the designs being edited are those of designs.json."""
        if self._designs().get("updated"):  # as they were read, see `read_designs`
            return False
        if self.draft is None:
            return True
        try:
            return read_designs(os.path.join(self.design_folder, "designs.json")) == self.draft
        except (OSError, ValueError):
            return False

    def _show_unsent(self):
        sent = self._sent()
        self.send_button.widget.setText("Send to Grasshopper" if sent else "Send to Grasshopper  (changes not sent)")
        self.send_button.widget.setStyleSheet("" if sent else "font-weight: bold;")

    def send_designs(self):
        """Saves the designs being edited to designs.json, marked as sent: Grasshopper, or a builder it runs, then cuts
        the joints into the beams; and brings Grasshopper forward."""
        if self.save_timer.isActive():  # the last change, kept first
            self.save_timer.stop()
            self.save_design()
        path = os.path.join(self.design_folder, "designs.json")
        designs = dict(self._designs(), sent=time.strftime("%Y-%m-%d %H:%M:%S"))
        try:
            write_designs(path, designs)
        except OSError as error:
            self.family_status.text = '<span style="color:{}">can\'t save designs.json: {}</span>'.format(ERROR_COLOR, error)
            return
        note = "Sent at {}: Grasshopper shows the beams once the joints are cut into them.".format(time.strftime("%H:%M:%S"))
        self.draft = None
        self.family_status.text = note
        self._show_unsent()
        bring_forward(self.return_to)

    def save_design(self):
        """Keeps the parameters given, as the design of the family being designed or, with a joint of it picked, as
        how that joint differs from it, until "Send to Grasshopper" saves them to designs.json."""
        family = self.families.get(self.state["family"])
        if family is None or self.spec is None or self.spec.name != self._family_type(family):
            return
        values = {}
        locked = self._locked(family)
        for param in self.spec.params:
            if param.name in self.auto or param.name in locked:
                continue
            value = self.joint_values[param.name]
            if param is SECTION:
                values["section"] = to_json(SECTION.mapping.get(value))
                values["section_name"] = value
            else:
                values[param.name] = to_json(param.to_argument(value))
        designs = json.loads(json.dumps(self._designs()))  # a copy
        joint = self.state["family_joint"]
        if joint:
            base = designs["families"].get(family["name"], {})
            override = {key: value for key, value in values.items() if base.get(key) != value}
            if override:
                designs["joints"][joint] = override
            else:
                designs["joints"].pop(joint, None)
            what = "{} (as it differs from {})".format(joint, family["name"])
        else:
            designs["families"][family["name"]] = dict(values, joint=self.spec.name)
            what = family["name"]
        self.draft = json.loads(json.dumps(designs))  # as it would read back
        sent = self._sent()
        self._show_unsent()
        if not sent:
            self.family_status.text = "Changed <b>{}</b> at {}: <b>Send to Grasshopper</b> to build it.".format(what, time.strftime("%H:%M:%S"))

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
        self._offer_sections()
        SECTION.default = next(iter(named), "Rectangle")
        self.section_note = "{} section(s) from <b>{}</b>, read at {}".format(len(named), self.section_file.name, time.strftime("%H:%M:%S"))
        if self.spec is None or SECTION not in self.spec.params:
            return  # picked up when the rotational lap is selected
        widget = self.param_widgets[SECTION.name]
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
        through, floor = [], None
        if isinstance(self.joint, XRotationalLapJoint):
            if self.joint.extended:
                # as the joint splits the section
                stretches, flags = self.joint._split_section()
                through = [(stretch[0], stretch[1]) for stretch, flag in zip(stretches, flags) if flag]
                note = "Hatched: the outer segments, through the female beam.<br>" + note
            laid = section_on_floor(self.joint)
            if laid:
                points, floor = laid
                note = self._angles_note(wall_angles(self.joint)) + self._widths_note() + note
        self.section_preview.show(points, failed, note, through, floor)

    def _widths_note(self):
        """A line on how far the sides of a section keeping its angles had to be moved to fit between the walls."""
        if not self.joint.keep_angles or not self.joint.section:
            return ""
        drawn, room = section_widths(self.joint)
        if abs(drawn - room) < 0.5:
            return "As wide as drawn: {:.1f} mm.<br>".format(room)
        return "Room for {:.1f} mm, drawn {:.1f} mm wide: its two sides moved {} by {:.1f} mm.<br>".format(room, drawn, "together" if room < drawn else "apart", abs(drawn - room))

    @staticmethod
    def _angles_note(pairs):
        """A line on the angles of the slanting walls, as drawn and as they come out."""
        if not pairs:
            return ""
        texts = ["{:.1f}\u00b0".format(cut) if abs(cut - drawn) < 0.15 else "<b>{:.1f}\u00b0</b> (drawn {:.1f}\u00b0)".format(cut, drawn) for drawn, cut in pairs]
        kept = all(abs(cut - drawn) < 0.15 for drawn, cut in pairs)
        return "Slanting walls: {}{}.<br>".format(", ".join(texts), ", as drawn" if kept else "; tick <i>Keep the section's angles</i> to keep them")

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
        self.model = TimberModel(tolerance=MILLIMETRES)
        beams = []
        for centerline, width, height, _ in self.layout:
            beam = Beam.from_centerline(centerline, width=width, height=height, z_vector=UP)
            self.model.add_element(beam)
            beams.append(beam)

        errors = []
        self.joint = None
        try:
            kwargs = self.joint_kwargs()
            if self.spec.parameters:
                kwargs = {"parameters": self.spec.parameters(**kwargs)}
            self.joint = self.spec.cls.create(self.model, *beams, **kwargs)
            errors = self.model.process_joinery()
            geometries = [beam.geometry for beam in beams]
        except Exception as error:  # show whatever the joint complains about, and the beams without it
            errors.append(error)
            self.model = TimberModel(tolerance=MILLIMETRES)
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
        """Geometry of the parts of the fasteners the joint generated, e.g. the ball, rods and plates of a ball node."""
        for element in self.model.elements():
            if not isinstance(element, FastenerPart):
                continue  # a beam, or a fastener, whose geometry is that of its parts
            geometry = element.geometry
            if geometry is not None:  # as that of a hole
                yield from geometry if isinstance(geometry, (list, tuple)) else [geometry]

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
            "from compas.tolerance import Tolerance",
            "from compas_timber.connections import {}".format(self.spec.cls.__name__),
            "from compas_timber.elements import Beam",
        ]
        if self.spec.parameters:
            lines.append("from compas_timber.fasteners import {}".format(self.spec.parameters.__name__))
        lines += [
            "from compas_timber.model import TimberModel",
            "",
            "model = TimberModel(tolerance=Tolerance(unit={!r}, absolute={!r}, relative={!r}))".format(MILLIMETRES.unit, MILLIMETRES.absolute, MILLIMETRES.relative),
        ]
        for role, (line, width, height, _) in zip(self.spec.roles, self.layout):
            lines.append(
                "{} = Beam.from_centerline(Line({}, {}), width={:.1f}, height={:.1f}, z_vector=Vector(0, 0, 1))".format(role, point(line.start), point(line.end), width, height)
            )
            lines.append("model.add_element({})".format(role))
        arguments = ["model"] + list(self.spec.roles)
        parameters = ["{}={!r}".format(name, value) for name, value in self.joint_kwargs().items()]
        arguments += ["parameters={}({})".format(self.spec.parameters.__name__, ", ".join(parameters))] if self.spec.parameters else parameters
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
    parser.add_argument("--designs", help="a folder with families.json, whose joint families to design, saved to designs.json there")
    parser.add_argument("--return-to", type=int, help="the process id of the Rhino whose Grasshopper window 'Send to Grasshopper' brings forward")
    arguments = parser.parse_args()
    joint = arguments.joint or ("X-Rotational Lap" if arguments.sections or arguments.designs else "T-Dovetail")

    explorer = JointExplorer(viewer, joint, sections_path=arguments.sections, designs_path=arguments.designs, return_to=arguments.return_to)
    viewer.show()
