"""The joint designer's window parts and drawing style (compas_timber's examples/model/0014_joint_explorer.py), which the
toolpath planner shares: taken from there, so that both stay alike."""

import importlib.util
import os

import compas_timber

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(compas_timber.__file__))))
EXPLORER = os.path.join(ROOT, "examples", "model", "0014_joint_explorer.py")


def _load():
    spec = importlib.util.spec_from_file_location("joint_explorer", EXPLORER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


designer = _load()
