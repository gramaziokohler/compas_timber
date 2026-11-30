import pytest

from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Frame
from compas.tolerance import TOL

from compas_timber.btlx import BTLxReader
from compas_timber.elements import Beam
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import Chamfer
from compas_timber.fabrication import ChamferExitType
from compas_timber.model import TimberModel


@pytest.fixture
def beam():
    return Beam(Frame.worldXY(), length=1000.0, width=100.0, height=100.0)


def removed_volume(chamfer, beam):
    geometry = beam.compute_elementgeometry(include_features=False)
    return geometry.volume - chamfer.apply(geometry, beam).volume


# =============================================================================
# Parameters
# =============================================================================


def test_chamfer_default_params_match_spec():
    params = Chamfer().params
    assert dict(params.as_dict()) == {
        "StartX": "0.000",
        "StartLimited": "no",
        "EndLimited": "no",
        "Length": "0.000",
        "Depth": "1.000",
        "ChamferEdge12": "yes",
        "ChamferEdge23": "yes",
        "ChamferEdge34": "yes",
        "ChamferEdge41": "yes",
        "ChamferExit": "orthogonal",
    }


def test_chamfer_header_has_no_reference_plane():
    header = Chamfer().params.header_attributes
    assert header["Name"] == "Chamfer"
    assert "ReferencePlaneID" not in header


def test_chamfer_has_no_ref_side_index():
    assert Chamfer.HAS_REFERENCE_PLANE is False
    assert Chamfer().ref_side_index is None
    with pytest.raises(ValueError):
        Chamfer(ref_side_index=0)
    with pytest.raises(ValueError):
        Chamfer().ref_side_index = 1


def test_chamfer_params():
    chamfer = Chamfer(
        start_x=100.0,
        start_limited=True,
        end_limited=True,
        length=500.0,
        depth=20.0,
        chamfer_edge_23=False,
        chamfer_edge_41=False,
        chamfer_exit=ChamferExitType.ROUND,
    )
    params = chamfer.params.as_dict()
    assert params["StartX"] == "100.000"
    assert params["StartLimited"] == "yes"
    assert params["Length"] == "500.000"
    assert params["Depth"] == "20.000"
    assert params["ChamferEdge12"] == "yes"
    assert params["ChamferEdge23"] == "no"
    assert params["ChamferEdge34"] == "yes"
    assert params["ChamferEdge41"] == "no"
    assert params["ChamferExit"] == "round"


def test_chamfered_ref_edge_indices():
    # one-based BTLx edge names map onto zero-based beam.ref_edges indices
    assert Chamfer().chamfered_ref_edge_indices == [0, 1, 2, 3]
    assert Chamfer(chamfer_edge_12=False, chamfer_edge_34=False).chamfered_ref_edge_indices == [1, 3]
    assert Chamfer(chamfer_edge_23=False, chamfer_edge_34=False, chamfer_edge_41=False).chamfered_ref_edge_indices == [0]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"start_x": 100001.0},
        {"length": -1.0},
        {"depth": 100.1},
        {"depth": -0.1},
        {"start_limited": "yes"},
        {"chamfer_exit": "square"},
        {"chamfer_edge_12": "no"},
        {"chamfer_edge_41": 1},
    ],
)
def test_chamfer_validation(kwargs):
    with pytest.raises(ValueError):
        Chamfer(**kwargs)


def test_chamfer_scale():
    chamfer = Chamfer(start_x=0.1, length=0.5, depth=0.02).scaled(1000.0)
    assert TOL.is_close(chamfer.start_x, 100.0)
    assert TOL.is_close(chamfer.length, 500.0)
    assert TOL.is_close(chamfer.depth, 20.0)


# =============================================================================
# Serialization
# =============================================================================


def test_chamfer_data_roundtrip():
    chamfer = Chamfer(
        start_x=100.0,
        start_limited=True,
        length=500.0,
        depth=20.0,
        chamfer_edge_34=False,
        chamfer_exit=ChamferExitType.ANGULAR,
    )
    copied = json_loads(json_dumps(chamfer))
    assert copied.params.as_dict() == chamfer.params.as_dict()
    assert copied.chamfer_edge_34 is False
    assert copied.ref_side_index is None


