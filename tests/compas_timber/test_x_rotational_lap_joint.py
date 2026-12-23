import json
import math
import re

import pytest
from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Box
from compas.geometry import Frame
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
from compas_timber.connections.cluster import get_clusters_from_joint_candidates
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


def build(male_z=0.0, male_angle=90.0, male_height=SIZE, length=1000.0, keep_angles=False, **kwargs):
    # stretched sections unless asked otherwise: how deep the walls run follows from the floor alone
    model = TimberModel(tolerance=Tolerance(unit="MM"))
    female = Beam.from_centerline(Line(Point(-length / 2, 0, 0), Point(length / 2, 0, 0)), width=SIZE, height=SIZE)
    direction = Vector(math.cos(math.radians(male_angle)), math.sin(math.radians(male_angle)), 0.0)
    male = Beam.from_centerline(Line(Point(0, 0, male_z) - direction * length / 2, Point(0, 0, male_z) + direction * length / 2), width=SIZE, height=male_height)
    model.add_element(female)
    model.add_element(male)
    joint = XRotationalLapJoint.create(model, male, female, keep_angles=keep_angles, **kwargs)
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


@pytest.fixture(scope="module")
def extended():
    # in thirds across the female beam, about an axis at the default radius, the male beam's width
    model, joint, male, female, errors = build(extended=True)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def extended_chevron():
    # in thirds, the middle one split in two at the chevron's corners
    model, joint, male, female, errors = build(section=CHEVRON, extended=True)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def extended_i():
    # at the I's own corners: its flanges reach through the female beam
    model, joint, male, female, errors = build(section=I_SECTION, extended=True)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def extended_tapered():
    model, joint, male, female, errors = build(extended=True, taper_angle=TAPER, segments=[1, 2, 1])
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def extended_tapered_i():
    # its flanges' walls around the hook, further in at the female beam's sides, are below the male beam before they reach
    # its side facing the axis
    model, joint, male, female, errors = build(section=I_SECTION, extended=True, rotation_radius=147.0, angle=20.0, cut_plane_bias=0.55, taper_angle=12.0)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def extended_kept_i():
    # its flanges' slanting edges and its steps as deep as drawn
    model, joint, male, female, errors = build(section=I_SECTION, extended=True, rotation_radius=206.0, angle=20.0, cut_plane_bias=0.55, keep_angles=True)
    assert not errors
    return model, joint, male, female


@pytest.fixture(scope="module")
def kept_chevron():
    model, joint, male, female, errors = build(section=CHEVRON, keep_angles=True, **REFERENCE)
    assert not errors
    return model, joint, male, female


EXTENDED = ["extended", "extended_chevron", "extended_i", "extended_tapered", "extended_tapered_i", "extended_kept_i"]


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
    assert not joint.extended
    assert joint.segments is None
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
        (
            {"extended": True, "rotation_radius": 85.0},
            "the wall around the hook turns back up 106.0 below it, under the centre of its arc: make rotation_radius larger, e.g. 100.0, or taper_angle larger",
        ),
        (
            {"extended": True, "rotation_radius": 120.0, "taper_angle": 12.0},
            "the outer wall turns back up 108.6 below it, under the centre of its arc: make rotation_radius larger, or taper_angle smaller",
        ),
        ({"extended": True, "male_height": 60.0, "male_z": 20.0}, "which the male beam must fill, but it stops 40.0 above the female beam's bottom"),
    ],
)
def test_layouts_and_parameters_the_joint_cannot_be_made_with_are_reported(kwargs, reason):
    _, _, _, _, errors = build(**kwargs)

    assert errors
    assert all(isinstance(error, BeamJoiningError) and reason in error.debug_info for error in errors)


########################################################################
# Extended
########################################################################


def test_an_extended_lap_reaches_through_the_female_beam_by_default(plain, extended):
    _, joint, _, _ = extended

    assert joint.extended
    assert joint.segments is None
    # the male beam's width, which lets the walls of square beams reach a margin below the female beam
    assert joint.rotation_radius == SIZE
    assert joint._layout()["bottom"] == pytest.approx(-1.1 * SIZE)
    assert plain[1]._layout()["bottom"] is None


