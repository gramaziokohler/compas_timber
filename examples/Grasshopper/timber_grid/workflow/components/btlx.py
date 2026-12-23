"""Writes the model's BTLx: COMPAS Timber's own component, with two changes, marked "changed": a path
can start from the .gh file's folder, and without write, it does nothing."""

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

# --- from here on COMPAS Timber's own component, CT_BTLx of timber_design 0.3.1, changed where marked so ---
import Grasshopper
import Rhino
from timber_design.ghpython.ghcomponent_helpers import item_input_valid_cpython

from compas_timber.fabrication import BTLxWriter


class WriteBTLx(Grasshopper.Kernel.GH_ScriptInstance):
    def RunScript(self, model, path, write: bool):
        if not item_input_valid_cpython(ghenv, model, "Model"):
            return
        if not write:  # changed: the BTLx takes as long to make as the beams, on every change; the official one makes it anyway
            return

        btlx = BTLxWriter(file_name=str(Rhino.RhinoDoc.ActiveDoc.Name))

        if write:
            if not item_input_valid_cpython(ghenv, path, "Path"):
                return
            path = os.path.join(os.path.dirname(HERE), path) if HERE else path  # changed: from the .gh file's folder; a full path stays as it is
            XML = btlx.write(model, path)
        else:
            XML = btlx.model_to_xml(model)

        return XML
