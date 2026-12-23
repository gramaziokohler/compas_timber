"""VOXEL GRID. The centerlines of a timber grid from voxels, standing in for a design of
your own.

Create only the inputs you use (zoom in on the component, + / -); right-click each to set its access and type hint:
    layer     item  str        the Rhino layer the voxels are drawn on, e.g. voxels: followed as they change
    settings  item  str        JSON, e.g. {"x": {"width": 120}, "extension": 300} or {"locks": false}
    boxes     list  Box        voxels as boxes, instead of a layer or with it
    counts    item  str        a block of voxels, e.g. 2x2x1
    size      item  float      how wide a voxel is; without it, as the largest box
    origin    item  Point3d    the lowest corner of the first voxel

Outputs: report, centerlines, tags, categories (the tags' letters: C, X, Y, L), cells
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
import gh_common

gh_common.forget()  # read the example's files again, so that edits to them count without restarting Rhino
import gh_voxels

given = globals().get  # an input you did not create counts as left empty
out = gh_voxels.update(
    ghenv.Component,  # given by Grasshopper
    layer=given("layer"),
    boxes=given("boxes"),
    counts=given("counts"),
    size=given("size"),
    origin=given("origin"),
    settings=given("settings"),
)
report, centerlines, tags, cells = out.report, out.centerlines, out.tags, out.cells
categories = [tag.rstrip("0123456789") for tag in tags]  # which the joint rules go by