def test_an_extended_lap_is_fitted_into_the_crossing_of_the_beams(extended):
    _, joint, _, _ = extended
    layout = joint._layout()
    half = layout["male_width"] / 2.0
    inset = 2.0 * XRotationalLapJoint.CLEARANCE_INSET * half

    # in every segment alike: the outer wall meets the lap face at the male beam's far edge, and the wall around the
    # hook, carried on down in the outer segments, runs just inside the crossing's bottom corner by the axis, instead of
    # through the floor's near end
    assert layout["through"] == [True, False, True]
    for _, _, far0, far1, near0, near1 in layout["stretches"]:
        assert far0 == far1 == 0.0
        assert near0 == near1 == pytest.approx(0.4323, abs=1e-4)
    far, near = _floor_point(layout, 0.0), _floor_point(layout, layout["stretches"][0][4])
    assert math.dist(far, layout["far_center"]) == pytest.approx(math.dist((-half, 0.0), layout["far_center"]))
    assert math.dist(near, layout["near_center"]) == pytest.approx(math.dist((half - inset, -layout["female_height"]), layout["near_center"]))


@pytest.mark.parametrize("name", ["extended_chevron", "extended_i", "extended_tapered"])
def test_an_extended_section_keeps_its_shape_scaled_as_a_whole_along_the_floor(name, request):
    _, joint, _, _ = request.getfixturevalue(name)
    layout = joint._layout()
    split, _ = joint._split_section()

    # one scale for all segments, from the floor's far end: the walls of the middle one carry on those of the outer ones,
    # with no steps but the section's own
    scale = layout["stretches"][0][4] / split[0][4]
    assert 0.0 < scale < 1.0
    for given, fitted in zip(split, layout["stretches"]):
        assert fitted == pytest.approx(given[:2] + [s * scale for s in given[2:]], abs=1e-12)


@pytest.mark.parametrize(
    "section, segments, levels, through",
    [
        (None, None, [0.0, 1 / 3, 2 / 3, 1.0], [True, False, True]),
        (None, [1, 2, 1], [0.0, 0.25, 0.75, 1.0], [True, False, True]),
        (None, [2, 1, 1], [0.0, 0.5, 0.75, 1.0], [True, False, True]),
        (CHEVRON, None, [0.0, 1 / 3, 0.5, 2 / 3, 1.0], [True, False, False, True]),
        # an I has outer segments of its own, its flanges
        (I_SECTION, None, [0.0, 0.28, 0.72, 1.0], [True, False, True]),
        (I_SECTION, [1, 1, 1], [0.0, 0.28, 1 / 3, 2 / 3, 0.72, 1.0], [True, True, False, True, True]),
    ],
)
def test_extended_splits_the_section_into_segments(plain, section, segments, levels, through):
    _, _, male, female = plain

    stretches, flags = XRotationalLapJoint(male, female, section=section, extended=True, segments=segments)._split_section()

    assert [stretch[0] for stretch in stretches] + [stretches[-1][1]] == pytest.approx(levels)
    assert flags == through


def test_the_split_stretches_of_a_chevron_keep_its_outline():
    joint = XRotationalLapJoint(*build()[2:4], section=CHEVRON, extended=True, keep_angles=False)

    stretches, _ = joint._split_section()

    # [t0, t1, far0, far1, near0, near1]: at a third of the width, a third of the way from the corners at its ends to that
    # at half of it
    assert stretches[0] == pytest.approx([0.0, 1 / 3, 0.2887, 0.0962, 1.0, 0.8075], abs=1e-4)
    assert stretches[1] == pytest.approx([1 / 3, 0.5, 0.0962, 0.0, 0.8075, 0.7113], abs=1e-4)


def test_without_extended_the_section_is_not_split(plain):
    _, _, male, female = plain

    stretches, flags = XRotationalLapJoint(male, female, section=CHEVRON, segments=[1, 2, 1])._split_section()

    assert stretches == _stretches(CHEVRON)
    assert flags == [False, False]


@pytest.mark.parametrize("segments", [[1, 1], [1, 1, 1, 1], [1, 0, 1], [1, -2, 1]])
def test_segments_must_be_three_proportions_more_than_0(plain, segments):
    _, joint, _, _ = plain

    with pytest.raises(ValueError):
        joint.segments = segments
    assert joint.segments is None


def wall_radii(joint, index):
    """The radius of the wall at both ends of every stretch, as (v, radius): of the outer walls (`index` 2) or of those around
    the hook (4)."""
    layout = joint._layout()
    center = layout["far_center"] if index == 2 else layout["near_center"]
    ends = [(stretch[side], stretch[index + side]) for stretch in layout["stretches"] for side in (0, 1)]
    return [(t * layout["female_width"], math.dist(_floor_point(layout, s), center)) for t, s in ends]


KEPT_LAYOUTS = [
    dict(extended=True, rotation_radius=206.0, angle=20.0, cut_plane_bias=0.55),
    dict(extended=True, rotation_radius=147.0, angle=20.0, cut_plane_bias=0.55, taper_angle=8.0),
    dict(extended=False, rotation_radius=100.0, angle=15.0),
    dict(extended=False, rotation_radius=100.0, angle=15.0, taper_angle=TAPER),
]


