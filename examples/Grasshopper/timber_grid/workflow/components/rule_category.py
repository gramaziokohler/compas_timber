"""JOINT RULE BY CATEGORY, as COMPAS Timber's component of that name, with the joint type and its parameters
from the joint designer instead of the right-click menu (which has no rotational joints): X joints between beams of the
two categories get the design of the X family, the beam of the first category being the male one.

Inputs: Design (item, str: the Joints component's), CatA, CatB (item, str)
Outputs: Rule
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

ct_setup.prepare()  # COMPAS Timber from this repository, with the rotational joints
import gh_designer
from timber_design.workflow import CategoryRule

Rule = None
if CatA and CatB:
    joint_type, parameters = gh_designer.joint_of(Design, "X")
    Rule = CategoryRule(joint_type, str(CatA), str(CatB), **parameters)
    ghenv.Component.Message = joint_type.__name__
