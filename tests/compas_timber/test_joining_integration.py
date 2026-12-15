"""compas_timber on top of compas_joining: element kinds, pairwise/cluster joints, errors, structural storage."""

import pytest
from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Polyline

from compas_joining.connections import ClusterJoint as JoiningClusterJoint
from compas_joining.connections import Joint as JoiningJoint
from compas_joining.elements import BeamLike
from compas_joining.elements import PlateLike
from compas_joining.errors import JoiningError
from compas_joining.model import JointModel

from compas_timber.connections import BallNodeJoint
from compas_timber.connections import ClusterJoint
from compas_timber.connections import CompositeJoint
from compas_timber.connections import Joint
from compas_timber.connections import JointTopology
from compas_timber.connections import LButtJoint
from compas_timber.connections import TButtJoint
from compas_timber.connections import YButtJoint
from compas_timber.elements import Beam
from compas_timber.elements import Plate
from compas_timber.errors import BeamJoiningError
from compas_timber.model import TimberModel


def _beam(start, end):
    return Beam.from_centerline(Line(Point(*start), Point(*end)), 10, 20)


def test_elements_are_kinds():
    assert isinstance(_beam((0, 0, 0), (100, 0, 0)), BeamLike)
    outline = Polyline([Point(0, 0, 0), Point(100, 0, 0), Point(100, 50, 0), Point(0, 50, 0), Point(0, 0, 0)])
    assert isinstance(Plate.from_outline_thickness(outline, 10), PlateLike)


def test_timber_model_is_joint_model():
    assert isinstance(TimberModel(), JointModel)


def test_joint_classes():
    assert issubclass(TButtJoint, JoiningJoint)
    for cls in (YButtJoint, BallNodeJoint, CompositeJoint):
        assert issubclass(cls, ClusterJoint)
        assert issubclass(cls, JoiningClusterJoint)
        assert not issubclass(cls, JoiningJoint)


def test_pairwise_joint_rejects_three_elements():
    beams = [_beam((0, 0, 0), (100, 0, 0)), _beam((0, 0, 0), (0, 100, 0)), _beam((0, 0, 0), (0, 0, 100))]
    with pytest.raises(ValueError):
        Joint(elements=beams)


def test_beam_joining_error_is_joining_error():
    beams = [_beam((0, 0, 0), (100, 0, 0)), _beam((0, 0, 0), (0, 100, 0))]
    error = BeamJoiningError(beams, None, debug_info="info")
    assert isinstance(error, JoiningError)
    assert error.beams == error.elements == beams


def test_process_joinery_wraps_value_error_in_beam_joining_error(mocker):
    model = TimberModel()
    beam_a, beam_b = _beam((0, 0, 0), (100, 0, 0)), _beam((0, -50, 0), (0, 50, 0))
    model.add_elements([beam_a, beam_b])
    joint = TButtJoint.create(model, beam_a, beam_b)
    mocker.patch.object(joint, "add_features", side_effect=ValueError("boom"))

    errors = model.process_joinery()

    assert len(errors) == 1
    assert isinstance(errors[0], BeamJoiningError)


def test_candidate_records_beam_roles():
    model = TimberModel()
    main, cross = _beam((0, 0, 0), (100, 0, 0)), _beam((0, -50, 0), (0, 50, 0))
    model.add_elements([main, cross])
    model.connect_adjacent_beams()

    (candidate,) = model.joint_candidates
    assert candidate.topology == JointTopology.TOPO_T
    assert candidate.element_a is main
    assert candidate.info_for(main).role == "main"
    assert candidate.info_for(cross).role == "cross"


def test_structural_segments_live_in_structural_model_and_survive_serialization():
    model = TimberModel()
    beam_a, beam_b = _beam((0, 0, 0), (100, 0, 0)), _beam((100, 0, 0), (100, 100, 0))
    model.add_elements([beam_a, beam_b])
    LButtJoint.create(model, beam_a, beam_b)
    model.structural.create_beam_structural_segments()

    assert model.structural.get_beam_structural_segments(beam_a)
    restored = json_loads(json_dumps(model))
    restored_beam = restored[str(beam_a.guid)]
    assert len(restored.structural.get_beam_structural_segments(restored_beam)) == len(model.structural.get_beam_structural_segments(beam_a))


def test_removing_an_element_removes_its_structural_data():
    model = TimberModel()
    beam_a, beam_b = _beam((0, 0, 0), (100, 0, 0)), _beam((100, 0, 0), (100, 100, 0))
    model.add_elements([beam_a, beam_b])
    LButtJoint.create(model, beam_a, beam_b)
    model.structural.create_beam_structural_segments()

    model.remove_element(beam_a)

    assert model.structural.get_beam_structural_segments(beam_a) == []
    assert all(beam_a not in (a, b) for a, b, _ in model.structural.connector_segment_items())