@pytest.mark.parametrize("layout", KEPT_LAYOUTS)
def test_keep_angles_gives_walls_the_angles_and_steps_of_the_section(plain, layout):
    _, _, male, female = plain
    joint = XRotationalLapJoint(male, female, section=I_SECTION, keep_angles=True, **layout)

    # drawn from 0 to 1, on a female beam 100 wide: from the sides, the flanges widen by 10 over 28, then step back by 30
    for index, sign in ((2, 1.0), (4, -1.0)):
        radii = wall_radii(joint, index)
        assert [v for v, _ in radii] == pytest.approx([0.0, 28.0, 28.0, 72.0, 72.0, 100.0])
        widest = radii[1][1]
        assert [sign * (widest - radius) for _, radius in radii] == pytest.approx([10.0, 0.0, 30.0, 30.0, 0.0, 10.0], abs=1e-6)


@pytest.mark.parametrize("layout", KEPT_LAYOUTS)
def test_keep_angles_leaves_the_outermost_walls_where_they_are(plain, layout):
    _, _, male, female = plain
    stretched, kept = (XRotationalLapJoint(male, female, section=I_SECTION, keep_angles=keep, **layout) for keep in (False, True))

    for index in (2, 4):
        assert wall_radii(kept, index)[1][1] == pytest.approx(wall_radii(stretched, index)[1][1])
    assert stretched.release_angle == pytest.approx(kept.release_angle)


def test_the_size_of_a_section_does_not_matter_with_keep_angles_but_its_proportions_do(plain):
    _, _, male, female = plain

    def radii(scale_x, scale_y):
        section = [[x * scale_x, y * scale_y] for x, y in I_SECTION]
        return [radius for _, radius in wall_radii(XRotationalLapJoint(male, female, section=section, keep_angles=True, rotation_radius=100.0), 4)]

    assert radii(85.0, 85.0) == pytest.approx(radii(1.0, 1.0))
    assert radii(0.5, 1.0) != pytest.approx(radii(1.0, 1.0), abs=1.0)


def narrowest(joint):
    """The least width of the tongue between the walls, along the floor."""
    layout = joint._layout()
    return math.dist(layout["near"], layout["far"]) * min(stretch[4 + i] - stretch[2 + i] for stretch in layout["stretches"] for i in (0, 1))


def test_the_default_radius_of_an_extended_lap_leaves_a_tongue_between_the_sides_of_its_section():
    deep = [[1.0, 0.0], [0.7, 0.3], [0.7, 0.7], [1.0, 1.0], [0.0, 1.0], [0.3, 0.7], [0.3, 0.3], [0.0, 0.0]]
    joint = build(section=deep, extended=True, keep_angles=True)[1]
    stretched = build(section=deep, extended=True)[1]

    assert joint.rotation_radius > stretched.rotation_radius
    # sides 30 deep each leave 40 between straight walls: half of it, less than a quarter of the beam
    assert narrowest(joint) == pytest.approx(20.0, abs=0.2)

    shallow = build(section=CHEVRON, extended=True, keep_angles=True)[1]
    assert narrowest(shallow) == pytest.approx(25.0, abs=0.2)

    given = build(section=CHEVRON, extended=True, keep_angles=True, rotation_radius=130.0)[1]
    assert given.rotation_radius == 130.0


def test_the_default_radius_stays_for_sides_no_radius_leaves_a_tongue_between(plain):
    _, _, male, female = plain
    # three times as long as wide, each side 140 deep where the beam is 100 wide
    section = [[0.0, 0.0], [3.0, 0.0], [1.6, 0.5], [3.0, 1.0], [0.0, 1.0], [1.4, 0.5]]
    joint = XRotationalLapJoint(male, female, section=section, extended=True)

    assert joint.rotation_radius == XRotationalLapJoint(male, female, extended=True).rotation_radius
    with pytest.raises(BeamJoiningError, match="no tongue is left"):
        joint._layout()


def test_a_section_drawn_as_wide_as_the_floor_leaves_room_for_stays_as_it_is(plain):
    _, _, male, female = plain
    layout = dict(extended=True, rotation_radius=206.0, angle=20.0, cut_plane_bias=0.55)
    room = [radius for _, radius in wall_radii(XRotationalLapJoint(male, female, section=I_SECTION, **layout), 2)][1]
    joint = XRotationalLapJoint(male, female, section=I_SECTION, **layout)
    floor = joint._layout()
    width = max(max(stretch[4:6]) for stretch in floor["stretches"]) * math.dist(floor["near"], floor["far"])
    # the near side moved by what does not fit
    section = [[x * 100.0 - (100.0 - width if x > 0.5 else 0.0), y * 100.0] for x, y in I_SECTION]

    fitted = XRotationalLapJoint(male, female, section=section, **layout)._layout()

    length = math.dist(fitted["near"], fitted["far"])
    assert room == pytest.approx([radius for _, radius in wall_radii(XRotationalLapJoint(male, female, section=section, **layout), 2)][1])
    # as wide everywhere as drawn, but for the walls being measured square to them and the floor along its tilt
    assert [length * (stretch[4] - stretch[2]) for stretch in fitted["stretches"]] == pytest.approx([width - 20.0, width - 60.0, width], abs=0.2)


