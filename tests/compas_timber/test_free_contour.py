import pytest
import math

from compas.geometry import Point
from compas.geometry import Polyline
from compas.tolerance import TOL
from compas_timber.fabrication import BTLxWriter

from compas_timber.elements import Plate
from compas_timber.fabrication import FreeContour
from compas_timber.fabrication import Contour
from compas_timber.fabrication import DualContour
from compas.data import json_loads
from compas.data import json_dumps


@pytest.fixture
def plate():
    pline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    return Plate.from_outline_thickness(pline, 10.0)


def test_plate_blank():
    pline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    plate = Plate.from_outline_thickness(pline, 10.0)

    assert len(plate.features) == 1
    assert isinstance(plate.features[0], FreeContour)
    # x-axis is the vector from `plate.outline[0]` to `plate.outline[1]`, which here is (0, 200, 0):
    # local x follows that direction (not necessarily world x), so xsize tracks the 200-long edge.
    assert TOL.is_zero(plate.blank.xsize - 200.0)
    assert TOL.is_zero(plate.blank.ysize - 100.0)
    assert TOL.is_zero(plate.blank.zsize - 10.0)


def test_plate_blank_reversed():
    pline = Polyline([Point(0, 0, 0), Point(100, 0, 0), Point(100, 200, 0), Point(0, 200, 0), Point(0, 0, 0)])
    plate = Plate.from_outline_thickness(pline, 10.0)

    assert len(plate.features) == 1
    assert isinstance(plate.features[0], FreeContour)
    # outline[0]->outline[1] is now (100, 0, 0), the 100-long edge, so xsize/ysize swap vs. test_plate_blank
    assert TOL.is_zero(plate.blank.xsize - 100.0)
    assert TOL.is_zero(plate.blank.ysize - 200.0)
    assert TOL.is_zero(plate.blank.zsize - 10.0)


def test_plate_blank_extension():
    pline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    plate = Plate.from_outline_thickness(pline, 10.0)
    plate.attributes["blank_extension"] = 5.0

    assert len(plate.features) == 1
    assert isinstance(plate.features[0], FreeContour)
    # x-axis is the vector from `plate.outline[0]` to `plate.outline[1]`, i.e. the 200-long edge
    assert TOL.is_zero(plate.blank.xsize - 210.0)
    assert TOL.is_zero(plate.blank.ysize - 110.0)
    assert TOL.is_zero(plate.blank.zsize - 10.0)


def test_plate_contour():
    pline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    thickness = 10.0
    plate = Plate.from_outline_thickness(pline, thickness)

    expected = {
        "header_attributes": {
            "Priority": "0",
            "ProcessID": "1",
            "ToolID": "0",
            "Name": "FreeContour",
            "ToolPosition": "right",
            "ReferencePlaneID": "1",
            "CounterSink": "no",
            "Process": "yes",
        },
        "contour_attributes": {"Inclination": "0", "DepthBounded": "no", "Depth": "10.0"},
        "contour_points": [
            {"StartPoint": {"Y": "105.000", "X": "5.000", "Z": "0.000"}},
            {"Line": {"EndPoint": {"Y": "105.000", "X": "205.000", "Z": "0.000"}}},
            {"Line": {"EndPoint": {"Y": "5.000", "X": "205.000", "Z": "0.000"}}},
            {"Line": {"EndPoint": {"Y": "5.000", "X": "5.000", "Z": "0.000"}}},
            {"Line": {"EndPoint": {"Y": "105.000", "X": "5.000", "Z": "0.000"}}},
        ],
    }

    assert plate.features[0].params.header_attributes == expected["header_attributes"]
    assert TOL.is_close(plate.features[0].params.as_dict()["Contour"].depth, thickness)


