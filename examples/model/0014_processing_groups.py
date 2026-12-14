"""
Processing groups and user attributes, written to BTLx and read back.

A beam gets:

- a ``Taper`` at both ends: a ``ProcessingGroup`` of four JackRafterCuts per end, computed from the beam by ``Taper.from_beam``;
- a ``ProcessingGroup`` of two cuts made by hand, named "Trim", with a user attribute.

The model is written to BTLx and read back: every group is read as a ``ProcessingGroup`` with its name, its
subprocessings and its user attributes.
"""

import argparse

from compas.geometry import Frame
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Vector
from compas.tolerance import Tolerance

from compas_timber.btlx import BTLxReader
from compas_timber.elements import Beam
from compas_timber.fabrication import BTLxWriter
from compas_timber.fabrication import JackRafterCut
from compas_timber.fabrication import ProcessingGroup
from compas_timber.fabrication import Taper
from compas_timber.fabrication import TaperPositionType
from compas_timber.model import TimberModel


def build_model():
    model = TimberModel(tolerance=Tolerance(unit="MM"))
    beam = Beam(Frame.worldXY(), length=6000.0, width=400.0, height=400.0)
    beam.name = "column"

    # a taper: its cuts are computed from the blank as it is now, so make it after process_joinery() in a model with joints
    beam.add_feature(Taper.from_beam(beam, length=2000.0, depth=60.0, position=TaperPositionType.BOTH))

    # a group of processings made by hand
    start = JackRafterCut.from_plane_and_beam(Plane(Point(20.0, 0.0, 0.0), Vector(-1.0, 0.0, 0.3)), beam)
    end = JackRafterCut.from_plane_and_beam(Plane(Point(5980.0, 0.0, 0.0), Vector(1.0, 0.0, 0.3)), beam)
    trim = ProcessingGroup(name="Trim", subprocessings=[start, end])
    trim.add_user_attribute("Note", "check on site")
    beam.add_feature(trim)

    model.add_element(beam)
    return model


def describe(model, title):
    print(title)
    for beam in model.beams:
        for feature in beam.features:
            subprocessings = feature.subprocessings if isinstance(feature, ProcessingGroup) else []
            print("  {} '{}': {} subprocessing(s), user attributes {}".format(type(feature).__name__, feature.name, len(subprocessings), feature.user_attributes))


def main(filepath):
    model = build_model()
    describe(model, "Model:")

    BTLxWriter().write(model, filepath)
    print("Written: {}".format(filepath))

    reader = BTLxReader()
    describe(reader.read(filepath), "Read back:")
    reader.print_errors()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Write a beam with processing groups to BTLx and read it back")
    parser.add_argument("--filepath", default="processing_groups.btlx", help="The BTLx file to write (default: processing_groups.btlx)")
    args = parser.parse_args()
    main(args.filepath)
