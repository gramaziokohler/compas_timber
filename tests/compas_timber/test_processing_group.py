import xml.etree.ElementTree as ET

import pytest
from compas.geometry import Frame
from compas.tolerance import Tolerance

from compas_timber.btlx import BTLxReader
from compas_timber.elements import Beam
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import Drilling
from compas_timber.fabrication import JackRafterCut
from compas_timber.fabrication import OrientationType
from compas_timber.fabrication import ProcessingGroup
from compas_timber.model import TimberModel

NS = "{https://www.design2machine.com}"


@pytest.fixture
def beam():
    return Beam(Frame.worldXY(), length=1000.0, width=100.0, height=100.0)


@pytest.fixture
def group():
    cut_a = JackRafterCut(OrientationType.START, start_x=100.0, ref_side_index=0)
    cut_b = JackRafterCut(OrientationType.END, start_x=900.0, ref_side_index=1)
    return ProcessingGroup("Cuts", [cut_a, cut_b])


class _Geometry(object):
    """A stand-in for a Brep: it records the cuts made on it, in place, as a DoubleCut trims a Brep."""

    def __init__(self, cuts=()):
        self.cuts = list(cuts)

    def copy(self):
        return _Geometry(self.cuts)


def _cutting(name):
    def apply(geometry, element):
        geometry.cuts.append(name)
        return geometry

    return apply


def _writer(unit="MM"):
    writer = BTLxWriter()
    writer._tolerance = Tolerance(unit=unit)
    return writer


def test_group_holds_its_subprocessings(group):
    assert group.PROCESSING_NAME == "ProcessingGroup"
    assert [type(p) for p in group.subprocessings] == [JackRafterCut, JackRafterCut]
    assert group.params.header_attributes["Name"] == "Cuts"


def test_group_copy_keeps_its_name_and_subprocessings(group):
    copied = group.copy()

    assert copied.name == "Cuts"
    assert [p.start_x for p in copied.subprocessings] == [100.0, 900.0]


def test_group_scale_scales_its_subprocessings(group):
    scaled = group.scaled(0.001)

    assert [p.start_x for p in scaled.subprocessings] == pytest.approx([0.1, 0.9])
    assert [p.start_x for p in group.subprocessings] == [100.0, 900.0]


def test_group_applies_its_subprocessings_in_order(group, beam, mocker):
    first, second = group.subprocessings
    mocker.patch.object(first, "apply", side_effect=_cutting("first"))
    mocker.patch.object(second, "apply", side_effect=_cutting("second"))
    geometry = _Geometry()

    result = group.apply(geometry, beam)

    assert result.cuts == ["first", "second"]
    assert geometry.cuts == []  # applied to a copy


def test_group_applies_none_of_its_subprocessings_if_one_fails(group, beam, mocker):
    from compas_timber.errors import FeatureApplicationError

    first, second = group.subprocessings
    mocker.patch.object(first, "apply", side_effect=_cutting("first"))  # changes the geometry in place
    mocker.patch.object(second, "apply", side_effect=FeatureApplicationError("plane", "element", "no intersection"))
    geometry = _Geometry()

    with pytest.raises(FeatureApplicationError):
        group.apply(geometry, beam)

    assert geometry.cuts == []


def test_writer_wraps_the_group_subprocessings(group):
    element = _writer()._create_processing(group)

    assert element.tag == "ProcessingGroup"
    assert element.attrib["Name"] == "Cuts"
    (wrapper,) = list(element)
    assert wrapper.tag == "Processings"
    assert [child.tag for child in wrapper] == ["JackRafterCut", "JackRafterCut"]
    assert [child.attrib["ReferencePlaneID"] for child in wrapper] == ["1", "2"]


def test_writer_scales_the_group_subprocessings_once():
    group = ProcessingGroup("Cuts", [JackRafterCut(OrientationType.START, start_x=0.1)])

    element = _writer("M")._create_processing(group)

    assert element.find("Processings/JackRafterCut/StartX").text == "100.000"


def test_group_add_subprocessing_appends(group):
    drilling = Drilling(start_x=50.0)

    group.add_subprocessing(drilling)

    assert group.subprocessings[-1] is drilling and len(group.subprocessings) == 3


def test_only_a_group_holds_subprocessings():
    cut = JackRafterCut(OrientationType.START, start_x=100.0)

    with pytest.raises(AttributeError):
        cut.add_subprocessing(Drilling(start_x=50.0))
    assert not hasattr(cut, "subprocessings")


def test_writer_part_contains_the_group(group, beam):
    from compas_timber.model import TimberModel

    model = TimberModel(tolerance=Tolerance(unit="MM"))
    beam.add_feature(group)
    model.add_element(beam)

    root = ET.fromstring(BTLxWriter().model_to_xml(model))

    groups = root.findall(".//{0}Part/{0}Processings/{0}ProcessingGroup".format(NS))
    assert len(groups) == 1
    assert len(groups[0].findall("{0}Processings/{0}JackRafterCut".format(NS))) == 2


def test_group_survives_serialization(group):
    from compas.data import json_dumps
    from compas.data import json_loads

    restored = json_loads(json_dumps(group))

    assert restored.name == "Cuts"
    assert [(p.orientation, p.start_x, p.ref_side_index) for p in restored.subprocessings] == [("start", 100.0, 0), ("end", 900.0, 1)]


def test_group_keeps_is_joinery_over_serialization():
    from compas.data import json_dumps
    from compas.data import json_loads

    group = ProcessingGroup("Cuts", [JackRafterCut(start_x=100.0)], is_joinery=False)

    assert json_loads(json_dumps(group)).is_joinery is False


def test_group_needs_a_name():
    with pytest.raises(ValueError):
        ProcessingGroup(subprocessings=[JackRafterCut()])


def test_group_name_defaults_to_the_class_group_name():
    class Notch(ProcessingGroup):
        GROUP_NAME = "Notch"

    assert Notch().name == "Notch"
    assert Notch(name="Deep notch").name == "Deep notch"
    assert Notch().subprocessings == []


def test_writer_refuses_an_empty_group():
    with pytest.raises(ValueError):
        _writer()._create_processing(ProcessingGroup("Empty", []))


def test_group_wraps_the_error_of_a_subprocessing(group, beam, mocker):
    from compas_timber.errors import FeatureApplicationError

    first, second = group.subprocessings
    mocker.patch.object(first, "apply", side_effect=lambda geometry, element: geometry)
    mocker.patch.object(second, "apply", side_effect=FeatureApplicationError("plane", "element", "no intersection"))

    with pytest.raises(FeatureApplicationError) as info:
        group.apply(mocker.Mock(), beam)

    assert info.value.message == "Failed to apply subprocessing 1 (JackRafterCut) of the Cuts: no intersection"
    assert (info.value.feature_geometry, info.value.element_geometry) == ("plane", "element")


def test_reader_reads_a_group_with_its_subprocessings(group, beam):
    model = TimberModel(tolerance=Tolerance(unit="MM"))
    beam.add_feature(group)
    model.add_element(beam)

    read_model = BTLxReader().xml_to_model(BTLxWriter().model_to_xml(model))

    (read,) = read_model.beams[0].features
    assert type(read) is ProcessingGroup
    assert read.name == "Cuts"
    assert [type(p) for p in read.subprocessings] == [JackRafterCut, JackRafterCut]
    assert [p.start_x for p in read.subprocessings] == pytest.approx([100.0, 900.0])


def test_reader_reads_every_group_as_a_processing_group():
    assert BTLxReader()._processing_types["ProcessingGroup"] is ProcessingGroup