def test_plate_aperture_contour():
    plate_pline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    thickness = 10.0
    depth = 5.0
    plate = Plate.from_outline_thickness(plate_pline, thickness)
    aperture_pline = Polyline([Point(25, 50, 0), Point(25, 150, 0), Point(75, 150, 0), Point(75, 50, 0), Point(25, 50, 0)])
    contour = FreeContour.from_polyline_and_element(aperture_pline, plate, depth=depth, interior=True)
    plate.add_features(contour)

    assert len(plate.features) == 2
    assert plate.features[1] == contour
    assert contour.params.header_attributes["ToolPosition"] == "left"
    assert contour.params.header_attributes["CounterSink"] == "yes"
    assert contour.params.as_dict()["Contour"].depth == depth


def test_plate_aperture_contour_serialization():
    plate_pline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    thickness = 10.0
    depth = 5.0
    plate = Plate.from_outline_thickness(plate_pline, thickness)
    aperture_pline = Polyline([Point(25, 50, 0), Point(25, 150, 0), Point(75, 150, 0), Point(75, 50, 0), Point(25, 50, 0)])
    contour = FreeContour.from_polyline_and_element(aperture_pline, plate, depth=depth, interior=True)

    contour_copy = json_loads(json_dumps(contour))
    plate.add_features(contour_copy)

    assert len(plate.features) == 2
    assert plate.features[1] == contour_copy
    assert contour_copy.params.header_attributes["ToolPosition"] == "left"
    assert contour_copy.params.header_attributes["CounterSink"] == "yes"
    assert contour_copy.params.as_dict()["Contour"].depth == depth


def test_plate_aperture_BTLx():
    plate_pline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    thickness = 10.0
    depth = 5.0
    plate = Plate.from_outline_thickness(plate_pline, thickness)
    aperture_pline = Polyline([Point(25, 50, 0), Point(25, 150, 0), Point(75, 150, 0), Point(75, 50, 0), Point(25, 50, 0)])
    contour = FreeContour.from_polyline_and_element(aperture_pline, plate, depth=depth)

    contour_copy = json_loads(json_dumps(contour))
    plate.add_features(contour_copy)

    processing_element = BTLxWriter()._create_processing(contour)

    assert processing_element.tag == "FreeContour"
    assert processing_element.attrib == contour.params.header_attributes


def test_double_contour_plate():
    pline_a = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    pline_b = Polyline([Point(-10, -10, 10), Point(-10, 210, 10), Point(110, 210, 10), Point(110, -10, 10), Point(-10, -10, 10)])
    plate = Plate.from_outlines(pline_a, pline_b)

    assert len(plate.features) == 1
    assert isinstance(plate.features[0], FreeContour)
    # x-axis is the vector from `plate.outline[0]` to `plate.outline[1]`, i.e. the 200-long edge (extended to 220 by outline_b)
    assert TOL.is_zero(plate.blank.xsize - 220.0)
    assert TOL.is_zero(plate.blank.ysize - 120.0)
    assert TOL.is_zero(plate.blank.zsize - 10.0)


def test_contour_plate_blank():
    pline_a = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    pline_b = Polyline([Point(-10, -10, 10), Point(-10, 210, 10), Point(110, 210, 10), Point(110, -10, 10), Point(-10, -10, 10)])
    plate = Plate.from_outlines(pline_a, pline_b)

    assert len(plate.features) == 1
    assert isinstance(plate.features[0], FreeContour)
    # x-axis is the vector from `plate.outline[0]` to `plate.outline[1]`, i.e. the 200-long edge (extended to 220 by outline_b)
    assert TOL.is_zero(plate.blank.xsize - 220.0)
    assert TOL.is_zero(plate.blank.ysize - 120.0)
    assert TOL.is_zero(plate.blank.zsize - 10.0)


