import os
import runpy

import pytest
from compas.geometry import Line
from compas.geometry import Point

EXAMPLE = os.path.join(os.path.dirname(__file__), "..", "..", "examples", "Grasshopper", "rotational_joints.py")


@pytest.mark.requires_occ
def test_the_example_makes_beams_which_turn_about_one_axis_each(tmp_path):
    path = str(tmp_path / "joints.btlx")
    males = [Line(Point(-300, 0, 0), Point(1000, 0, 0)), Line(Point(600, 0, 600), Point(600, 1200, 600))]
    females = [Line(Point(0, -300, 0), Point(0, 400, 0)), Line(Point(600, 400, 0), Point(600, -300, 0))]  # drawn either way
    females += [Line(Point(0, y, 600), Point(1200, y, 600)) for y in (0, 1200)]

    result = runpy.run_path(EXAMPLE, {"males": males, "females": females, "path": path})

    assert result["report"] == "6 beams, 4 joints\nwritten to {}".format(path)
    assert os.path.getsize(path) > 0
    assert len(result["axes"]) == 2
    assert [type(joint).__name__ for joint in result["model"].joints].count("XRotationalLapJoint") == 2
    assert all(shape.volume < beam.blank.volume for shape, beam in zip(result["geometry"], result["model"].beams))
