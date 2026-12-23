"""The parts of examples/Grasshopper/timber_grid which work without Rhino."""

import base64
import importlib.util
import os
import sys
import zlib

import pytest
from compas.geometry import Line
from compas.geometry import Point
from compas.tolerance import Tolerance

from compas_timber.connections import XRotationalLapJoint
from compas_timber.elements import Beam
from compas_timber.model import TimberModel

EXAMPLE = os.path.join(os.path.dirname(__file__), "..", "..", "examples", "Grasshopper", "timber_grid")
WORKFLOW = os.path.join(EXAMPLE, "workflow")


@pytest.fixture
def members(monkeypatch):
    """The members of the grid of four cubes, as the example's Rhino file has them."""
    monkeypatch.syspath_prepend(WORKFLOW)
    from timber_grids import beams
    from timber_grids import typologies
    from timber_grids.voxels import VoxelModel

    voxels = VoxelModel(1500.0, (0.0, 0.0, 0.0))
    for corner in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)):
        low = [1500.0 * value for value in corner]
        voxels.add(voxels.cell_of_box(low, [value + 1500.0 for value in low], 0.001))
    found = typologies.crossing_lines(voxels, None)
    beams.tag_in_order(found)
    yield found
    for name in [name for name in sys.modules if name.split(".")[0] == "timber_grids"]:
        del sys.modules[name]


def test_the_grid_is_tagged_by_the_types_of_its_beams(members):
    tags = [member["tag"] for member in members]
    assert len(set(tags)) == len(tags) == 27
    assert [sum(tag.startswith(letter) for tag in tags) for letter in "CXYL"] == [8, 8, 8, 3]


def test_beams_of_the_grid_take_rotational_laps(members):
    model = TimberModel(tolerance=Tolerance(unit="MM", absolute=1e-3, relative=1e-3))
    beams = {}
    for member in members:
        beams[member["tag"]] = Beam.from_centerline(Line(Point(*member["start"]), Point(*member["end"])), width=100.0, height=100.0)
        model.add_element(beams[member["tag"]])
    model.connect_adjacent_beams(max_distance=1.0)
    crossing = [candidate.elements for candidate in model.joint_candidates]
    assert len(crossing) == 48
    order = {beam: "CXYL".index(tag[0]) for tag, beam in beams.items()}
    for pair in crossing:
        female, male = sorted(pair, key=order.get)
        XRotationalLapJoint.create(model, male, female)
    assert model.process_joinery() == []


def test_the_example_tools_are_those_the_recipes_go_by():
    spec = importlib.util.spec_from_file_location("timber_grid_tools", os.path.join(WORKFLOW, "planner", "tools.py"))
    tools = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = tools
    try:
        spec.loader.exec_module(tools)
        box = tools.read(tools.find(EXAMPLE))
    finally:
        del sys.modules[spec.name]
    assert {number: round(tool.diameter) for number, tool in box.items()} == {301: 1, 390: 16, 403: 20, 502: 60}


def test_the_definition_holds_the_scripts_as_they_are():
    with open(os.path.join(EXAMPLE, "timber_grid.gh"), "rb") as stream:
        definition = zlib.decompress(stream.read(), -15)
    folder = os.path.join(WORKFLOW, "components")
    for name in os.listdir(folder):
        if name.endswith(".py"):
            with open(os.path.join(folder, name), "rb") as stream:
                script = stream.read().replace(b"\r\n", b"\n")
            assert base64.b64encode(script) in definition, name + " was changed after timber_grid.gh was made"