def test_contour_plate_simple_inclination():
    pline_a = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    pline_b = Polyline([Point(-10, -10, 10), Point(-10, 210, 10), Point(110, 210, 10), Point(110, -10, 10), Point(-10, -10, 10)])
    plate = Plate.from_outlines(pline_a, pline_b)

    assert len(plate.features) == 1
    assert isinstance(plate.features[0], FreeContour)
    # x-axis is the vector from `plate.outline[0]` to `plate.outline[1]`, i.e. the 200-long edge (extended to 220 by outline_b)
    assert TOL.is_zero(plate.blank.xsize - 220.0)
    assert TOL.is_zero(plate.blank.ysize - 120.0)
    assert TOL.is_zero(plate.blank.zsize - 10.0)
    assert TOL.is_close(plate.features[0].params.as_dict()["Contour"].inclination[0], -45.0)


def test_contour_plate_multiple_inclination():
    pline_a = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    pline_b = Polyline(
        [
            Point(-10, -10 * math.tan(math.pi / 6), 10),
            Point(-10, 210, 10),
            Point(110, 210, 10),
            Point(110, -10 * math.tan(math.pi / 6), 10),
            Point(-10, -10 * math.tan(math.pi / 6), 10),
        ]
    )
    plate = Plate.from_outlines(pline_a, pline_b)

    assert len(plate.features) == 1
    assert isinstance(plate.features[0], FreeContour)
    assert isinstance(plate.features[0].params.as_dict().get("Contour"), Contour)
    assert TOL.is_allclose(plate.features[0].params.as_dict()["Contour"].inclination, [-45.0, -45.0, -45.0, -30.0])


def test_dual_contour_plate():
    pline_a = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    pline_b = Polyline(
        [
            Point(10, 10 * math.tan(math.pi / 6), 10),
            Point(-10, 210, 10),
            Point(110, 210, 10),
            Point(110, -10 * math.tan(math.pi / 6), 10),
            Point(10, 10 * math.tan(math.pi / 6), 10),
        ]
    )
    plate = Plate.from_outlines(pline_a, pline_b)

    assert len(plate.features) == 1
    assert isinstance(plate.features[0], FreeContour)
    assert isinstance(plate.features[0].params.as_dict().get("DualContour"), DualContour)


def test_contour_scaled():
    polyline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])
    depth = 10.0
    contour = Contour(polyline=polyline, depth=depth)

    scaled_contour = contour.scaled(2.0)

    assert TOL.is_allclose(scaled_contour.polyline, contour.polyline.scaled(2.0))
    assert scaled_contour.depth == contour.depth * 2.0
    assert scaled_contour.inclination == contour.inclination
    assert scaled_contour.depth_bounded == contour.depth_bounded


def test_get_ref_face_index_finds_the_side_the_contour_lies_on(plate):
    polyline = Polyline([Point(20, 50, 0), Point(20, 150, 0), Point(80, 150, 0), Point(80, 50, 0), Point(20, 50, 0)])

    assert FreeContour.get_ref_face_index(polyline, plate) == 0


def test_get_ref_face_index_handles_near_collinear_points(plate):
    """A smooth closed contour runs straight through its own start point, so the first, second and
    second-to-last points are near collinear and the plane through them is unusable."""
    polyline = Polyline([Point(20, 50, 0), Point(40, 50, 0), Point(80, 50, 0), Point(80, 150, 0), Point(20, 150, 0), Point(10, 50, 0), Point(20, 50, 0)])

    assert FreeContour.get_ref_face_index(polyline, plate) == 0


def test_get_ref_face_index_rejects_a_contour_off_the_element(plate):
    polyline = Polyline([Point(20, 50, 5), Point(20, 150, 5), Point(80, 150, 5), Point(80, 50, 5), Point(20, 50, 5)])

    with pytest.raises(ValueError):
        FreeContour.get_ref_face_index(polyline, plate)


########################################################################
# Inclined walls
########################################################################


