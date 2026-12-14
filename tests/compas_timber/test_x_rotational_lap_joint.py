import json
import math
import re

import pytest
from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Rotation
from compas.geometry import Translation
from compas.geometry import Vector
from compas.geometry import distance_point_line
from compas.tolerance import Tolerance
from compas_brep import Brep

from compas_timber.btlx import BTLxReader
from compas_timber.connections import XRotationalLapJoint
from compas_timber.connections.x_rotational_lap import _floor_point
from compas_timber.connections.x_rotational_lap import _rotated
from compas_timber.connections.x_rotational_lap import _stretches
from compas_timber.connections.x_rotational_lap import _to_model
from compas_timber.elements import Beam
from compas_timber.errors import BeamJoiningError
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import DualContour
from compas_timber.fabrication import FreeContour
from compas_timber.fabrication import FreeSurface
from compas_timber.fabrication import NurbsContour
from compas_timber.fabrication import Pocket
from compas_timber.model import TimberModel

# the female beam along x, the male beam along y, both 100 x 100 with their centerlines in the plane z = 0: the male
# beam fills the female beam's height, its top flush with the female beam's top, the lap face, at z = 50
SIZE = 100.0
# the joint of the Grasshopper definition this joint was made from, and the floor it makes there
REFERENCE = {"rotation_radius": 85.0, "angle": 13.0}
REFERENCE_NEAR, REFERENCE_FAR, REFERENCE_RELEASE = (50.0, -40.076), (-35.972, -59.924), 48.87
CHEVRON = [[1.0, 0.0], [0.7113, 0.5], [1.0, 1.0], [0.2887, 1.0], [0.0, 0.5], [0.2887, 0.0]]
TAPER = 6.0
# an I across the female beam: the outer wall of its stem starts from the floor well inside its far end
I_SECTION = [[0.1, 1.0], [0.0, 0.72], [0.3, 0.72], [0.3, 0.28], [0.0, 0.28], [0.1, 0.0], [0.9, 0.0], [1.0, 0.28], [0.7, 0.28], [0.7, 0.72], [1.0, 0.72], [0.9, 1.0]]


def build(male_z=0.0, male_angle=90.0, male_height=SIZE, length=1000.0, **kwargs):
    model = TimberModel(tolerance=Tolerance(unit="MM"))
    female = Beam.from_centerline(Line(Point(-length / 2, 0, 0), Point(length / 2, 0, 0)), width=SIZE, height=SIZE)
    direction = Vector(math.cos(math.radians(male_angle)), math.sin(math.radians(male_angle)), 0.0)
    male = Beam.from_centerline(Line(Point(0, 0, male_z) - direction * length / 2, Point(0, 0, male_z) + direction * length / 2), width=SIZE, height=male_height)
    model.add_element(female)
    model.add_element(male)
    joint = XRotationalLapJoint.create(model, male, female, **kwargs)
    errors = model.process_joinery()
    return model, joint, male, female, errors


def overlap(a, b):
    return sum(abs(piece.volume) for piece in Brep.from_boolean_intersection(a, b))


def tongue_volume(male, female):
    """What the male beam keeps inside of the female beam."""
    return overlap(male.geometry, Brep.from_box(female.blank))


def pocket_volume(female):
    return female.blank.volume - female.geometry.volume


def names(beam):
    return [(type(feature), feature.name) for feature in beam.features]


def wall_axis(joint, center):
    """The axis of the arcs of a wall, through their centre, along the rotation axis."""
    layout = joint._layout()
    half = layout["female_width"] / 2.0
    return Line(_to_model(layout, center, -half), _to_model(layout, center, half))


@pytest.fixture(scope="module")
def plain():
    model, joint, male, female, errors = build(**REFERENCE)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def chevron():
    model, joint, male, female, errors = build(section=CHEVRON, **REFERENCE)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def swallowtail():
    # notched at the far end: a far clearance and outer walls in two stretches, with beams 1200 long
    model, joint, male, female, errors = build(section=[[0, 0], [1, 0], [1, 1], [0, 1], [0.3, 0.5]], length=1200.0)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def tapered():
    model, joint, male, female, errors = build(taper_angle=TAPER, **REFERENCE)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def tapered_chevron():
    model, joint, male, female, errors = build(section=CHEVRON, taper_angle=TAPER, **REFERENCE)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def tapered_i():
    model, joint, male, female, errors = build(section=I_SECTION, rotation_radius=70.0, angle=15.0, cut_plane_bias=0.65, taper_angle=11.5)
    assert not errors
    return model, joint, male, female


