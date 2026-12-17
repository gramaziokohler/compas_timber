import os

import compas
import pytest
from compas.data import json_load
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Vector
from compas.tolerance import TOL

from compas_timber.connections import JointTopology
from compas_timber.connections import LButtJoint
from compas_timber.connections import ILapJoint
from compas_timber.connections import LLapJoint
from compas_timber.connections import TButtJoint
from compas_timber.connections import TLapJoint
from compas_timber.connections import XLapJoint
from compas_timber.connections import find_neighboring_elements
from compas_timber.connections.joint import location_from_centerlines
from compas_timber.elements import Beam
from compas_timber.model import TimberModel


@pytest.fixture
def example_model():
    path = os.path.abspath(r"data/lines.json")
    centerlines = json_load(path)
    w = 0.12
    h = 0.06
    model = TimberModel()
    for line in centerlines:
        b = Beam.from_centerline(line, w, h)
        model.add_element(b)
    return model


@pytest.fixture
def l_topo_beams():
    w = 0.2
    h = 0.2
    lines = [
        Line(Point(x=0.0, y=1.0, z=0.0), Point(x=1.0, y=1.0, z=0.0)),
        Line(Point(x=1.0, y=1.0, z=0.0), Point(x=1.0, y=0.0, z=0.0)),
    ]
    return [Beam.from_centerline(line, w, h) for line in lines]


@pytest.fixture
def t_topo_beams():
    w = 0.2
    h = 0.2
    cross = Line(Point(x=1.0, y=2.0, z=0.0), Point(x=3.0, y=2.0, z=0.0))
    main = Line(Point(x=2.0, y=2.0, z=0.0), Point(x=2.0, y=1.0, z=0.0))
    return Beam.from_centerline(main, w, h), Beam.from_centerline(cross, w, h)


@pytest.fixture
def x_topo_beams():
    w = 0.2
    h = 0.2
    lines = [
        Line(Point(x=3.0, y=1.0, z=0.0), Point(x=4.0, y=0.0, z=0.0)),
        Line(Point(x=3.0, y=0.0, z=0.0), Point(x=4.0, y=1.0, z=0.0)),
    ]
    return [Beam.from_centerline(line, w, h) for line in lines]


@pytest.fixture
def i_topo_beams():
    w = 0.2
    h = 0.2
    lines = [
        Line(Point(x=0.0, y=1.0, z=0.0), Point(x=1.0, y=1.0, z=0.0)),
        Line(Point(x=1.0, y=1.0, z=0.0), Point(x=2.0, y=1.0, z=0.0)),
    ]
    return [Beam.from_centerline(line, w, h) for line in lines]


def test_create(mocker):
    mocker.patch("compas_timber.connections.Joint.add_features")
    # try create with beams
    model = TimberModel()
    b1 = Beam(Frame.worldXY(), length=1.0, width=0.1, height=0.1)
    b2 = Beam(Frame.worldYZ(), length=1.0, width=0.1, height=0.1)
    model.add_element(b1)
    model.add_element(b2)
    _ = TButtJoint.create(model, b1, b2)

    assert len(list(model.elements())) == 2
    assert len(list(model.joints)) == 1


def test_deepcopy(mocker, t_topo_beams):
    mocker.patch("compas_timber.connections.Joint.add_features")
    model = TimberModel()
    beam_a, beam_b = t_topo_beams
    model.add_element(beam_a)
    model.add_element(beam_b)
    t_butt = TButtJoint.create(model, beam_a, beam_b)
    model_copy = model.copy()

    assert model_copy is not model
    assert model_copy.beams
    assert model_copy.joints

    t_butt_copy = list(model_copy.joints)[0]
    assert t_butt_copy is not t_butt
    assert t_butt_copy.elements


def test_joint_create_t_butt(t_topo_beams):
    model = TimberModel()
    main_beam, cross_beam = t_topo_beams
    model.add_element(main_beam)
    model.add_element(cross_beam)
    joint = TButtJoint.create(model, main_beam, cross_beam)

    assert joint.main_beam is main_beam
    assert joint.cross_beam is cross_beam
    assert joint.elements


def test_joint_create_l_butt(l_topo_beams):
    model = TimberModel()
    beam_a, beam_b = l_topo_beams
    model.add_element(beam_a)
    model.add_element(beam_b)
    joint = LButtJoint.create(model, beam_a, beam_b)

    assert joint.main_beam is beam_a
    assert joint.cross_beam is beam_b
    assert joint.elements


def test_joint_create_x_lap(x_topo_beams):
    model = TimberModel()
    main_beam, cross_beam = x_topo_beams
    model.add_element(main_beam)
    model.add_element(cross_beam)
    joint = XLapJoint.create(model, main_beam, cross_beam)

    assert joint.beam_a is main_beam
    assert joint.beam_b is cross_beam
    assert joint.elements


