import math

import pytest
from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Line
from compas.geometry import Point
from compas.geometry import Transformation
from compas.tolerance import TOL
from compas_brep.surfaces import NurbsSurface

from compas_timber.btlx import BTLxReader
from compas_timber.elements import Beam
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import FreeSurface
from compas_timber.fabrication import nurbs_surface_from_btlx
from compas_timber.fabrication.free_surface import nurbs_surface_to_xml
from compas_timber.model import TimberModel

RADIUS = 50.0
START, LENGTH = 400.0, 100.0


def quarter_cylinder():
    """A patch on ref side 0 of a 100 x 100 beam: a quarter of a cylinder about the beam's width, from the ref side at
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
def surface():
    return quarter_cylinder()


def test_surface_must_be_a_nurbs_surface():
    with pytest.raises(ValueError):
        FreeSurface(Line(Point(0, 0, 0), Point(1, 0, 0)))


def test_from_surface_and_element_takes_the_surface_into_the_ref_side(beam, surface):
    ref_side = beam.ref_sides[2]
    model_surface = surface.transformed(Transformation.from_frame(ref_side))

    processing = FreeSurface.from_surface_and_element(model_surface, beam, 2, name="Face 2")

    assert processing.ref_side_index == 2
    assert processing.name == "Face 2"
    for row, expected_row in zip(processing.surface.points, surface.points):
        assert TOL.is_allclose(row, expected_row)


def test_surface_to_xml_numbers_the_control_points_along_u_first(surface):
    element = nurbs_surface_to_xml(surface)

    assert element.tag == "Surface"
    assert element.attrib == {"DegreeU": "2", "DegreeV": "1", "CountU": "3", "CountV": "2"}
    points = element.findall("ControlPoints/ControlPoint")
    assert len(points) == 6
    # all of U at the first V, then all of U at the second
    assert [float(point.get("Y")) for point in points] == [-10.0, -10.0, -10.0, 110.0, 110.0, 110.0]
    assert [float(point.get("X")) for point in points[:3]] == [START, START, START + RADIUS]
    assert float(points[1].get("W")) == pytest.approx(math.cos(math.pi / 4.0))
    # the reduced form of the knot vectors, without their first and last knot
    assert [float(knot) for knot in element.find("KnotsU").text.split()] == [0.0, 0.0, 1.0, 1.0]
    assert [float(knot) for knot in element.find("KnotsV").text.split()] == [0.0, 1.0]


def test_surface_from_btlx_restores_the_surface(surface):
    element = nurbs_surface_to_xml(surface)
    points = [Point(float(p.get("X")), float(p.get("Y")), float(p.get("Z"))) for p in element.findall("ControlPoints/ControlPoint")]
    weights = [float(p.get("W")) for p in element.findall("ControlPoints/ControlPoint")]
    knots_u = [float(knot) for knot in element.find("KnotsU").text.split()]
    knots_v = [float(knot) for knot in element.find("KnotsV").text.split()]

    restored = nurbs_surface_from_btlx(points, weights, 3, 2, knots_u, knots_v, 2, 1)

    assert (restored.degree_u, restored.degree_v) == (2, 1)
    for i in range(3):
        assert TOL.is_allclose(restored.points[i], surface.points[i])
        assert TOL.is_allclose(restored.weights[i], surface.weights[i])
    assert TOL.is_allclose(restored.knotvector_u, surface.knotvector_u)
    assert TOL.is_allclose(restored.knotvector_v, surface.knotvector_v)


def test_surface_from_btlx_checks_the_number_of_control_points(surface):
    with pytest.raises(ValueError):
        nurbs_surface_from_btlx([Point(0, 0, 0)] * 5, [1.0] * 5, 3, 2, [0.0, 0.0, 1.0, 1.0], [0.0, 1.0], 2, 1)


def test_processing_is_written_with_its_name_and_surface(beam, surface):
    processing = FreeSurface(surface, ref_side_index=0, name="Face 3")

    element = BTLxWriter()._create_processing(processing)

    assert element.tag == "FreeSurface"
    assert element.get("Name") == "Face 3"
    assert element.get("ReferencePlaneID") == "1"
    assert [child.tag for child in element] == ["Surface"]


def test_processing_without_a_name_is_named_after_its_type(surface):
    element = BTLxWriter()._create_processing(FreeSurface(surface, ref_side_index=0))

    assert element.get("Name") == "FreeSurface"


def test_btlx_roundtrip(beam, surface):
    model = TimberModel()
    model.add_element(beam)
    beam.add_features([FreeSurface(surface, ref_side_index=0, name="Face 3")])

    xml = BTLxWriter().model_to_xml(model)
    reader = BTLxReader()
    read = reader.xml_to_model(xml)

    assert not reader.errors
    features = list(read.beams)[0].features
    assert [(type(feature), feature.name, feature.ref_side_index) for feature in features] == [(FreeSurface, "Face 3", 0)]
    for row, expected_row in zip(features[0].surface.points, surface.points):
        assert TOL.is_allclose(row, expected_row, atol=1e-3)


def test_data_roundtrip(surface):
    processing = FreeSurface(surface, tool_id=3, ref_side_index=2, name="Face 2")

    copy = json_loads(json_dumps(processing))

    assert isinstance(copy, FreeSurface)
    assert (copy.tool_id, copy.ref_side_index, copy.name) == (3, 2, "Face 2")
    for row, expected_row in zip(copy.surface.points, surface.points):
        assert TOL.is_allclose(row, expected_row)


def test_scaled(surface):
    processing = FreeSurface(surface, ref_side_index=0)

    scaled = processing.scaled(2.0)

    assert TOL.is_allclose(scaled.surface.points[2][0], [2 * (START + RADIUS), -20.0, -2 * RADIUS])
    assert TOL.is_allclose(processing.surface.points[2][0], [START + RADIUS, -10.0, -RADIUS])


@pytest.mark.requires_occ
def test_apply_removes_what_lies_between_the_surface_and_the_ref_side(beam, surface):
    volume = beam.geometry.volume
    beam.add_features([FreeSurface(surface, ref_side_index=0)])

    removed = volume - beam.geometry.volume

    # a quarter of a disc, across the beam's width
    assert removed == pytest.approx(math.pi * RADIUS**2 / 4.0 * 100.0, rel=1e-6)


@pytest.mark.requires_occ
def test_a_backend_which_cannot_extrude_the_surface_removes_about_as_much(beam, surface, monkeypatch):
    def not_implemented(self, height):
        raise NotImplementedError

    monkeypatch.setattr(FreeSurface, "_extruded", not_implemented)
    volume = beam.geometry.volume
    beam.add_features([FreeSurface(surface, ref_side_index=0, tessellation_count=32)])

    removed = volume - beam.geometry.volume

    # the arc in 32 chords, which leave out a little of the quarter disc
    assert removed == pytest.approx(math.pi * RADIUS**2 / 4.0 * 100.0, rel=2e-3)
    assert removed < math.pi * RADIUS**2 / 4.0 * 100.0