########################################################################
# Parameters and layout
########################################################################


def test_defaults():
    _, joint, male, female, errors = build()

    assert not errors
    assert joint.rotation_radius == SIZE  # the male beam's width
    assert joint.angle == 15.0
    assert joint.cut_plane_bias == 0.5
    assert joint.section is None
    assert joint.taper_angle == 0.0
    assert joint.male_beam is male
    assert joint.female_beam is female


def test_floor_and_release_angle_match_the_reference(plain):
    _, joint, _, _ = plain
    layout = joint._layout()

    assert layout["near"] == pytest.approx(REFERENCE_NEAR, abs=1e-3)
    assert layout["far"] == pytest.approx(REFERENCE_FAR, abs=1e-3)
    assert joint.release_angle == pytest.approx(REFERENCE_RELEASE, abs=1e-2)


def test_rotation_axis_lies_on_the_lap_face_across_the_female_beam(plain):
    _, joint, _, _ = plain
    axis = joint.rotation_axis

    assert list(axis.start) == pytest.approx([85.0, -50.0, 50.0])
    assert list(axis.end) == pytest.approx([85.0, 50.0, 50.0])


def test_flip_axis_puts_the_axis_on_the_other_side():
    _, joint, _, _, errors = build(flip_axis=True, **REFERENCE)

    assert not errors
    assert distance_point_line(Point(-85.0, 0.0, 50.0), joint.rotation_axis) == pytest.approx(0.0)
    assert joint.rotation_axis.direction.dot(Vector(0, -1, 0)) == pytest.approx(1.0)


def test_a_male_beam_below_the_lap_face():
    # 60 high, from 40 below the female beam's centerline: its top 30 below the female beam's top
    _, joint, _, female, errors = build(male_z=-10.0, male_height=60.0, flip_lap_side=True, **REFERENCE)

    assert not errors
    # below the female beam's centerline, the male beam faces its bottom, unless the lap side is flipped
    assert female.ref_sides[joint.female_lap_side_index].normal.dot(Vector(0, 0, 1)) == pytest.approx(1.0)
    assert joint._layout()["male_top"] == pytest.approx(-30.0)


