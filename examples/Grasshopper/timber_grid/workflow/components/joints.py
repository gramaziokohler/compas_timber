"""JOINTS. Tags the beams, finds how they meet, and exchanges the joints with the joint designer: families.json
to it, designs.json from it.

Inputs:
    Beams        list  no hint  COMPAS Timber's beams
    Tags         list  str      a name for each beam (empty: its category's letter and a number)
    CatA, CatB   list  str      the categories of the joint rules, pair by pair: the first one's beam is male
    Folder       item  str      the folder of the exchange files, from the .gh file's: exchange
    MaxDistance  item  float    how far apart two centerlines may pass and still be joined

Outputs: report, Elements (the tagged beams), Design (for the joint rules), Rules (single joints), tags, points,
joints, joint_ids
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
import gh_designer

given = globals().get  # an input you did not create counts as left empty
out = gh_designer.joints(
    ghenv.Component,
    beams=given("Beams"),
    tags=given("Tags"),
    first=given("CatA"),
    second=given("CatB"),
    folder=given("Folder"),
    max_distance=given("MaxDistance"),
)
report, Elements, Design, Rules, tags, points, joints, joint_ids = out.report, out.beams, out.design, out.rules, out.tags, out.points, out.joints, out.joint_ids
