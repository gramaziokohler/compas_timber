import xml.etree.ElementTree as ET

import pytest
from compas.data import json_dumps
from compas.data import json_loads
from compas.geometry import Frame
from compas.tolerance import Tolerance

from compas_timber.btlx import BTLxReader
from compas_timber.elements import Beam
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import JackRafterCut
from compas_timber.fabrication import OrientationType
from compas_timber.fabrication import ProcessingGroup
from compas_timber.model import TimberModel


def _cut(start_x=100.0):
    return JackRafterCut(OrientationType.START, start_x=start_x)


def _model(*features, unit="MM", length=6000.0, size=400.0):
    model = TimberModel(tolerance=Tolerance(unit=unit))
    beam = Beam(Frame.worldXY(), length=length, width=size, height=size)
    for feature in features:
        beam.add_feature(feature)
    model.add_element(beam)
    return model


def _processings(xml):
    namespace = "{https://www.design2machine.com}"
    return ET.fromstring(xml).find(".//{0}Part/{0}Processings".format(namespace))


def _tag(element):
    return element.tag.split("}")[-1]


# ---- API ---------------------------------------------------------------------------------------


def test_add_user_attribute():
    cut = _cut()
    cut.add_user_attribute("Note", "check")
    cut.add_user_attribute("Count", 3)
    cut.add_user_attribute("Ratio", 0.5)

    assert cut.user_attributes == [("Note", "check"), ("Count", 3), ("Ratio", 0.5)]


def test_user_attributes_are_a_copy():
    cut = _cut()
    cut.user_attributes.append(("Note", "lost"))

    assert cut.user_attributes == []


def test_add_user_attributes():
    cut = _cut()
    cut.add_user_attribute("Note", "check")
    cut.add_user_attributes([("Count", 3), ("Ratio", 0.5)])

    assert cut.user_attributes == [("Note", "check"), ("Count", 3), ("Ratio", 0.5)]


@pytest.mark.parametrize("value", [True, None, [1.0]])
def test_user_attribute_value_must_be_str_int_or_float(value):
    with pytest.raises(ValueError):
        _cut().add_user_attribute("Bad", value)


def test_user_attributes_survive_serialization():
    cut = _cut()
    cut.add_user_attribute("Note", "check")
    cut.add_user_attribute("Ratio", 0.5)

    restored = json_loads(json_dumps(cut))

    assert restored.user_attributes == [("Note", "check"), ("Ratio", 0.5)]


# ---- writer ------------------------------------------------------------------------------------


def test_writer_writes_user_attributes_first():
    cut = _cut()
    cut.add_user_attribute("Note", "check")
    cut.add_user_attribute("Count", 3)
    cut.add_user_attribute("Ratio", 0.5)

    (element,) = list(_processings(BTLxWriter().model_to_xml(_model(cut))))

    first = list(element)[0]
    assert _tag(first) == "UserAttributes"
    assert [a.attrib for a in first] == [
        {"Name": "Note", "Value": "check", "Type": "string"},
        {"Name": "Count", "Value": "3", "Type": "integer"},
        {"Name": "Ratio", "Value": "0.5", "Type": "real"},
    ]


def test_writer_writes_no_user_attributes_without_any():
    (element,) = list(_processings(BTLxWriter().model_to_xml(_model(_cut()))))

    assert all(_tag(child) != "UserAttributes" for child in element)


def test_writer_writes_user_attributes_as_given_also_in_meters():
    group = ProcessingGroup("Cuts", [_cut(0.1)])
    group.add_user_attribute("Offset", 0.5)

    with pytest.warns(UserWarning):
        xml = BTLxWriter().model_to_xml(_model(group, unit="M", length=6.0, size=0.4))

    (element,) = list(_processings(xml))
    assert [a.attrib["Value"] for a in list(element)[0]] == ["0.5"]
    assert [_tag(child) for child in element] == ["UserAttributes", "Processings"]


# ---- reader ------------------------------------------------------------------------------------


def test_reader_reads_user_attributes():
    cut = _cut()
    cut.add_user_attribute("Note", "check")
    cut.add_user_attribute("Count", 3)
    cut.add_user_attribute("Ratio", 0.5)

    model = BTLxReader().xml_to_model(BTLxWriter().model_to_xml(_model(cut)))

    (read,) = model.beams[0].features
    assert type(read) is JackRafterCut
    assert read.user_attributes == [("Note", "check"), ("Count", 3), ("Ratio", 0.5)]
    assert read.start_x == pytest.approx(100.0)


@pytest.mark.parametrize(
    "attribute",
    [
        '<UserAttribute Value="1.0" Type="real"/>',
        '<UserAttribute Name="Length" Type="real"/>',
        '<UserAttribute Name="Length" Value="1.0" Type="complex"/>',
        '<UserAttribute Name="Count" Value="abc" Type="integer"/>',
    ],
)
def test_reader_logs_an_invalid_user_attribute_and_reads_the_rest(attribute):
    cut = _cut()
    cut.add_user_attribute("Placeholder", "x")
    xml = BTLxWriter().model_to_xml(_model(cut, _cut(200.0)))
    placeholder = '<UserAttribute Name="Placeholder" Value="x" Type="string"/>'
    assert placeholder in xml
    xml = xml.replace(placeholder, attribute)
    reader = BTLxReader()

    with pytest.warns(UserWarning, match="error"):
        model = reader.xml_to_model(xml)

    (read,) = model.beams[0].features  # the processing with the invalid attribute is skipped
    assert read.start_x == pytest.approx(200.0)
    (error,) = reader.errors
    assert error.processing_type == "JackRafterCut"
    assert "Invalid user attribute" in error.message