@pytest.mark.parametrize("extended", [False, True])
def test_keep_angles_changes_nothing_for_a_rectangle(plain, extended):
    _, _, male, female = plain
    stretched, kept = (XRotationalLapJoint(male, female, extended=extended, keep_angles=keep)._layout()["stretches"] for keep in (False, True))

    assert len(kept) == len(stretched)
    for a, b in zip(kept, stretched):
        assert a == pytest.approx(b)


def test_keep_angles_splits_an_edge_through_the_segments_without_a_kink(plain):
    _, _, male, female = plain
    # the chevron's edges run on across the thirds
    joint = XRotationalLapJoint(male, female, section=CHEVRON, extended=True, rotation_radius=206.0, keep_angles=True)

    stretches = joint._layout()["stretches"]
    assert [stretch[0] for stretch in stretches] == pytest.approx([0.0, 1.0 / 3.0, 0.5, 2.0 / 3.0])
    for before, after in (stretches[:2], stretches[2:]):
        for index in (2, 4):
            slopes = [(stretch[index + 1] - stretch[index]) / (stretch[1] - stretch[0]) for stretch in (before, after)]
            assert slopes[0] == pytest.approx(slopes[1])


def test_keep_angles_fails_where_the_sides_of_the_section_meet():
    # sides 45 deep each, with less than 90 between the outer wall and the wall around the hook
    deep = [[0.0, 0.0], [1.0, 0.0], [0.55, 0.5], [1.0, 1.0], [0.0, 1.0], [0.45, 0.5]]
    _, _, _, _, errors = build(section=deep, rotation_radius=100.0, keep_angles=True)

    assert len(errors) == 1
    assert "no tongue is left at Y 0.50" in errors[0].debug_info
    assert not build(section=deep, rotation_radius=100.0)[-1]


def test_segments_are_stored_as_floats(plain):
    _, joint, _, _ = plain

    joint.segments = (1, 2, 1)
    try:
        assert joint.segments == [1.0, 2.0, 1.0]
    finally:
        joint.segments = None


def test_an_extended_lap_is_released_once_the_male_beams_bottom_is_out(extended):
    _, joint, _, _ = extended
    layout = joint._layout()
    _, other, _, _, _ = build(rotation_radius=joint.rotation_radius)

    # in the outer segments, the male beam reaches its bottom, and where the wall around the hook leaves it there, just
    # inside its corner by the axis, it comes out last
    corner = (layout["male_width"] / 2.0 * (1.0 - 2.0 * XRotationalLapJoint.CLEARANCE_INSET), layout["male_bottom"])
    assert joint.release_angle == pytest.approx(math.degrees(math.atan2(-corner[1], layout["radius"] - corner[0])))
    assert other.release_angle < joint.release_angle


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


@pytest.mark.parametrize("name", ["plain", "chevron", "swallowtail", "tapered", "tapered_chevron", "tapered_i"] + EXTENDED)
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


def test_features_of_an_extended_lap(extended):
    _, _, male, female = extended

    # the outer segments through the female beam, without a floor
    assert names(female) == [(FreeContour, "Faces 2A, 3A"), (FreeContour, "Faces 1B, 2B, 3B"), (FreeContour, "Faces 2C, 3C")]
    assert all(isinstance(feature.contour_param_object, NurbsContour) for feature in female.features)
    # the walls of the three segments, which carry on one another, are one each
    assert names(male) == [
        (Pocket, "Face 1"),
        (FreeSurface, "Face 2A-C"),
        (FreeSurface, "Face 3A-C"),
    ]


def test_features_of_an_extended_chevron(extended_chevron):
    _, _, male, female = extended_chevron

    assert names(female) == [
        (FreeContour, "Faces 2A, 3A"),
        (FreeContour, "Faces 1B, 2B, 3B"),
        (FreeContour, "Faces 1C, 2C, 3C"),
        (FreeContour, "Faces 2D, 3D"),
    ]
    assert all(isinstance(feature.contour_param_object, DualContour) for feature in female.features)
    # the walls of either half of the chevron, split by the segments, are one
    assert [name for _, name in names(male)] == ["Face 1", "Face 3 clearance", "Face 2A-B", "Face 2C-D", "Face 3A-B", "Face 3C-D"]


