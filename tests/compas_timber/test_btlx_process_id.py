import xml.etree.ElementTree as ET

import pytest
from compas.geometry import Frame
from compas.geometry import Point
from compas.geometry import Polyline
from compas.tolerance import Tolerance

from compas_timber.btlx import BTLxReader
from compas_timber.elements import Beam
from compas_timber.elements import Plate
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import Drilling
from compas_timber.fabrication import JackRafterCut
from compas_timber.fabrication import OrientationType
from compas_timber.fabrication import ProcessingGroup
from compas_timber.model import TimberModel

NS = "{https://www.design2machine.com}"


def _cut(start_x=0.0, **kwargs):
    return JackRafterCut(OrientationType.START, start_x=start_x, ref_side_index=0, **kwargs)


def _beam(*features):
    beam = Beam(Frame.worldXY(), length=1000.0, width=100.0, height=100.0)
    beam.add_features(list(features))
    return beam


def _write(*elements):
    model = TimberModel(tolerance=Tolerance(unit="MM"))
    for element in elements:
        model.add_element(element)
    writer = BTLxWriter()
    root = ET.fromstring(writer.model_to_xml(model))
    return writer, root


def _ids(root):
    """The ProcessIDs per part, in document order, the subprocessings of a group following the group."""
    return [[e.get("ProcessID") for e in part.iter() if "ProcessID" in e.attrib] for part in root.iter(NS + "Part")]


def test_process_id_defaults_to_none():
    assert _cut().process_id is None


@pytest.mark.parametrize("process_id", [-1, 1.0, "1"])
def test_invalid_process_id_raises(process_id):
    with pytest.raises(ValueError):
        _cut(process_id=process_id)


def test_unset_process_ids_are_numbered_from_1_per_part():
    group = ProcessingGroup("Cuts", [_cut(100.0), _cut(900.0)])

    _, root = _write(_beam(_cut(), group, Drilling(start_x=500.0)), _beam(_cut()))

    assert _ids(root) == [["1", "2", "3", "4", "5"], ["1"]]


def test_given_process_ids_are_kept_and_skipped():
    _, root = _write(_beam(_cut(), _cut(process_id=1), _cut(), _cut(process_id=7)))

    assert _ids(root) == [["2", "1", "3", "7"]]


def test_duplicate_process_id_is_reported_and_reassigned():
    writer, root = _write(_beam(_cut(process_id=1), _cut(process_id=1)))

    assert _ids(root) == [["1", "2"]]
    assert len(writer.errors) == 1
    assert "ProcessID 1 is not unique in the part, reassigned to 2." in str(writer.errors[0])


def test_writer_assigns_the_process_id_to_the_processing():
    cut, other = _cut(), _cut(process_id=4)

    _write(_beam(cut, other))

    assert (cut.process_id, other.process_id) == (1, 4)


def test_proxy_gets_a_process_id():
    from compas.geometry import Plane
    from compas_timber.fabrication import JackRafterCutProxy

    beam = _beam(_cut())
    beam.add_feature(JackRafterCutProxy.from_plane_and_beam(Plane([100.0, 0.0, 0.0], [-1.0, 0.0, 0.0]), beam))

    _, root = _write(beam)

    assert _ids(root) == [["1", "2"]]


def test_read_process_ids_are_kept_on_write():
    _, root = _write(_beam(_cut(process_id=5), _cut()))
    model = BTLxReader().xml_to_model(ET.tostring(root, encoding="unicode"))

    assert [f.process_id for f in model.beams[0].features] == [5, 1]
    _, root = _write(model.beams[0])
    assert _ids(root) == [["5", "1"]]


def test_plate_outline_is_never_0():
    outline = Polyline([Point(0, 0, 0), Point(0, 200, 0), Point(100, 200, 0), Point(100, 0, 0), Point(0, 0, 0)])

    _, root = _write(Plate.from_outline_thickness(outline, 10.0))

    assert _ids(root) == [["1"]]