def test_section_is_stored_as_points_without_closing_point(plain):
    _, joint, _, _ = plain

    joint.section = [Point(0, 0, 0), Point(1, 0, 0), Point(1, 1, 0), Point(0, 1, 0), Point(0, 0, 0)]
    try:
        assert joint.section == [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
    finally:
        joint.section = None


@pytest.mark.parametrize(
    "section",
    [
        [[0, 0], [1, 0], [1, 1], [0.7, 1], [0.7, 0.3], [0.3, 0.3], [0.3, 1], [0, 1]],  # a U: a line across it crosses it twice
        [[0, 0], [1, 0]],
        [[0, 0], [1, 0], [2, 0]],
        [[0, 0], [1, 0.25], [1, 0.75], [0, 1]],  # a point at Y = 0 and 1: the tongue would come off the male beam
        [[0, 0], [1, 0], [0.5, 1]],  # a point at Y = 1
    ],
)
def test_sections_the_joint_cannot_be_made_with(plain, section):
    _, joint, _, _ = plain

    with pytest.raises(ValueError):
        joint.section = section
    assert joint.section is None


def test_stretches_of_a_chevron():
    stretches = _stretches(CHEVRON)

    # [t0, t1, far0, far1, near0, near1]: the corners at half the width split it in two
    assert stretches == [pytest.approx([0.0, 0.5, 0.2887, 0.0, 1.0, 0.7113]), pytest.approx([0.5, 1.0, 0.0, 0.2887, 0.7113, 1.0])]


def test_check_elements_compatibility():
    _, joint, male, female, _ = build()
    _, _, skew, _, _ = build(male_angle=80.0)

    assert XRotationalLapJoint.check_elements_compatibility([male, female])
    assert not XRotationalLapJoint.check_elements_compatibility([skew, female])
    with pytest.raises(BeamJoiningError):
        XRotationalLapJoint.check_elements_compatibility([skew, female], raise_error=True)


@pytest.mark.parametrize(
    "kwargs, reason",
    [
        ({"rotation_radius": 50.0}, "outside the male beam"),
        ({"cut_plane_bias": 0.0}, "cut_plane_bias"),
        ({"cut_plane_bias": 1.2}, "cut_plane_bias"),
        ({"angle": 80.0}, "rises to the female beam's lap face"),
        ({"angle": -60.0}, "through the female beam's bottom"),
        ({"male_z": 20.0}, "rises 20.0 above"),
        ({"male_z": 120.0}, "do not overlap"),
        ({"male_angle": 80.0}, "right angles"),
        ({"taper_angle": -1.0}, "taper_angle must be 0 or more"),
        ({"taper_angle": 40.0}, "with this layout, at most 33.6, where the wall around the hook would stand upright"),
    ],
)
def test_layouts_and_parameters_the_joint_cannot_be_made_with_are_reported(kwargs, reason):
    _, _, _, _, errors = build(**kwargs)

    assert errors
    assert all(isinstance(error, BeamJoiningError) and reason in error.debug_info for error in errors)


########################################################################
# Taper
########################################################################


def test_a_taper_moves_the_centres_of_the_walls_along_the_lap_face(plain, tapered):
    plain_layout, layout = plain[1]._layout(), tapered[1]._layout()
    axis = (layout["radius"], 0.0)

    assert plain_layout["near_center"] == plain_layout["far_center"] == axis
    # that of the outer walls towards the male beam, that of the walls around the hook away from it
    assert layout["near_center"][1] == layout["far_center"][1] == 0.0
    assert layout["far_center"][0] < axis[0] < layout["near_center"][0]


def test_tapered_walls_meet_the_lap_face_where_walls_without_taper_do(plain, tapered):
    def tops(layout):
        return [center[0] - math.hypot(end[0] - center[0], end[1] - center[1]) for end, center in ((layout["near"], layout["near_center"]), (layout["far"], layout["far_center"]))]

    assert tops(tapered[1]._layout()) == pytest.approx(tops(plain[1]._layout()), abs=1e-9)
    assert tops(plain[1]._layout())[1] == pytest.approx(-SIZE / 2.0)  # the outer wall, along the male beam's far side


def test_tapered_walls_turn_off_the_arcs_about_the_axis_by_the_taper_at_the_floor(tapered):
    layout = tapered[1]._layout()
    axis = (layout["radius"], 0.0)

    for end, center in ((layout["near"], layout["near_center"]), (layout["far"], layout["far_center"])):
        turn = math.atan2(end[1] - center[1], end[0] - center[0]) - math.atan2(end[1] - axis[1], end[0] - axis[0])
        assert math.degrees(abs(turn)) == pytest.approx(TAPER, abs=1e-6)


def test_a_taper_shortens_the_floor_at_both_ends(plain, tapered):
    near, far = plain[1]._layout()["near"], plain[1]._layout()["far"]
    layout = tapered[1]._layout()

    for end in (layout["near"], layout["far"]):
        # on the floor without taper
        assert (near[0] - far[0]) * (end[1] - far[1]) - (near[1] - far[1]) * (end[0] - far[0]) == pytest.approx(0.0, abs=1e-6)
    assert far[0] + 1.0 < layout["far"][0] < layout["near"][0] < near[0] - 1.0


def test_the_tapered_tongue_has_play_once_it_turns(tapered):
    layout = tapered[1]._layout()
    axis = (layout["radius"], 0.0)
    near, far, near_center, far_center = layout["near"], layout["far"], layout["near_center"], layout["far_center"]

    plays = []
    for angle in (5.0, 15.0):
        # the floor's ends, turned out about the axis, lie inside the outer wall and off the wall around the hook
        turned_near, turned_far = (_rotated(point, axis, -math.radians(angle)) for point in (near, far))
        far_play = math.hypot(far[0] - far_center[0], far[1]) - math.hypot(turned_far[0] - far_center[0], turned_far[1])
        near_play = math.hypot(turned_near[0] - near_center[0], turned_near[1]) - math.hypot(near[0] - near_center[0], near[1])
        plays.append((far_play, near_play))

    assert plays[0] == pytest.approx((1.101, 0.485), abs=1e-3)
    assert plays[1] == pytest.approx((2.662, 1.308), abs=1e-3)


@pytest.mark.parametrize("name", ["plain", "chevron", "swallowtail", "tapered", "tapered_chevron", "tapered_i"])
def test_the_sweep_brings_every_wall_of_every_stretch_a_margin_above_the_lap_face(name, request):
    layout = request.getfixturevalue(name)[1]._layout()

    for stretch in request.getfixturevalue(name)[1]._section_stretches():
        ends = [(s, layout["far_center"]) for s in stretch[2:4]] + [(s, layout["near_center"]) for s in stretch[4:6]]
        for s, center in ends:
            assert _rotated(_floor_point(layout, s), center, -layout["sweep"])[1] >= layout["margin"] - 1e-6


########################################################################
# Features
########################################################################


def test_features_of_a_plain_lap(plain):
    _, _, male, female = plain

    assert names(female) == [(FreeContour, "Faces 1, 2, 3")]
    assert isinstance(female.features[0].contour_param_object, NurbsContour)
    assert names(male) == [(Pocket, "Face 1"), (FreeSurface, "Face 2"), (FreeSurface, "Face 3")]


def test_features_of_a_chevron(chevron):
    _, _, male, female = chevron

    assert names(female) == [(FreeContour, "Faces 1A, 2A, 3A"), (FreeContour, "Faces 1B, 2B, 3B")]
    assert all(isinstance(feature.contour_param_object, DualContour) for feature in female.features)
    # each stretch milled from the female beam's side closer to it
    assert [female.ref_sides[feature.ref_side_index].normal.y for feature in female.features] == pytest.approx([-1.0, 1.0])
    assert names(male) == [
        (Pocket, "Face 1"),
        (FreeContour, "Face 2 clearance"),
        (FreeContour, "Face 3 clearance"),
        (FreeSurface, "Face 2A"),
        (FreeSurface, "Face 2B"),
        (FreeSurface, "Face 3A"),
        (FreeSurface, "Face 3B"),
    ]


def test_features_of_a_tapered_lap(tapered):
    _, _, male, female = tapered

    # still exact arcs, about the centres of the walls
    assert names(female) == [(FreeContour, "Faces 1, 2, 3")]
    assert isinstance(female.features[0].contour_param_object, NurbsContour)
    # the floor stops short of the male beam's side facing the axis: what lies beyond it is milled through the male beam
    assert names(male) == [(Pocket, "Face 1"), (FreeContour, "Face 2 clearance"), (FreeSurface, "Face 2"), (FreeSurface, "Face 3")]


def test_walls_are_milled_around_the_hook_from_the_top_and_outside_from_the_bottom(plain):
    _, _, male, _ = plain
    up = Vector(0, 0, 1)

    sides = {feature.name: male.ref_sides[feature.ref_side_index].normal.dot(up) for feature in male.features}

    assert sides == pytest.approx({"Face 1": -1.0, "Face 2": 1.0, "Face 3": -1.0})


@pytest.mark.parametrize("name", ["plain", "tapered"])
def test_walls_of_a_plain_lap_are_exact_cylinders_about_their_centres(name, request):
    _, joint, male, _ = request.getfixturevalue(name)
    layout = joint._layout()
    walls = {"Face 2": (layout["near"], layout["near_center"]), "Face 3": (layout["far"], layout["far_center"])}
    surfaces = [feature for feature in male.features if isinstance(feature, FreeSurface)]

    assert [feature.name for feature in surfaces] == ["Face 2", "Face 3"]
    for feature in surfaces:
        floor_end, center = walls[feature.name]
        axis = wall_axis(joint, center)
        surface = feature.surface.to_surface().transformed(male.ref_sides[feature.ref_side_index].to_transformation())
        radius = math.hypot(floor_end[0] - center[0], floor_end[1] - center[1])
        for u in (0.0, 0.3, 0.7, 1.0):
            for v in (0.0, 0.5, 1.0):
                assert distance_point_line(surface.point_at(u, v), axis) == pytest.approx(radius, abs=1e-9)
    if name == "plain":
        assert wall_axis(joint, layout["near_center"]) == joint.rotation_axis


@pytest.mark.parametrize("name", ["chevron", "tapered_chevron"])
def test_dual_contour_is_nowhere_inside_the_outer_wall(name, request):
    _, joint, _, female = request.getfixturevalue(name)
    layout = joint._layout()
    axis = wall_axis(joint, layout["far_center"])

    for feature, stretch in zip(female.features, _stretches(CHEVRON)):
        contour = feature.contour_param_object
        ref_side = female.ref_sides[feature.ref_side_index].to_transformation()
        far_ends = [stretch[2], stretch[3]] if feature.ref_side_index == layout["female_low_side"] else [stretch[3], stretch[2]]
        for polyline, far in zip((contour.principal_contour, contour.associated_contour), far_ends):
            point = _floor_point(layout, far)
            outer = math.hypot(point[0] - layout["far_center"][0], point[1])
            points = polyline.transformed(ref_side).points
            pieces = [(start, end) for start, end in zip(points[:-1], points[1:]) if min(distance_point_line(start, axis), distance_point_line(end, axis)) > outer - 1e-6]
            assert len(pieces) > 2  # the outer wall
            for start, end in pieces:
                assert distance_point_line((start + end) * 0.5, axis) >= outer - 1e-6
            # the pieces between the ends touch the wall in their middle
            assert min(distance_point_line((start + end) * 0.5, axis) for start, end in pieces) == pytest.approx(outer, abs=1e-6)


def test_btlx_names_the_processings(chevron):
    model, _, _, _ = chevron

    xml = BTLxWriter().model_to_xml(model)

    assert re.findall(r'<(FreeContour|FreeSurface|Pocket) Name="([^"]*)"', xml) == [
        ("FreeContour", "Faces 1A, 2A, 3A"),
        ("FreeContour", "Faces 1B, 2B, 3B"),
        ("Pocket", "Face 1"),
        ("FreeContour", "Face 2 clearance"),
        ("FreeContour", "Face 3 clearance"),
        ("FreeSurface", "Face 2A"),
        ("FreeSurface", "Face 2B"),
        ("FreeSurface", "Face 3A"),
        ("FreeSurface", "Face 3B"),
    ]


def test_btlx_roundtrip(chevron):
    model, _, male, female = chevron

    reader = BTLxReader()
    read = reader.xml_to_model(BTLxWriter().model_to_xml(model))

    assert not reader.errors
    assert [names(beam) for beam in read.beams] == [names(female), names(male)]


def test_data_roundtrip(chevron):
    model, joint, _, _ = chevron

    copy = json_loads(json_dumps(model))
    other = list(copy.joints)[0]

    assert isinstance(other, XRotationalLapJoint)
    assert json.loads(json_dumps(other, minimal=True)) == json.loads(json_dumps(joint, minimal=True))
    assert other.section == CHEVRON
    assert not copy.process_joinery()


def test_data_roundtrip_keeps_the_taper(tapered_chevron):
    model, joint, _, _ = tapered_chevron

    copy = json_loads(json_dumps(model))
    other = list(copy.joints)[0]

    assert other.taper_angle == TAPER
    assert json.loads(json_dumps(other, minimal=True)) == json.loads(json_dumps(joint, minimal=True))
    assert not copy.process_joinery()


########################################################################
# Geometry
########################################################################


def tolerance(male, female):
    """How much the beams may overlap, as the arcs of the female beam's pocket are made of straight pieces."""
    return 5e-4 * tongue_volume(male, female)


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", ["plain", "chevron", "swallowtail", "tapered", "tapered_chevron", "tapered_i"])
def test_the_male_beam_keeps_what_the_female_beam_loses(name, request):
    _, _, male, female = request.getfixturevalue(name)

    assert tongue_volume(male, female) == pytest.approx(pocket_volume(female), rel=3e-3)


@pytest.mark.requires_occ
def test_tongue_of_a_plain_lap_is_the_section_across_the_width(plain):
    _, joint, male, female = plain
    layout = joint._layout()
    near, far, center = layout["near"], layout["far"], layout["radius"]
    inner, outer = math.hypot(near[0] - center, near[1]), math.hypot(far[0] - center, far[1])

    def sector(radius, point):
        # from the floor's end up to the lap face, about the axis: the area between the arc and the chord from the
        # axis, as a sector less a triangle, measured from the axis
        angle = math.pi + math.atan2(point[1], point[0] - center)
        return radius**2 * angle / 2.0

    # the area swept by the floor about the axis, from where it lies to the lap face, less the triangles the floor's
    # ends make with the axis
    triangle = abs((near[0] - center) * (far[1]) - (far[0] - center) * (near[1])) / 2.0
    area = sector(outer, far) - sector(inner, near) + triangle

    assert tongue_volume(male, female) == pytest.approx(area * SIZE, rel=1e-3)


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", ["plain", "chevron", "swallowtail", "tapered", "tapered_chevron", "tapered_i"])
def test_the_male_beam_swings_out_about_the_axis(name, request):
    _, joint, male, female = request.getfixturevalue(name)
    axis = joint.rotation_axis
    allowed = tolerance(male, female)

    for angle in (0.0, 20.0, joint.release_angle, 75.0):
        swung = male.geometry.transformed(Rotation.from_axis_and_angle(axis.direction, math.radians(angle), point=axis.start))
        assert overlap(swung, female.geometry) < allowed


@pytest.mark.requires_occ
def test_the_halves_of_a_symmetric_tapered_pocket_remove_alike():
    # a notch reaching almost to the floor's near end: the arcs of the far ends of its stretches, turned about the centre
    # of the outer walls, are far from lying on a line with those of the near ends, unlike the floor turned about the axis
    _, _, _, female, errors = build(section=[[0, 0], [1, 0], [1, 1], [0, 1], [0.95, 0.5]], taper_angle=5.0)
    to_local = female.transformation_to_local()

    removed = [
        Brep.from_box(female.blank.transformed(to_local)).volume - feature.apply(Brep.from_box(female.blank.transformed(to_local)), female).volume for feature in female.features
    ]

    assert not errors
    # the triangles of the side faces of the two halves, mirror images, lie on either side of the faces between the arcs
    assert removed[0] == pytest.approx(removed[1], rel=0.015)


@pytest.mark.requires_occ
def test_the_female_beam_keeps_nothing_over_the_outer_wall_of_the_stem_of_an_i(tapered_i):
    # turned about the centre of the outer walls, the stem's outer wall needs more of a turn to come out than the floor's
    # far end: swept only as far as that, it stayed under the lap face, and the line across above the lap face dipped
    # under it there, leaving a sliver of the female beam over the pocket
    _, joint, _, female = tapered_i
    layout = joint._layout()

    def v_and_z(point):
        return (point - layout["origin"]).dot(layout["y"]), (point - layout["origin"]).dot(layout["z"])

    stem = 0.22 * SIZE
    under = []
    for face in female.geometry.faces:
        corners = [v_and_z(vertex.point) for vertex in face.vertices]
        if all(abs(v) < stem + 1e-6 and -5.0 < z < 1e-6 for v, z in corners) and min(z for _, z in corners) < -1e-4:
            under.append(corners)

    assert not under


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", ["plain", "chevron", "swallowtail", "tapered", "tapered_chevron", "tapered_i"])
def test_the_hook_holds_the_male_beam_down(name, request):
    _, _, male, female = request.getfixturevalue(name)

    lifted = male.geometry.transformed(Translation.from_vector(Vector(0, 0, 10)))

    assert overlap(lifted, female.geometry) > 20 * tolerance(male, female)