def test_the_walls_of_an_extended_i_are_one_where_the_segments_split_its_web():
    _, _, male, _, errors = build(section=I_SECTION, extended=True, segments=[1, 1, 1])

    assert not errors
    assert [feature.name for feature in male.features if isinstance(feature, FreeSurface)] == ["Face 2A", "Face 2B-D", "Face 2E", "Face 3A", "Face 3B-D", "Face 3E"]


@pytest.mark.parametrize("name", ["extended", "extended_chevron"])
def test_only_the_outer_segments_are_milled_from_below_the_female_beam(name, request):
    _, joint, _, female = request.getfixturevalue(name)
    layout = joint._layout()

    def lowest(feature):
        contour = feature.contour_param_object
        if isinstance(contour, DualContour):
            points = list(contour.principal_contour) + list(contour.associated_contour)
        else:  # the line across below the female beam, or the floor, and the control points of the arcs
            points = [point for segment in contour.segments for point in ((segment.start, segment.end) if isinstance(segment, Line) else segment.points)]
        frame = female.ref_sides[feature.ref_side_index]
        return min((frame.to_world_coordinates(point) - layout["origin"]).dot(layout["z"]) for point in points)

    assert lowest(female.features[0]) <= layout["bottom"] + 1e-6
    assert lowest(female.features[-1]) <= layout["bottom"] + 1e-6
    assert all(lowest(feature) > -layout["female_height"] for feature in female.features[1:-1])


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


def test_btlx_roundtrip_of_an_extended_chevron(extended_chevron):
    model, _, male, female = extended_chevron

    reader = BTLxReader()
    read = reader.xml_to_model(BTLxWriter().model_to_xml(model))

    assert not reader.errors
    assert [names(beam) for beam in read.beams] == [names(female), names(male)]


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


def test_sections_keep_their_angles_by_default(plain):
    _, _, male, female = plain

    assert XRotationalLapJoint(male, female).keep_angles


def test_data_roundtrip_keeps_keep_angles(extended_kept_i, extended_i):
    for model, keep in ((extended_kept_i[0], True), (extended_i[0], False)):
        assert next(iter(json_loads(json_dumps(model)).joints)).keep_angles is keep


def test_data_roundtrip_keeps_extended_and_the_segments(extended_tapered):
    model, joint, _, _ = extended_tapered

    copy = json_loads(json_dumps(model))
    other = list(copy.joints)[0]

    assert other.extended
    assert other.segments == [1.0, 2.0, 1.0]
    assert json.loads(json_dumps(other, minimal=True)) == json.loads(json_dumps(joint, minimal=True))
    assert not copy.process_joinery()


@pytest.mark.parametrize(
    "parameters",
    [
        {},
        {"section": CHEVRON, "extended": True, "segments": [1.0, 2.0, 1.0], "taper_angle": TAPER, "rotation_radius": 120.0, "keep_angles": False},
        {"section": CHEVRON, "angle": 10.0, "cut_plane_bias": 0.6, "flip_lap_side": True, "flip_axis": True, "keep_angles": True},
    ],
)
def test_protobuf_roundtrip(parameters):
    import compas_timber.proto.conversions  # noqa: F401
    from compas_pb import pb_dump_bts
    from compas_pb import pb_load_bts

    model = TimberModel(tolerance=Tolerance(unit="MM"))
    female = Beam.from_centerline(Line(Point(-500, 0, 0), Point(500, 0, 0)), width=SIZE, height=SIZE)
    male = Beam.from_centerline(Line(Point(0, -500, 0), Point(0, 500, 0)), width=SIZE, height=SIZE)
    model.add_element(female)
    model.add_element(male)
    joint = XRotationalLapJoint.create(model, male, female, **parameters)

    copy = pb_load_bts(pb_dump_bts(model))
    other = list(copy.joints)[0]

    assert type(other) is XRotationalLapJoint
    assert json.loads(json_dumps(other, minimal=True)) == json.loads(json_dumps(joint, minimal=True))
    assert not copy.process_joinery()


########################################################################
# Geometry
########################################################################