def test_chamfer_btlx_roundtrip():
    beam = Beam(Frame.worldXY(), length=1000.0, width=100.0, height=100.0)
    chamfer = Chamfer(start_x=100.0, start_limited=True, end_limited=True, length=500.0, depth=20.0, chamfer_edge_23=False, chamfer_exit=ChamferExitType.ROUND)
    beam.add_feature(chamfer)
    model = TimberModel()
    model.add_element(beam)

    xml_string = BTLxWriter().model_to_xml(model)
    assert "ReferencePlaneID" not in xml_string.split("<Chamfer")[1].split(">")[0]

    reader = BTLxReader()
    read = reader.xml_to_model(xml_string).beams[0].features[0]
    assert not reader.errors
    assert isinstance(read, Chamfer)
    assert read.ref_side_index is None
    assert read.params.as_dict() == chamfer.params.as_dict()


# =============================================================================
# Geometry
# =============================================================================


@pytest.mark.requires_occ
@pytest.mark.parametrize(
    "flag, ref_edge_index",
    [("chamfer_edge_12", 0), ("chamfer_edge_23", 1), ("chamfer_edge_34", 2), ("chamfer_edge_41", 3)],
)
def test_chamfer_volume_on_ref_edge(beam, flag, ref_edge_index):
    # chamfer_edge_ij (one-based, RSi/RSj) cuts beam.ref_edges[i - 1] (zero-based, named "RE_i") and no other edge
    flags = {name: name == flag for name in Chamfer.REF_EDGE_INDEX}
    volumes = Chamfer(depth=20.0, **flags).volumes_from_params_and_beam(beam)
    assert len(volumes) == 1

    for index, ref_edge in enumerate(beam.ref_edges):
        assert ref_edge.name == "RE_{}".format(index + 1)
        assert volumes[0].contains(ref_edge.midpoint) == (index == ref_edge_index)


@pytest.mark.requires_occ
def test_chamfer_unlimited_all_edges(beam):
    chamfer = Chamfer(depth=20.0)
    assert TOL.is_close(removed_volume(chamfer, beam), 4 * 0.5 * 20.0**2 * 1000.0)


@pytest.mark.requires_occ
def test_chamfer_orthogonal_exit(beam):
    chamfer = Chamfer(start_x=100.0, start_limited=True, end_limited=True, length=500.0, depth=20.0)
    assert TOL.is_close(removed_volume(chamfer, beam), 4 * 0.5 * 20.0**2 * 500.0)


@pytest.mark.requires_occ
def test_chamfer_angular_exit(beam):
    # a linear run-out over `depth` at each end: d^3 / 6 each, full section in between
    depth, length = 20.0, 500.0
    chamfer = Chamfer(start_x=100.0, start_limited=True, end_limited=True, length=length, depth=depth, chamfer_exit=ChamferExitType.ANGULAR)
    expected = 4 * (2 * depth**3 / 6 + 0.5 * depth**2 * (length - 2 * depth))
    assert TOL.is_close(removed_volume(chamfer, beam), expected)


@pytest.mark.requires_occ
def test_chamfer_round_exit(beam):
    # a quarter-circle run-out of radius `depth` at each end: d^3 / 3 each, full section in between
    depth, length = 20.0, 500.0
    chamfer = Chamfer(start_x=100.0, start_limited=True, end_limited=True, length=length, depth=depth, chamfer_exit=ChamferExitType.ROUND)
    expected = 4 * (2 * depth**3 / 3 + 0.5 * depth**2 * (length - 2 * depth))
    # the arc is approximated by straight segments
    assert abs(removed_volume(chamfer, beam) - expected) / expected < 1e-3


@pytest.mark.requires_occ
def test_chamfer_short_angular_exit_meets_in_the_middle(beam):
    # shorter than two run-outs: the run-outs meet at half the length, at a depth of length / 2
    chamfer = Chamfer(start_x=100.0, start_limited=True, end_limited=True, length=20.0, depth=20.0, chamfer_exit=ChamferExitType.ANGULAR)
    expected = 4 * 2 * 10.0**3 / 6
    assert TOL.is_close(removed_volume(chamfer, beam), expected)
