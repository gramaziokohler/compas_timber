"""How the beams of a joint come apart: the insertion rules of the joint explorer (0014_joint_explorer.py), whose
"Explode" plays the assembly of a joint backwards. They are in a module of their own for other programs to use, e.g. to
play the assembly of a whole structure. Each rule takes a joint and returns how its beams move out of it.

"""

import math

from compas.geometry import Rotation
from compas.geometry import Translation
from compas.geometry import Vector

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


# the rule of each joint class the explorer offers with one, as its joint types use them
RULES = {
    "LButtJoint": along_main_axis,
    "LLapJoint": apart_from_the_lap,
    "LFrenchRidgeLapJoint": apart_from_the_lap,
    "LTenonMortiseJoint": off_the_cross_face,
    "TButtJoint": along_main_axis,
    "TLapJoint": apart_from_the_lap,
    "TBirdsmouthJoint": off_the_seat,
    "TDovetailJoint": out_of_the_dovetail,
    "TStepJoint": along_main_axis,
    "TTenonMortiseJoint": off_the_cross_face,
    "TRotationalTenonMortiseJoint": about_the_rotation_axis,
    "XLapJoint": apart_from_the_lap,
    "XNotchJoint": out_of_the_notch,
    "XRotationalLapJoint": about_the_lap_axis,
    "ISimpleScarf": apart_from_the_scarf,
}


def rule_for(joint):
    """The insertion rule of a joint, by its class, or None."""
    return RULES.get(type(joint).__name__)