def tolerance(male, female):
    """How much the beams may overlap, as the arcs of the female beam's pocket are made of straight pieces."""
    return 5e-4 * tongue_volume(male, female)


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", ["plain", "chevron", "swallowtail", "tapered", "tapered_chevron", "tapered_i", "kept_chevron"])
def test_the_male_beam_keeps_what_the_female_beam_loses(name, request):
    _, _, male, female = request.getfixturevalue(name)

    assert tongue_volume(male, female) == pytest.approx(pocket_volume(female), rel=3e-3)


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", ["plain", "chevron", "swallowtail", "tapered", "tapered_chevron", "tapered_i", "kept_chevron"] + EXTENDED)
def test_neither_beam_is_cut_outside_their_crossing(name, request):
    _, joint, male, female = request.getfixturevalue(name)
    layout = joint._layout()
    # the male beam's width along the female beam, the female beam's width, from the lap face to the female beam's bottom
    center = layout["origin"] - layout["z"] * layout["female_height"] / 2.0
    crossing = Brep.from_box(Box(layout["male_width"], layout["female_width"], layout["female_height"], Frame(center, layout["x"], layout["y"])))

    def lost_outside(beam):
        blank = Brep.from_box(beam.blank)
        return (blank.volume - overlap(blank, crossing)) - (beam.geometry.volume - overlap(beam.geometry, crossing))

    # but for the male beam's cuts reaching 1/50000 of the female beam's width past its sides, which keeps their faces
    # from lying on one another
    assert abs(lost_outside(female)) < 1e-4 * tongue_volume(male, female)
    assert abs(lost_outside(male)) < 1e-4 * tongue_volume(male, female)


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", ["tapered", "tapered_i"] + EXTENDED)
def test_nothing_of_the_male_beam_is_left_beyond_the_wall_around_the_hook(name, request):
    # once a fin along the male beam's side facing the axis, the wall ending below the male beam's bottom before that side
    _, joint, male, _ = request.getfixturevalue(name)
    layout = joint._layout()
    half, depth = layout["male_width"] / 2.0, 20.0

    for t0, t1, _, _, near0, near1 in layout["stretches"]:
        # from where the wall is at that depth to that side, clear of the stretch's ends, down from the lap face
        reach = [math.hypot(point[0] - layout["near_center"][0], point[1]) for point in (_floor_point(layout, near0), _floor_point(layout, near1))]
        wall = layout["near_center"][0] - math.sqrt(min(reach) ** 2 - depth**2)
        width = (t1 - t0) * layout["female_width"] - 1.0
        middle = _to_model(layout, ((wall + half) / 2.0, -depth / 2.0), ((t0 + t1) / 2.0 - 0.5) * layout["female_width"])
        beyond = Brep.from_box(Box(half - wall - 0.2, width, depth, Frame(middle, layout["x"], layout["y"])))
        assert overlap(male.geometry, beyond) < 0.01


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", ["extended_i", "extended_tapered_i"])
def test_the_steps_beside_the_hook_are_one_face(name, request):
    # once in pieces, the cuts which make them ending 1/100000 of the female beam's width apart
    _, joint, male, _ = request.getfixturevalue(name)
    layout = joint._layout()
    middle = [stretch for stretch, through in zip(layout["stretches"], layout["through"]) if not through]

    for t in (middle[0][0], middle[-1][1]):
        level = (t - 0.5) * layout["female_width"]
        steps = []
        for face in male.geometry.faces:
            offsets = [Vector.from_start_end(layout["origin"], vertex.point) for vertex in face.vertices]
            # those which come up to the lap face between the walls, on the hook's side of the floor's far end
            beside_hook = any(offset.dot(layout["x"]) > layout["far"][0] and offset.dot(layout["z"]) > -0.01 for offset in offsets)
            if beside_hook and all(abs(offset.dot(layout["y"]) - level) < 0.01 for offset in offsets):
                steps.append(face)
        assert len(steps) == 1


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", EXTENDED)
def test_the_male_beam_of_an_extended_lap_keeps_what_the_female_beam_loses(name, request):
    _, _, male, female = request.getfixturevalue(name)

    # the straight pieces of the arcs of a stretch changing along the width, lying outside the outer wall, now run through
    # the female beam's full height
    assert tongue_volume(male, female) == pytest.approx(pocket_volume(female), rel=5e-3)


