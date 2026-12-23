"""ASSEMBLY SIMULATION. The model's beams at a moment of their assembly, each going in as its joints let it.

Inputs:
    Model        item  no hint  the Model component's
    Geometry     list  Brep     the Model component's
    progress     item  float    0 to 1 for the whole assembly
    disassemble  item  bool     take the beams out, last first
    distance     item  float    how far a beam slides (500)

Outputs: report, placed, moving, axis, tags, points, count
"""

# ruff: noqa: E402, F401, F821

import os
import sys

# the code of this example: the "workflow" folder beside the .gh file
HERE = ghenv.Component.OnPingDocument().FilePath  # given by Grasshopper
WORKFLOW = os.path.join(os.path.dirname(HERE or ""), "workflow")
if not os.path.isdir(WORKFLOW):
    raise ImportError("Open the .gh file from its folder in compas_timber's repository, with the folder workflow beside it.")
for path in (WORKFLOW, os.path.join(WORKFLOW, "gh")):
    if path not in sys.path:
        sys.path.insert(0, path)
sys.dont_write_bytecode = True  # no __pycache__ folders in the repository
import ct_setup
import gh_common

ct_setup.prepare()  # COMPAS Timber from this repository, with the rotational joints
gh_common.forget()  # read the example's files again, so that edits to them count without restarting Rhino
import gh_assembly

given = globals().get  # an input you did not create counts as left empty
out = gh_assembly.update(
    ghenv.Component,
    model=given("Model"),
    geometry=given("Geometry"),
    progress=given("progress"),
    disassemble=given("disassemble"),
    distance=given("distance"),
)
report, placed, moving, axis, tags, points, count = out.report, out.placed, out.moving, out.axis, out.tags, out.points, out.count
