"""JOINT DESIGNER. Opens the joint designer on the folder's joint families when the button is pressed.

Inputs: Folder (item, str), DefineJoints (item, bool: a button)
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
import gh_designer

given = globals().get
report = gh_designer.launcher(ghenv.Component, folder=given("Folder"), pressed=given("DefineJoints"))