@pytest.mark.requires_occ
def test_the_female_beam_is_cut_through_in_the_outer_segments_and_bridged_in_the_middle_one(extended):
    _, joint, male, female = extended
    layout = joint._layout()
    outer = layout["stretches"][0]
    far_center, near_center = layout["far_center"], layout["near_center"]
    far_radius = math.dist(_floor_point(layout, outer[2]), far_center)
    near_radius = math.dist(_floor_point(layout, outer[4]), near_center)

    def box(x0, x1, y0, y1, z0, z1):
        return Brep.from_box(Box(x1 - x0, y1 - y0, z1 - z0, Frame(Point((x0 + x1) / 2.0, (y0 + y1) / 2.0, (z0 + z1) / 2.0), Vector(1, 0, 0), Vector(0, 1, 0))))

    def arc(center, radius, depth):
        # further from the axis the less deep
        return center[0] - math.sqrt(radius**2 - depth**2)

    # in either outer segment, all the way down, in slices 2 deep: between the arcs, the male beam in place of the female
    # beam, which keeps its hook beyond the wall around it, between the arc and the male beam's side
    for y0, y1 in ((-48.0, -20.0), (20.0, 48.0)):
        for depth in (5.0, 25.0, 50.0, 75.0, 95.0):
            far, near = arc(far_center, far_radius, depth + 1.0) + 0.5, arc(near_center, near_radius, depth - 1.0) - 0.5
            between = box(far, near, y0, y1, 49.0 - depth, 51.0 - depth)
            assert overlap(between, female.geometry) == pytest.approx(0.0, abs=1e-3)
            assert overlap(between, male.geometry) == pytest.approx((near - far) * (y1 - y0) * 2.0, rel=1e-6)
            beyond = arc(near_center, near_radius, depth + 1.0) + 0.5
            if beyond < 49.5:
                hook = box(beyond, 49.5, y0, y1, 49.0 - depth, 51.0 - depth)
                assert overlap(hook, female.geometry) == pytest.approx((49.5 - beyond) * (y1 - y0) * 2.0, rel=1e-6)
                assert overlap(hook, male.geometry) == pytest.approx(0.0, abs=1e-3)
    # below the floor, in the middle one, the female beam's bridge
    bridge = box(-5.0, 5.0, -10.0, 10.0, -50.0, -40.0)
    assert overlap(bridge, female.geometry) == pytest.approx(10.0 * 20.0 * 10.0, rel=1e-6)
    assert overlap(bridge, male.geometry) == pytest.approx(0.0, abs=1e-3)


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
@pytest.mark.parametrize("name", ["plain", "chevron", "swallowtail", "tapered", "tapered_chevron", "tapered_i"] + EXTENDED)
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


@pytest.mark.requires_occ
@pytest.mark.parametrize("name", EXTENDED)
def test_the_hooks_of_an_extended_lap_hold_the_male_beam_down(name, request):
    _, _, male, female = request.getfixturevalue(name)

    lifted = male.geometry.transformed(Translation.from_vector(Vector(0, 0, 10)))

    # and those of the outer segments, through the female beam's full height
    assert overlap(lifted, female.geometry) > 20 * tolerance(male, female)


@pytest.mark.requires_occ
def test_a_long_male_beam_across_three_females_is_cut_to_a_valid_solid():
    # as in a grid of 1700: the walls' volumes, once as high as the male beam is long, left cuts out or an invalid solid
    model = TimberModel(tolerance=Tolerance(unit="MM", absolute=1e-6, relative=1e-6))
    females = [Beam.from_centerline(Line(Point(x, 1300, 5100), Point(x, 3800, 5100)), width=SIZE, height=SIZE) for x in (150.0, 1850.0, 3550.0)]
    male = Beam.from_centerline(Line(Point(-250, 2550, 5100), Point(3950, 2550, 5100)), width=SIZE, height=SIZE)
    for beam in females + [male]:
        model.add_element(beam)
    for female in females:
        XRotationalLapJoint.create(model, male, female, angle=15.0, section=CHEVRON)

    assert not model.process_joinery()
    geometry = male.geometry

    assert not male.debug_info
    assert geometry.is_valid


########################################################################
# In workflows of others: any units, sizes and rules
########################################################################


def crossing(male_width, height, female_width, unit="MM", **kwargs):
    scale = 1.0 if unit == "MM" else 0.001
    model = TimberModel(tolerance=Tolerance(unit=unit, absolute=1e-3 * scale, relative=1e-3 * scale))
    beams = []
    for end, width in ((Point(500 * scale, 0, 0), male_width), (Point(0, 500 * scale, 0), female_width)):
        beam = Beam.from_centerline(Line(end * -1.0, end), width=width * scale, height=height * scale, z_vector=Vector(0, 0, 1))
        model.add_element(beam)
        beams.append(beam)
    joint = XRotationalLapJoint.create(model, *beams, **kwargs)
    return model, joint, beams, model.process_joinery()


