"""Grasshopper: the voxel grid. The centerlines of a timber grid from the voxels drawn on a Rhino layer, standing in for
a design of your own: any other centerlines can go into Beam from Curve instead."""

import json

import gh_common
import Rhino
from timber_grids import beams
from timber_grids import typologies
from timber_grids.voxels import VoxelModel


class Outputs(object):
    """The component's outputs, by name."""

    def __init__(self, report):
        self.report = report
        self.centerlines, self.tags, self.cells = [], [], []


def voxel_model(size, origin, counts, boxes, tolerance):
    """The voxel model of the boxes and of a block of `counts` cells ("2x2x1"); None without either. A cell is `size`
    wide, by default as the largest box, else 1000."""
    corners = [gh_common.corners(box) for box in boxes]
    if corners and not size:
        low, high = max(corners, key=lambda pair: max(b - a for a, b in zip(*pair)))
        size = max(b - a for a, b in zip(low, high))
        origin = origin or low
    size, origin = float(size or 1000.0), tuple(origin or (0.0, 0.0, 0.0))
    voxels = VoxelModel(size, origin)
    if counts:
        numbers = [int(value) for value in str(counts).lower().replace(",", "x").split("x") if value.strip()]
        if len(numbers) != 3:
            raise ValueError('Counts are three numbers, as "2x2x1", got "{}".'.format(counts))
        for cell in VoxelModel.block(size, numbers, origin).cells:
            voxels.add(cell)
    for low, high in corners:
        voxels.add(voxels.cell_of_box(low, high, tolerance))
    return voxels if voxels.cells else None


def update(component, layer=None, boxes=None, counts=None, size=None, origin=None, settings=None):
    """The centerlines of the grid; with a `layer`, of the voxels drawn on it, solved again whenever they change.
    `settings`: changes to `typologies.CROSSING_LINES`, as JSON. Returns :class:`Outputs`."""
    gh_common.check_units(component)
    try:
        settings = json.loads(settings) if settings else None
        boxes = [box for box in boxes or [] if box is not None]
        if layer:
            gh_common.watch_layer(component, str(layer))
            boxes += gh_common.layer_objects(str(layer))
        origin = (origin.X, origin.Y, origin.Z) if origin is not None else None
        voxels = voxel_model(size, origin, counts, boxes, Rhino.RhinoDoc.ActiveDoc.ModelAbsoluteTolerance)
        if voxels is None:
            component.Message = "no voxels"
            return Outputs('Draw cubes on the layer "{}", or give counts, as 2x2x1.'.format(layer or "voxels"))
        members = typologies.crossing_lines(voxels, settings)
    except ValueError as error:  # JSON's too
        gh_common.fail(component, str(error))
        component.Message = "error"
        return Outputs(str(error))

    outputs = Outputs("")
    outputs.tags = beams.tag_in_order(members)
    outputs.centerlines = [gh_common.line(member["start"], member["end"]) for member in members]
    outputs.cells = [gh_common.cell_box(voxels, cell) for cell in sorted(voxels.cells)]
    counted = dict((kind, sum(1 for member in members if member["type"] == kind)) for kind in typologies.TYPES)
    lines = ["{} beams: {column} columns, {x} X beams, {y} Y beams, {lock} lock beams".format(len(members), **counted)]
    lines.append("{} voxels, {:g} wide, from ({:g}, {:g}, {:g})".format(len(voxels.cells), voxels.size, *voxels.origin))
    outputs.report = "\n".join(lines)
    component.Message = "{} beams".format(len(members))
    return outputs