@pytest.mark.requires_occ
def test_contour_to_brep_inclines_the_walls_of_a_polygon():
    # a counterclockwise 100 x 80 rectangle, its walls leaning in by 20 degrees over a depth of 25: a frustum
    polyline = Polyline([Point(0, 0, 0), Point(100, 0, 0), Point(100, 80, 0), Point(0, 80, 0), Point(0, 0, 0)])
    inset = 25.0 * math.tan(math.radians(20.0))
    top, bottom = 100 * 80, (100 - 2 * inset) * (80 - 2 * inset)

    brep = Contour(polyline, depth=25.0, inclination=[20.0]).to_brep()

    assert brep.volume == pytest.approx(25.0 / 3 * (top + bottom + math.sqrt(top * bottom)), rel=1e-3)


@pytest.mark.requires_occ
@pytest.mark.parametrize("inclination, expected", [(-15.0, 93007.0), (15.0, 65452.0)])
def test_nurbs_contour_to_brep_inclines_the_walls_of_an_arc(inclination, expected):
    # a half disc of radius 50, 20 deep, whose walls lean out (-15) or in (15): before, the walls of the many short
    # segments a curve is tessellated into were moved along their nearly parallel neighbours and gave no solid
    from compas_brep.curves import NurbsCurve

    from compas.geometry import Line
    from compas_timber.fabrication import NurbsContour

    r = 50.0
    w = math.cos(math.pi / 4)
    arc = NurbsCurve.from_parameters([Point(r, 0, 0), Point(r, r, 0), Point(0, r, 0), Point(-r, r, 0), Point(-r, 0, 0)], [1.0, w, 1.0, w, 1.0], [0.0, 1.0, 2.0], [3, 2, 3], 2)
    contour = NurbsContour([arc, Line(Point(-r, 0, 0), Point(r, 0, 0))], depth=20.0, inclination=[inclination], tessellation_count=128)

    assert contour.to_brep().volume == pytest.approx(expected, rel=2e-3)


@pytest.mark.requires_occ
def test_contour_to_brep_lets_a_short_segment_vanish_where_the_walls_lean_in():
    # a 100 x 80 rectangle with a 1 mm chamfer at one corner: leaning in by 20 degrees over 25, the walls move by about
    # 9 mm, which the chamfer is too short for, so it shrinks to a point instead of turning over
    polyline = Polyline([Point(0, 0, 0), Point(100, 0, 0), Point(100, 79, 0), Point(99, 80, 0), Point(0, 80, 0), Point(0, 0, 0)])
    inset = 25.0 * math.tan(math.radians(20.0))
    top, bottom = 100 * 80, (100 - 2 * inset) * (80 - 2 * inset)

    brep = Contour(polyline, depth=25.0, inclination=[20.0]).to_brep()

    assert brep.volume == pytest.approx(25.0 / 3 * (top + bottom + math.sqrt(top * bottom)), rel=1e-3)


def test_dual_contour_scaled_scales_both_contours():
    principal = Polyline([Point(0, 0, 0), Point(0.1, 0, 0), Point(0.1, 0.05, 0), Point(0, 0, 0)])
    associated = Polyline([Point(0, 0, -0.02), Point(0.1, 0, -0.03), Point(0.1, 0.05, -0.03), Point(0, 0, -0.02)])
    contour = DualContour(principal, associated, depth_bounded=True)

    scaled = contour.scaled(1000.0)  # as the BTLx writer does for a model in metres

    assert scaled.principal_contour.points[1] == Point(100, 0, 0)
    assert scaled.associated_contour.points[1] == Point(100, 0, -30)
    assert scaled.depth_bounded is True
    assert contour.principal_contour.points[1] == Point(0.1, 0, 0)  # the original is left alone


def test_dual_contour_scale_scales_both_contours():
    contour = DualContour(Polyline([[1.0, 0.0, 0.0], [2.0, 0.0, 0.0]]), Polyline([[1.0, 0.0, 1.0], [2.0, 0.0, 1.0]]))

    scaled = contour.scaled(1000.0)

    assert scaled.principal_contour[1].x == 2000.0
    assert scaled.associated_contour[1].z == 1000.0
    assert contour.principal_contour[1].x == 2.0
