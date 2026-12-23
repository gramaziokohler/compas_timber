# Rotational Joints in Your Own Workflow

`XRotationalLapJoint` (two beams crossing) and `TRotationalTenonMortiseJoint` (a beam ending at the side of another) are
joints like all others in COMPAS Timber. The [Joint Explorer](t_rotational_tenon_mortise.md#joint-explorer) is a
convenience for finding their parameters, nothing depends on it: set them in your own script, in Grasshopper or anywhere else.

## Getting them

Until they are released, both joints are on the `rotational-joints` branch, see
[Getting it](t_rotational_tenon_mortise.md#getting-it).

## In Python

```python
from compas.geometry import Line, Point, Vector
from compas.tolerance import Tolerance

from compas_timber.connections import XRotationalLapJoint
from compas_timber.elements import Beam
from compas_timber.fabrication import BTLxWriter
from compas_timber.model import TimberModel

up = Vector(0, 0, 1)
male = Beam.from_centerline(Line(Point(-500, 0, 0), Point(500, 0, 0)), width=100, height=100, z_vector=up)
female = Beam.from_centerline(Line(Point(0, -500, 0), Point(0, 500, 0)), width=100, height=100, z_vector=up)

model = TimberModel(tolerance=Tolerance(unit="MM", absolute=1e-3, relative=1e-3))  # in metres without it
model.add_element(male)
model.add_element(female)

XRotationalLapJoint.create(
    model,
    male,
    female,
    angle=15.0,
    section=[[0, 0], [60, 0], [80, 50], [60, 100], [0, 100], [20, 50]],
    taper_angle=2.0,
)

for error in model.process_joinery():
    print(error.debug_info)  # why a joint could not be made, and what to change

male.geometry  # a Brep
BTLxWriter().write(model, "joint.btlx")
```

All parameters are optional: those left out get a default which suits the beams.

## With joint rules

The joints work with the rules of [Timber Design](https://gramaziokohler.github.io/timber_design/), which take the
parameters as keywords:

```python
CategoryRule(XRotationalLapJoint, "A", "B", section=section, extended=True)  # beams of category A are male
DirectRule(TRotationalTenonMortiseJoint, [main_beam, cross_beam], taper_angle=2.0)
```

Use a `CategoryRule` or `DirectRule` for `XRotationalLapJoint`: with a `TopologyRule` it is left open which of the two
beams is the male one. Rules skip beams a joint cannot connect (see below).

The joint menus of Timber Design's Grasshopper components list the joints they know, and these two are not among them
yet. In Grasshopper, make the rule or the joint in a script component instead.

## In a Grasshopper script

[`examples/Grasshopper/rotational_joints.py`](https://github.com/gramaziokohler/compas_timber/blob/rotational-joints/examples/Grasshopper/rotational_joints.py)
is a complete script to start from. It has every parameter of both joints at its top, takes the beams' centerlines and
gives Breps, the axis each beam turns about, a report and a BTLx file.

1. Clone the repository and check out the branch `rotational-joints`.
2. Add a Python 3 Script component (Rhino 8) and paste the script into it.
3. Set `COMPAS_TIMBER` in the script to the folder of your clone.
4. Create the inputs `males` and `females` (list access, type hint Line), `section` (Curve) and `path` (str), and the
   outputs `geometry`, `axes` and `report`. All inputs are optional: without any, the script makes a small frame.

Restart Rhino when it has loaded another version of `compas_timber` before.

## A whole workflow in Grasshopper

[`examples/Grasshopper/timber_grid`](https://github.com/gramaziokohler/compas_timber/tree/rotational-joints/examples/Grasshopper/timber_grid)
goes from centerlines to CNC toolpaths, around Timber Design's own components. The Joint Explorer is the joint designer
there: it opens from Grasshopper with the joints of the structure, and sends its joints back. Its README tells what you need
and how to use it, step by step.

## What to know about them

* **The first beam is the one which is turned in**: the male beam of the lap, the main beam of the tenon.
* **One axis per beam.** A beam goes in with a single turn, so all joints in which it is the first beam must have the
  same `rotation_axis`. COMPAS Timber does not check this, as each joint only knows its own two beams. On which side of
  the beam the axis lies depends on the beams' directions; change it with `flip_axis` and, for the lap,
  `flip_lap_side`. A beam with a tenon at both ends needs `flip_axis=True` at one of them. The example script chooses
  the sides itself.
* **The lap is for beams crossing at right angles**, the male beam within the female beam's height. The tenon also
  joins beams at other angles, lying in one plane.
* **Errors:** `process_joinery()` returns the joints which could not be made. A cut which fails later, when a beam's
  `geometry` is computed, is in the beam's `debug_info`.

## Parameters of XRotationalLapJoint

| Parameter | Meaning | Default |
| --- | --- | --- |
| `rotation_radius` | Distance from the rotation axis to the male beam's centerline. | the male beam's width, more if `extended` needs it |
| `angle` | Tilt of the floor across the male beam, in degrees: sinks it away from the axis. | 15 |
| `cut_plane_bias` | How deep the middle of the floor lies, from the female beam's lap face (0) to the male beam's bottom (1). | 0.5 |
| `flip_lap_side` | The pocket opens out of the female beam's other face. | False |
| `flip_axis` | The axis lies on the other side of the male beam. | False |
| `section` | The section of the joint, a closed polygon: a list of points or a `Polyline`, of which X (along the floor) and Y (across the female beam) are used, at any size. | a rectangle |
| `keep_angles` | Scales the section evenly, so that its angles stay as drawn, e.g. after a dovetail cutter. False stretches it to the floor. | True |
| `taper_angle` | How far the walls turn off their arcs, in degrees: play while turning in, tight at the end. | 0 |
| `extended` | The outer segments of the section run through the full height of the female beam. | False |
| `segments` | With `extended`, the proportions of the outer, middle and outer segment. | the section's own corners, or 1 : 1 : 1 |

Once made, the joint also gives its `rotation_axis` and its `release_angle`, the turn in degrees which frees the male
beam. See `help(XRotationalLapJoint)` for the details, and
[T-Rotational Tenon Mortise](t_rotational_tenon_mortise.md#parameters) for the parameters of the tenon.