def test_joint_create_t_lap(t_topo_beams):
    model = TimberModel()
    main_beam, cross_beam = t_topo_beams
    model.add_element(main_beam)
    model.add_element(cross_beam)
    joint = TLapJoint.create(model, main_beam, cross_beam)

    assert joint.beam_a is main_beam
    assert joint.beam_b is cross_beam
    assert joint.elements


def test_joint_create_l_lap(l_topo_beams):
    model = TimberModel()
    main_beam, cross_beam = l_topo_beams
    model.add_element(main_beam)
    model.add_element(cross_beam)
    joint = LLapJoint.create(model, main_beam, cross_beam)

    assert joint.beam_a is main_beam
    assert joint.beam_b is cross_beam
    assert joint.elements


def test_joint_create_i_lap(i_topo_beams):
    model = TimberModel()
    beam_a, beam_b = i_topo_beams
    model.add_element(beam_a)
    model.add_element(beam_b)
    joint = ILapJoint.create(model, beam_a, beam_b)

    assert joint.beam_a is beam_a
    assert joint.beam_b is beam_b
    assert joint.elements


def test_joint_create_kwargs_passthrough_lbutt():
    model = TimberModel()
    small = Beam.from_endpoints(Point(0, 0, 0), Point(0, 1, 0), 0.1, 0.1, z_vector=Vector(0, 0, 1))
    large = Beam.from_endpoints(Point(0, 0, 0), Point(1, 0, 0), 0.2, 0.2, z_vector=Vector(0, 0, 1))
    model.add_element(small)
    model.add_element(large)

    # main beam butts by default, first beam is by default main, they are swapped if necessary when small_beam_butts=True
    joint_a = LButtJoint.create(model, small, large, small_beam_butts=True)

    assert joint_a.main_beam is small
    assert joint_a.cross_beam is large

    model.remove_joint(joint_a)

    joint_b = LButtJoint.create(model, small, large, small_beam_butts=False)

    assert joint_b.main_beam is small
    assert joint_b.cross_beam is large

    model.remove_joint(joint_b)

    joint_c = LButtJoint.create(model, large, small, small_beam_butts=True)

    assert joint_c.main_beam is small
    assert joint_c.cross_beam is large

    model.remove_joint(joint_c)

    joint_d = LButtJoint.create(model, large, small, small_beam_butts=False)

    assert joint_d.main_beam is large
    assert joint_d.cross_beam is small


def test_joint_create_kwargs_passthrough_xhalflap():
    model = TimberModel()
    beam_a = Beam.from_endpoints(Point(0.5, 0, 0), Point(0.5, 1, 0), 0.2, 0.2, z_vector=Vector(0, 0, 1))
    beam_b = Beam.from_endpoints(Point(0, 0.5, 0), Point(1, 0.5, 0), 0.2, 0.2, z_vector=Vector(0, 0, 1))
    model.add_element(beam_a)
    model.add_element(beam_b)

    joint = XLapJoint.create(model, beam_a, beam_b, cut_plane_bias=0.4)

    assert joint.cut_plane_bias == 0.4


if not compas.IPY:

    def test_find_neighbors(example_model):
        expected_result = [
            set([0, 1]),
            set([0, 3]),
            set([1, 2]),
            set([1, 4]),
            set([1, 5]),
            set([2, 3]),
            set([2, 6]),
            set([3, 4]),
            set([3, 5]),
            set([5, 6]),
        ]
        result = find_neighboring_elements(list(example_model.beams))
        # beam objects => sets of keys for easy comparison
        key_sets = []
        for pair in result:
            a, b = pair
            key_sets.append({a.graphnode, b.graphnode})

        assert len(expected_result) == len(result)
        for pair in key_sets:
            assert pair in expected_result

    @pytest.mark.parametrize("along, across", [(Vector(1, 0, 0), Vector(0, 1, 0)), (Vector(0, 1, 0), Vector(1, 0, 0))])
    def test_find_neighbors_parallel_joists(along, across):
        # parallel joists overlap along their length, so the search has to sweep across them; one beam crosses them all
        joists = [Beam.from_endpoints(Point(0, 0, 0) + across * i, Point(0, 0, 0) + across * i + along * 4.0, 0.06, 0.2) for i in range(10)]
        cross = Beam.from_endpoints(Point(0, 0, 0) + along * 2.0, Point(0, 0, 0) + along * 2.0 + across * 9.0, 0.06, 0.2)

        result = find_neighboring_elements(joists + [cross], inflate_by=0.01)

        assert len(result) == len(joists)
        assert {frozenset(pair) for pair in result} == {frozenset((joist, cross)) for joist in joists}


