import math

import pytest
from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Frame
from compas.geometry import Point
from compas.geometry import Polyline
from compas.tolerance import Tolerance

from compas_timber.btlx import BTLxReader
from compas_timber.elements import Beam
from compas_timber.elements import Plate
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import JackRafterCut
from compas_timber.fabrication import OrientationType
from compas_timber.fabrication import ProcessingGroup
from compas_timber.fabrication import Taper
from compas_timber.fabrication import TaperPositionType
from compas_timber.model import TimberModel


@pytest.fixture
def beam():
    return Beam(Frame.worldXY(), length=6000.0, width=400.0, height=400.0)


def test_taper_is_a_named_non_joinery_group(beam):
    taper = Taper.from_beam(beam, length=2000.0, depth=60.0)

    assert isinstance(taper, ProcessingGroup)
    assert taper.name == "Taper"
    assert taper.is_joinery is False
    assert len(taper.subprocessings) == 8


def test_taper_cuts_at_both_ends(beam):
    cuts = Taper.from_beam(beam, length=2000.0, depth=60.0).subprocessings

    assert all(type(c) is JackRafterCut for c in cuts)
    assert [c.orientation for c in cuts] == [OrientationType.START] * 4 + [OrientationType.END] * 4
    assert [c.ref_side_index for c in cuts] == [0, 1, 2, 3] * 2
    assert [c.start_x for c in cuts] == [2000.0] * 4 + [4000.0] * 4
    assert all(c.angle == 90.0 for c in cuts)
    assert [c.inclination for c in cuts] == pytest.approx([180.0 - math.degrees(math.atan(0.03))] * 8)


@pytest.mark.parametrize("position, orientation, start_x", [(TaperPositionType.START, OrientationType.START, 2000.0), (TaperPositionType.END, OrientationType.END, 4000.0)])
def test_taper_cuts_at_one_end(beam, position, orientation, start_x):
    cuts = Taper.from_beam(beam, length=2000.0, depth=60.0, position=position).subprocessings

    assert [c.orientation for c in cuts] == [orientation] * 4
    assert [c.start_x for c in cuts] == [start_x] * 4


def test_taper_cut_planes_reach_the_depth_at_the_end_of_the_blank(beam):
    for cut in Taper.from_beam(beam, length=2000.0, depth=60.0).subprocessings:
        plane = cut.plane_from_params_and_beam(beam)
        side = beam.ref_sides[cut.ref_side_index]
        end_x = 0.0 if cut.orientation == OrientationType.START else 6000.0
        centre = Point(end_x, 0.0, 0.0)

        assert plane.normal.dot(centre + side.normal.scaled(140.0) - plane.point) == pytest.approx(0.0, abs=1e-6)  # on the plane
        assert plane.normal.dot(centre + side.normal.scaled(200.0) - plane.point) > 0  # the corner goes
        assert plane.normal.dot(centre - plane.point) < 0  # the core stays


def test_taper_is_made_from_the_blank(beam):
    beam.add_blank_extension(100.0, 200.0)

    cuts = Taper.from_beam(beam, length=2000.0, depth=60.0).subprocessings

    assert [c.start_x for c in cuts] == [2000.0] * 4 + [beam.blank_length - 2000.0] * 4


def test_taper_adds_its_arguments_as_user_attributes(beam):
    taper = Taper.from_beam(beam, length=2000, depth=60, position="end")

    assert taper.user_attributes == [("Length", 2000.0), ("Depth", 60.0), ("Position", "end")]


def test_taper_survives_serialization(beam):
    taper = Taper.from_beam(beam, length=2000.0, depth=60.0, position=TaperPositionType.END)

    restored = json_loads(json_dumps(taper))

    assert type(restored) is Taper
    assert restored.name == "Taper"
    assert restored.is_joinery is False
    assert [c.start_x for c in restored.subprocessings] == [4000.0] * 4
    assert restored.user_attributes == taper.user_attributes


def test_taper_scale_scales_its_cuts():
    beam = Beam(Frame.worldXY(), length=6.0, width=0.4, height=0.4)

    taper = Taper.from_beam(beam, length=2.0, depth=0.06).scaled(1000.0)

    assert [c.start_x for c in taper.subprocessings] == pytest.approx([2000.0] * 4 + [4000.0] * 4)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"length": 0.0, "depth": 60.0},
        {"length": 2000.0, "depth": -1.0},
        {"length": 2000.0, "depth": 60.0, "position": "middle"},
        {"length": 3500.0, "depth": 60.0},  # does not fit twice on the blank
        {"length": 2000.0, "depth": 200.0},  # leaves nothing of the section
    ],
)
def test_taper_rejects_invalid_arguments(beam, kwargs):
    with pytest.raises(ValueError):
        Taper.from_beam(beam, **kwargs)


def test_taper_is_a_beam_only_feature():
    outline = Polyline([Point(0, 0, 0), Point(1000, 0, 0), Point(1000, 500, 0), Point(0, 500, 0), Point(0, 0, 0)])
    plate = Plate.from_outline_thickness(outline, 100.0)

    with pytest.raises(ValueError, match="beam only feature. Got: Plate"):
        Taper.from_beam(plate, length=100.0, depth=10.0)


def test_taper_on_a_beam_survives_serialization(beam):
    beam.add_feature(Taper.from_beam(beam, length=2000.0, depth=60.0))

    restored = json_loads(json_dumps(beam))

    (taper,) = restored.features
    assert type(taper) is Taper and len(taper.subprocessings) == 8


def test_taper_is_kept_by_process_joinery(beam):
    from compas_timber.model import TimberModel

    model = TimberModel()
    model.add_element(beam)
    taper = Taper.from_beam(beam, length=2000.0, depth=60.0)
    beam.add_feature(taper)

    model.process_joinery()

    assert taper in beam.features


def test_reader_reads_a_taper_as_a_group_of_its_cuts(beam):
    model = TimberModel(tolerance=Tolerance(unit="MM"))
    beam.add_feature(Taper.from_beam(beam, length=2000.0, depth=60.0))
    model.add_element(beam)

    read_model = BTLxReader().xml_to_model(BTLxWriter().model_to_xml(model))

    (read,) = read_model.beams[0].features
    assert type(read) is ProcessingGroup
    assert read.name == "Taper"
    assert len(read.subprocessings) == 8
    assert read.user_attributes == [("Length", 2000.0), ("Depth", 60.0), ("Position", "both")]
    assert Taper not in BTLxReader()._processing_types.values()
