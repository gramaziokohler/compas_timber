"""What FreeSurface does beyond the tests of the BTLx 2.3 processings: a curved, rational patch, a name of its own, and
the geometry where a Brep backend cannot extrude the exact surface."""

import math

import pytest
from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Transformation
from compas.tolerance import TOL
from compas_brep import Brep
from compas_brep import NurbsSurface

from compas_timber.btlx import BTLxReader
from compas_timber.elements import Beam
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import FreeSurface
from compas_timber.fabrication import NurbsPatch
from compas_timber.model import TimberModel

RADIUS = 50.0
START = 400.0


def quarter_cylinder():
    """A surface on ref side 0 of a 100 x 100 beam: a quarter of a cylinder about the beam's width, from the ref side at
    x = START down to RADIUS below it at x = START + RADIUS, reaching 10 past the beam's sides. Exact: a rational
    quadratic along U, a line along V."""
    weight = math.cos(math.pi / 4.0)
    arc = [(Point(START, 0, 0), 1.0), (Point(START, 0, -RADIUS), weight), (Point(START + RADIUS, 0, -RADIUS), 1.0)]
    points = [[Point(point.x, y, point.z) for y in (-10.0, 110.0)] for point, _ in arc]
    weights = [[w, w] for _, w in arc]
    return NurbsSurface.from_parameters(points, weights, [0.0, 1.0], [0.0, 1.0], [3, 3], [2, 2], 2, 1)


@pytest.fixture
def beam():
    return Beam.from_centerline(Line(Point(0, 0, 0), Point(1000, 0, 0)), width=100, height=100)


@pytest.fixture
def patch():
    return NurbsPatch.from_surface(quarter_cylinder())


def test_from_surface_and_element_keeps_the_name(beam):
    model_surface = quarter_cylinder().transformed(Transformation.from_frame(beam.ref_sides[2]))

    processing = FreeSurface.from_surface_and_element(model_surface, beam, 2, name="Face 2")

    assert (processing.ref_side_index, processing.name) == (2, "Face 2")
    surface = processing.surface.to_surface()
    for row, expected_row in zip(surface.points, quarter_cylinder().points):
        assert TOL.is_allclose(row, expected_row)


def test_rational_patch_is_written_with_its_name_and_weights(patch):
    element = BTLxWriter()._create_processing(FreeSurface(surface=patch, ref_side_index=0, name="Face 3"))

    assert (element.tag, element.get("Name"), element.get("ReferencePlaneID")) == ("FreeSurface", "Face 3", "1")
    surface = element.find("Surface")
    assert surface.attrib == {"DegreeU": "2", "DegreeV": "1", "CountU": "3", "CountV": "2"}
    points = surface.findall("ControlPoints/ControlPoint")
    # all of U at the first V, then all of U at the second
    assert [float(point.get("Y")) for point in points] == [-10.0, -10.0, -10.0, 110.0, 110.0, 110.0]
    assert float(points[1].get("W")) == pytest.approx(math.cos(math.pi / 4.0))
    assert [float(knot) for knot in surface.find("KnotsU").text.split()] == [0.0, 0.0, 1.0, 1.0]


def test_btlx_roundtrip_keeps_the_name_and_the_surface(beam, patch):
    model = TimberModel()
    model.add_element(beam)
    beam.add_features([FreeSurface(surface=patch, ref_side_index=0, name="Face 3")])

    reader = BTLxReader()
    read = reader.xml_to_model(BTLxWriter().model_to_xml(model))

    assert not reader.errors
    features = list(read.beams)[0].features
    assert [(type(feature), feature.name, feature.ref_side_index) for feature in features] == [(FreeSurface, "Face 3", 0)]
    surface = features[0].surface.to_surface()
    for row, expected_row in zip(surface.points, quarter_cylinder().points):
        assert TOL.is_allclose(row, expected_row, atol=1e-3)


def test_data_roundtrip_keeps_the_name(patch):
    processing = FreeSurface(surface=patch, tool_id=3, ref_side_index=2, name="Face 2")

    copy = json_loads(json_dumps(processing))

    assert isinstance(copy, FreeSurface)
    assert (copy.tool_id, copy.ref_side_index, copy.name) == (3, 2, "Face 2")
    assert TOL.is_allclose(copy.surface.points, patch.points)


@pytest.mark.requires_occ
def test_curved_surface_removes_what_lies_between_it_and_the_ref_side(beam, patch):
    volume = beam.geometry.volume
    beam.add_features([FreeSurface(surface=patch, ref_side_index=0)])

    removed = volume - beam.geometry.volume

    assert not beam.debug_info
    # a quarter of a disc, across the beam's width
    assert removed == pytest.approx(math.pi * RADIUS**2 / 4.0 * 100.0, rel=1e-6)


@pytest.mark.requires_occ
def test_a_backend_which_cannot_extrude_the_surface_removes_about_as_much(beam, patch, monkeypatch):
    def not_implemented(*args, **kwargs):
        raise NotImplementedError

    monkeypatch.setattr(Brep, "from_extrusion", not_implemented)
    monkeypatch.setattr(FreeSurface, "TESSELLATION_COUNT", 32)
    volume = beam.geometry.volume
    beam.add_features([FreeSurface(surface=patch, ref_side_index=0)])

    removed = volume - beam.geometry.volume

    assert not beam.debug_info
    # the arc in 32 chords, which leave out a little of the quarter disc
    assert removed == pytest.approx(math.pi * RADIUS**2 / 4.0 * 100.0, rel=2e-3)
    assert removed < math.pi * RADIUS**2 / 4.0 * 100.0


@pytest.mark.requires_occ
def test_the_volume_is_as_high_however_long_the_element(beam, patch):
    # a volume as high as the beam is long, over a cut 50 deep, makes booleans fail
    long_beam = Beam.from_centerline(Line(Point(0, 0, 0), Point(6000, 0, 0)), width=100, height=100)
    processing = FreeSurface(surface=patch, ref_side_index=0)

    (volume,), (long_volume,) = processing.volumes_from_params_and_element(beam), processing.volumes_from_params_and_element(long_beam)

    assert long_volume.volume == pytest.approx(volume.volume, rel=1e-9)


@pytest.mark.requires_occ
def test_the_volume_of_what_is_left_is_only_asked_for_where_there_are_several_pieces(beam, patch, monkeypatch):
    # in Rhino it takes longer than the cut itself
    from compas_timber.fabrication import btlx

    class Piece(object):
        asked = 0

        def __init__(self, volume):
            self._volume = volume

        @property
        def volume(self):
            Piece.asked += 1
            return self._volume

    processing = FreeSurface(surface=patch, ref_side_index=0)
    only, small, large = Piece(1.0), Piece(2.0), Piece(3.0)

    monkeypatch.setattr(btlx, "brep_difference", lambda geometry, volume: [only])
    assert processing.apply(None, beam) is only
    assert Piece.asked == 0

    monkeypatch.setattr(btlx, "brep_difference", lambda geometry, volume: [small, large])
    assert processing.apply(None, beam) is large
