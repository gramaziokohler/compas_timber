"""TOOLPATH PLANNER. Sends the finished beams, tagged, with their joints, Breps and BTLx processings, to the
toolpath planner, and opens it, when the button is pressed.

Inputs:
    Model          item  no hint  the Model component's
    Folder         item  str      the exchange folder, as the Joints component's
    PlanToolpaths  item  bool     a button
Outputs: report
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
import gh_planner

given = globals().get  # an input you did not create counts as left empty
report = gh_planner.launcher(ghenv.Component, model=given("Model"), folder=given("Folder"), pressed=given("PlanToolpaths"))