@pytest.mark.requires_occ
@pytest.mark.parametrize("parameters", [{}, {"section": CHEVRON, "extended": True, "taper_angle": 3.0}])
def test_a_model_in_metres_is_cut_as_one_in_millimetres(parameters):
    results = []
    for unit, scale in (("MM", 1.0), ("M", 0.001)):
        model, _, beams, errors = crossing(100.0, 100.0, 100.0, unit, **parameters)
        assert not errors
        volumes = [beam.geometry.volume / scale**3 for beam in beams]
        assert not any(beam.debug_info for beam in beams)
        xml = BTLxWriter().model_to_xml(model)  # in mm, whatever the model's units
        processings = re.sub(r'(GUID|ProcessID)="[^"]*"', "", xml[xml.find("<Processings") :])
        results.append((volumes, [float(number) for number in re.findall(r"-?\d+\.\d+", processings)]))

    (volumes, numbers), (volumes_in_metres, numbers_in_metres) = results
    assert volumes_in_metres == pytest.approx(volumes, rel=1e-5)
    assert numbers_in_metres == pytest.approx(numbers, abs=2e-3)


@pytest.mark.requires_occ
def test_a_joint_without_room_is_reported_and_leaves_the_beams_whole_in_metres():
    _, _, beams, errors = crossing(100.0, 100.0, 100.0, "M", rotation_radius=0.01)

    assert errors
    assert [beam.geometry.volume for beam in beams] == pytest.approx([0.01, 0.01])


@pytest.mark.requires_occ
def test_every_cut_of_the_female_beam_removes_the_joint_and_not_the_rest():
    # one of these cutters used to come out of its faces inside out, now and then: all but the joint was removed
    section = [[0, 0], [50, 0], [50, 30], [70, 30], [70, 70], [50, 70], [50, 100], [0, 100]]
    _, _, (male, female), errors = crossing(60.0, 100.0, 120.0, section=section, extended=True, taper_angle=5.0, angle=10.0, flip_axis=True)

    assert not errors
    assert female.geometry.volume > 0.95 * female.blank.volume
    assert overlap(male.geometry, female.geometry) < 200.0


@pytest.mark.requires_occ
def test_no_cut_is_lost():
    # OpenCascade left the middle pocket of the female beam uncut, with only its outline on the beam
    section = [[0, 0], [60, 0], [60, 100], [0, 100], [20, 80], [20, 20]]
    _, _, (male, female), errors = crossing(80.0, 80.0, 160.0, section=section, extended=True, taper_angle=5.0, angle=10.0, flip_axis=True)

    assert not errors
    assert not male.debug_info and not female.debug_info
    assert overlap(male.geometry, female.geometry) < 200.0


@pytest.mark.requires_occ
def test_tapered_walls_which_would_meet_below_the_female_beam_stop_short_of_it():
    _, joint, (male, female), errors = crossing(60.0, 80.0, 80.0, section=CHEVRON, extended=True, taper_angle=5.0, angle=10.0)

    assert not errors
    assert overlap(male.geometry, female.geometry) < 200.0
    for feature in female.features:
        contour = feature.contour_param_object
        outlines = [contour.principal_contour, contour.associated_contour] if isinstance(contour, DualContour) else [contour.to_polyline()]
        assert not any(crosses_itself(outline.points) for outline in outlines)


def test_tapered_walls_which_meet_inside_the_female_beam_are_reported():
    _, _, (male, female), errors = crossing(60.0, 140.0, 120.0, section=CHEVRON, extended=True, taper_angle=5.0, angle=10.0)

    assert "meet inside the female beam: make taper_angle smaller" in errors[0].debug_info
    assert not male.features and not female.features


def crosses_itself(points):
    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    pieces = list(zip(points, points[1:]))
    for i, (a, b) in enumerate(pieces):
        for c, d in pieces[i + 2 : len(pieces) - (i == 0)]:
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


def test_made_from_the_beams_which_meet_as_joint_rules_do():
    model = TimberModel(tolerance=Tolerance(unit="MM", absolute=1e-3, relative=1e-3))
    males = [Beam.from_centerline(Line(Point(-300, y, 0), Point(900, y, 0)), width=SIZE, height=SIZE, z_vector=Vector(0, 0, 1)) for y in (0, 600)]
    females = [Beam.from_centerline(Line(Point(x, -300, 0), Point(x, 900, 0)), width=SIZE, height=SIZE, z_vector=Vector(0, 0, 1)) for x in (0, 600)]
    for beam in males + females:
        model.add_element(beam)
    model.connect_adjacent_beams()

    clusters = get_clusters_from_joint_candidates(list(model.joint_candidates))
    for cluster in clusters:
        pair = sorted(cluster.elements, key=males.__contains__, reverse=True)
        assert XRotationalLapJoint.element_count_complies(pair)
        assert XRotationalLapJoint.check_elements_compatibility(pair)
        XRotationalLapJoint.promote_cluster(model, cluster, reordered_elements=pair, section=CHEVRON)

    assert not model.process_joinery()
    assert len(model.joints) == 4
    assert all(joint.male_beam in males and joint.female_beam in females for joint in model.joints)
    assert all(beam.features for beam in males + females)
