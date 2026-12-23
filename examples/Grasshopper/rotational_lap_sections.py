"""Grasshopper: writes the sections drawn on a Rhino layer to the file the joint explorer watches.

Draw each section as a closed polyline on one layer, flat in the Top view: X along the floor towards the hook, by the
rotation axis, Y along the male beam. Its size doesn't matter: the joint scales it evenly to the female beam's
width and moves its two sides together or apart to fit the floor, which keeps its angles, or, without `keep_angles`,
stretches it to both. Give it a name (Properties > Name), which the explorer shows in its "Section" dropdown.

In Grasshopper (Rhino 8), a Python 3 Script component with an input `run` (bool) and an output `report` calls it::

    import importlib
    import sys

    folder = "C:/path/to/compas_timber/examples/Grasshopper"
    if folder not in sys.path:
        sys.path.append(folder)
    import rotational_lap_sections

    importlib.reload(rotational_lap_sections)  # changes to this file count without restarting Rhino
    report = rotational_lap_sections.update(ghenv.Component, run=run)

With `run` True, it reads the layer twice a second and writes the file when a section changed; `report` lists the
file, the sections written, and the curves left out and why. `update` also takes the `layer` to read and the `path` of
the file to write, if not the defaults. Then start the explorer on the file, from the compas_timber folder::

    python examples/model/0014_joint_explorer.py --sections "C:/path/to/sections.json"

Only the standard library and what Rhino gives: it runs in Rhino's own Python 3.9, compas_timber or not.

The file is JSON: ``{"layer": ..., "source": ..., "sections": [{"name": "Chevron", "points": [[x, y], ...]}, ...]}``,
the sections in the order of their names.

"""

import io
import json
import os

DEFAULT_LAYER = "Rotational lap sections"
FILE_NAME = "sections.json"
INTERVAL = 500  # milliseconds between reads of the layer


# --------------------------------------------------------------------------
# without Rhino
# --------------------------------------------------------------------------


def section_corners(points, tolerance):
    """The corners of a closed polyline flat in XY, as [x, y], from its points (x, y, z), the first repeated at the end
    or not; or None and the reason it isn't a section."""
    if any(abs(point[2] - points[0][2]) > tolerance for point in points):
        return None, "is not flat in the XY plane: draw it in the Top view"
    corners = []
    for x, y, _ in points:
        if not corners or abs(x - corners[-1][0]) > tolerance or abs(y - corners[-1][1]) > tolerance:
            corners.append([x, y])
    if len(corners) > 1 and abs(corners[0][0] - corners[-1][0]) <= tolerance and abs(corners[0][1] - corners[-1][1]) <= tolerance:
        corners.pop()
    if len(corners) < 3:
        return None, "has fewer than 3 corners"
    return [[round(x, 6), round(y, 6)] for x, y in corners], None


def unique_names(names):
    """The names, a number added to repeated ones."""
    result, seen = [], set()
    for name in names:
        unique, count = name, 1
        while unique in seen:
            count += 1
            unique = "{} ({})".format(name, count)
        seen.add(unique)
        result.append(unique)
    return result


def sections_text(sections, layer, source):
    """The file's text, from (name, corners) pairs."""
    sections = sorted(sections, key=lambda section: section[0].lower())
    data = {"layer": layer, "source": source, "sections": [{"name": name, "points": corners} for name, corners in sections]}
    return json.dumps(data, indent=2)


def write_if_changed(path, text):
    """Writes the text to the file unless it holds it already, replacing it in one go so that the explorer never reads
    half a file. True if it wrote."""
    try:
        with io.open(path, "r", encoding="utf-8") as stream:
            if stream.read() == text:
                return False
    except (IOError, OSError):
        pass
    temporary = path + ".writing"
    with io.open(temporary, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(temporary, path)
    return True


# --------------------------------------------------------------------------
# in Grasshopper
# --------------------------------------------------------------------------


def find_layer(doc, name):
    index = doc.Layers.FindByFullPath(name, -1)
    if index >= 0:
        return doc.Layers[index]
    for candidate in doc.Layers:
        if not candidate.IsDeleted and candidate.Name == name:
            return candidate
    return None


def read_object(obj, tolerance):
    """The name and corners of a section drawn as a Rhino object, or its name and the reason it isn't one."""
    import Rhino

    name = obj.Attributes.Name or "Unnamed {}".format(str(obj.Id)[:8])
    curve = obj.Geometry
    if not isinstance(curve, Rhino.Geometry.Curve):
        return name, None, "is not a curve"
    if not curve.IsClosed:
        return name, None, "is not closed"
    found, polyline = curve.TryGetPolyline()
    if not found:
        return name, None, "is not a polyline: use straight segments only"
    corners, reason = section_corners([(point.X, point.Y, point.Z) for point in polyline], tolerance)
    return name, corners, reason


def update(component, layer=None, path=None, run=True):
    """Reads the sections on the layer and writes them to the file, if `run`; and, if `run`, has Grasshopper call the
    component again in a moment.

    Parameters
    ----------
    component : Grasshopper.Kernel.IGH_Component
        The component calling: ``ghenv.Component``.
    layer : str, optional
        The layer to read, by name or full path. Default: "Rotational lap sections".
    path : str, optional
        The file to write. Default: sections.json in the folder of the Rhino file.
    run : bool, optional
        False: read the layer, but write nothing and stop reading it again.

    Returns
    -------
    str
        The report: the file, the sections written, and the curves left out and why.

    """
    import Grasshopper
    import Rhino

    warning = Grasshopper.Kernel.GH_RuntimeMessageLevel.Warning
    doc = Rhino.RhinoDoc.ActiveDoc
    layer_name = layer or DEFAULT_LAYER
    if not path:
        if not doc.Path:
            component.Message = "no file"
            return "Save the Rhino file first, or give a path: the sections are written to {} in its folder.".format(FILE_NAME)
        path = os.path.join(os.path.dirname(doc.Path), FILE_NAME)
    path = os.path.abspath(path)

    if run:  # read the layer again in a moment: the same as a Trigger connected to the component
        component.OnPingDocument().ScheduleSolution(INTERVAL, Grasshopper.Kernel.GH_Document.GH_ScheduleDelegate(lambda document: component.ExpireSolution(False)))

    layer = find_layer(doc, layer_name)
    if layer is None:
        component.Message = "no layer"
        return 'No layer named "{}" in this Rhino file: draw the sections on it, or give the layer to read.'.format(layer_name)

    read, left_out = [], []
    for obj in doc.Objects.FindByLayer(layer) or []:
        name, corners, reason = read_object(obj, doc.ModelAbsoluteTolerance)
        if corners is None:
            left_out.append("{}: {}".format(name, reason))
            component.AddRuntimeMessage(warning, "Left out {}: {}".format(name, reason))
        else:
            read.append((name, corners))
    sections = list(zip(unique_names([name for name, _ in read]), [corners for _, corners in read]))

    lines = ["{} section(s) from layer {}, for {}".format(len(sections), layer_name, path)]
    lines += ["  {}: {} corners".format(name, len(corners)) for name, corners in sorted(sections, key=lambda section: section[0].lower())]
    if left_out:
        lines += ["left out:"] + ["  " + line for line in left_out]
    if run:
        written = write_if_changed(path, sections_text(sections, layer_name, doc.Path or ""))
        component.Message = "{} section(s){}".format(len(sections), ", written" if written else "")
    else:
        component.Message = "paused"
        lines.append("paused: set run to True to write the file")
    return "\n".join(lines)