def test_joint_location_explicitly_set():
    """Location returns the explicitly set value without computing from elements."""
    model = TimberModel()
    b1 = Beam.from_centerline(Line(Point(0, 0, 0), Point(1, 0, 0)), 0.1, 0.1)
    b2 = Beam.from_centerline(Line(Point(0.5, -0.5, 0), Point(0.5, 0.5, 0)), 0.1, 0.1)
    model.add_element(b1)
    model.add_element(b2)

    loc = Point(0.5, 0.0, 0.0)
    joint = LButtJoint.create(model, b1, b2, topology=JointTopology.TOPO_X, location=loc)

    assert TOL.is_allclose(joint.location, loc)


def test_joint_location_computed_from_intersecting_beams():
    """When centerlines intersect (distance ≈ 0), location is the intersection point."""
    model = TimberModel()
    b1 = Beam.from_centerline(Line(Point(0, 0, 0), Point(2, 0, 0)), 0.1, 0.1)
    b2 = Beam.from_centerline(Line(Point(1, -1, 0), Point(1, 1, 0)), 0.1, 0.1)
    model.add_element(b1)
    model.add_element(b2)

    joint = LButtJoint.create(model, b1, b2, topology=JointTopology.TOPO_X)
    assert TOL.is_allclose(joint.location, Point(1, 0, 0))


def test_joint_location_computed_from_skew_beams():
    """When centerlines don't intersect, location is the midpoint between closest points."""
    model = TimberModel()
    b1 = Beam.from_centerline(Line(Point(0, 0, 0), Point(2, 0, 0)), 0.1, 0.1)
    b2 = Beam.from_centerline(Line(Point(1, -1, 1), Point(1, 1, 1)), 0.1, 0.1)
    model.add_element(b1)
    model.add_element(b2)

    joint = LButtJoint.create(model, b1, b2, topology=JointTopology.TOPO_X)
    # closest points are (1,0,0) and (1,0,1), midpoint is (1,0,0.5)
    assert TOL.is_allclose(joint.location, Point(1, 0, 0.5))


def test_joint_location_raises_before_elements_available():
    """Accessing location before elements are restored (e.g. during deserialization) raises ValueError."""
    joint = LButtJoint.__from_data__(
        {
            "element_guids": ["00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"],
            "name": "LButtJoint",
        }
    )
    # elements are None at this point (not yet restored from model)
    with pytest.raises(ValueError, match="Location of the joint could not be determined"):
        _ = joint.location


def test_joint_location_setter_rejects_non_point():
    """Setting location to a non-Point value raises TypeError."""
    model = TimberModel()
    b1 = Beam.from_centerline(Line(Point(0, 0, 0), Point(1, 0, 0)), 0.1, 0.1)
    b2 = Beam.from_centerline(Line(Point(0.5, -0.5, 0), Point(0.5, 0.5, 0)), 0.1, 0.1)
    model.add_element(b1)
    model.add_element(b2)

    joint = LButtJoint.create(model, b1, b2, topology=JointTopology.TOPO_X)
    with pytest.raises(TypeError, match="Location must be a Point"):
        joint.location = [1, 2, 3]


def test_location_from_centerlines_intersecting():
    """Returns the intersection point when centerlines cross."""
    b1 = Beam.from_centerline(Line(Point(0, 0, 0), Point(2, 0, 0)), 0.1, 0.1)
    b2 = Beam.from_centerline(Line(Point(1, -1, 0), Point(1, 1, 0)), 0.1, 0.1)
    loc = location_from_centerlines([b1, b2])
    assert TOL.is_allclose(loc, Point(1, 0, 0))


def test_location_from_centerlines_skew():
    """Returns the midpoint between closest points when centerlines are skew."""
    b1 = Beam.from_centerline(Line(Point(0, 0, 0), Point(2, 0, 0)), 0.1, 0.1)
    b2 = Beam.from_centerline(Line(Point(1, -1, 2), Point(1, 1, 2)), 0.1, 0.1)
    loc = location_from_centerlines([b1, b2])
    assert TOL.is_allclose(loc, Point(1, 0, 1))


def test_location_from_centerlines_parallel():
    """Returns the midpoint between closest points for parallel non-touching beams."""
    b1 = Beam.from_centerline(Line(Point(0, 0, 0), Point(2, 0, 0)), 0.1, 0.1)
    b2 = Beam.from_centerline(Line(Point(0, 1, 0), Point(2, 1, 0)), 0.1, 0.1)
    loc = location_from_centerlines([b1, b2])
    # parallel beams 1 unit apart, closest-point midpoint has y=0.5
    assert TOL.is_close(loc.y, 0.5)


def test_location_from_centerlines_touching_at_endpoint():
    """Returns the shared endpoint when beams meet at a corner (L-topology)."""
    b1 = Beam.from_centerline(Line(Point(0, 0, 0), Point(1, 0, 0)), 0.1, 0.1)
    b2 = Beam.from_centerline(Line(Point(1, 0, 0), Point(1, 1, 0)), 0.1, 0.1)
    loc = location_from_centerlines([b1, b2])
    assert TOL.is_allclose(loc, Point(1, 0, 0))
