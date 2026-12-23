"""What the Grasshopper components of the workflow share: reloading, the project folder, reading its files, and
turning their data into Rhino geometry.

Runs in Rhino 8's Python 3 (3.9), with RhinoCommon and Grasshopper; the rest of the workflow, `timber_grids`, needs
neither.

"""

import os
import sys
import time

import Grasshopper
import Rhino
import scriptcontext
from timber_grids import exchange

TICK = 0.3  # seconds between looks at the files the components follow
SETTLE = 0.3  # seconds a burst of changes to the voxels must be over before the grid is solved again
PREFIXES = ("timber_grids", "gh_")
WATCHES, DIRTY, TIMER = "timber_grids:watches", "timber_grids:dirty", "timber_grids:timer"
VERSION = os.path.getmtime(os.path.abspath(__file__))  # the timer is started again when this file changes


def forget():
    """Forgets the workflow's modules, so that the next import reads them again: edits to them count at once, without
    restarting Rhino. Data read from the project folder is kept (in `scriptcontext.sticky`)."""
    for name in [name for name in sys.modules if name.startswith(PREFIXES)]:
        del sys.modules[name]


def project_folder(component, folder):
    """The project folder: `folder` if given (a relative one from the folder of the Grasshopper file), else
    the folder of the Grasshopper file; None if neither."""
    path = component.OnPingDocument().FilePath
    here = os.path.dirname(path) if path else None
    if folder:
        folder = str(folder)
        if not os.path.isabs(folder):
            if here is None:
                return None
            folder = os.path.join(here, folder)
        return os.path.abspath(folder)
    return here


def sticky():
    """Grasshopper's store which outlives a solution: `scriptcontext.sticky`."""
    return scriptcontext.sticky


def follow(component, paths=(), check=None, soon=False):
    """Has Grasshopper solve the component again once one of the files `paths` changes (its time or size), `check()`
    gives another value, or, with `soon`, at the next tick: until then, nothing is solved again.

    One timer on Rhino's UI thread looks at all of them, a few times a second: only at the files' times, which costs
    nothing, while a solution redraws the components' previews (the beams' Breps), which made Rhino lag when each
    component was solved again twice a second to look at its files itself."""
    watch = {"component": component, "paths": list(paths), "check": check, "soon": bool(soon)}
    watch["stamps"] = [file_stamp(path) for path in watch["paths"]]
    watch["value"] = check() if check is not None else None
    scriptcontext.sticky.setdefault(WATCHES, {})[str(component.InstanceGuid)] = watch
    _start_timer()


def unfollow(component):
    """No longer solves the component again for a change `follow` looked for."""
    scriptcontext.sticky.get(WATCHES, {}).pop(str(component.InstanceGuid), None)


def following(component):
    """Whether the component waits for a change `follow` looks for."""
    return str(component.InstanceGuid) in scriptcontext.sticky.get(WATCHES, {})


def changed(component):
    """Marks the component to be solved again once a burst of changes (to the voxels) is over."""
    scriptcontext.sticky.setdefault(DIRTY, {})[str(component.InstanceGuid)] = (component, time.time())
    _start_timer()


def paths(folder, *kinds):
    """The paths of the project folder's files of these kinds ("families", "designs")."""
    return [exchange.path_of(folder, kind) for kind in kinds]


def file_stamp(path):
    """A file's time and size, None for no file: what `follow` compares."""
    try:
        status = os.stat(path)
    except OSError:
        return None
    return (status.st_mtime, status.st_size)


def tick():
    """Solves again the components whose files changed, or whose voxels changed a moment ago: what the timer does."""
    watches, dirty, now = scriptcontext.sticky.get(WATCHES, {}), scriptcontext.sticky.get(DIRTY, {}), time.time()
    due = []
    for key, watch in list(watches.items()):
        try:
            if watch["soon"] or [file_stamp(path) for path in watch["paths"]] != watch["stamps"] or (watch["check"] is not None and watch["check"]() != watch["value"]):
                due.append(watch["component"])
                del watches[key]
        except Exception:  # a component's check failing must not stop the others
            due.append(watch["component"])
            del watches[key]
    for key, (component, when) in list(dirty.items()):
        if now - when >= SETTLE:
            due.append(component)
            del dirty[key]
    documents = {}
    for component in due:
        document = component.OnPingDocument()
        if document is None:  # no longer on a canvas
            continue
        if str(getattr(document, "SolutionState", "")) == "Process":  # solving just now: at the next tick
            scriptcontext.sticky.setdefault(DIRTY, {})[str(component.InstanceGuid)] = (component, 0.0)
            continue
        component.ExpireSolution(False)
        documents[id(document)] = document
    for document in documents.values():
        document.NewSolution(False)
    return len(due)


def _start_timer():
    """Starts the timer which calls `tick`, unless one of this version of the file runs."""
    running = scriptcontext.sticky.get(TIMER)
    if running is not None and running["version"] == VERSION:
        return
    if running is not None:
        running["stop"]()
    import Eto.Forms

    timer = Eto.Forms.UITimer()
    timer.Interval = TICK

    def on_tick(sender, event):
        try:
            tick()
        except Exception as error:
            scriptcontext.sticky[TIMER + ":error"] = repr(error)

    timer.Elapsed += on_tick
    timer.Start()

    def stop():
        timer.Stop()
        timer.Elapsed -= on_tick

    scriptcontext.sticky[TIMER] = {"version": VERSION, "stop": stop, "timer": timer}


def load(folder, kind):
    """A file of the project folder, read again only when it changed: a dict with its `stamp` and `data` (None for
    no file), or `error`, for a file which cannot be read. Things made from the data can be kept in the dict: a new one
    comes with every change of the file."""
    path = exchange.path_of(folder, kind)
    stamp = exchange.stamp(folder, kind)
    key = "timber_grids:" + path
    cache = scriptcontext.sticky.get(key)
    if cache is not None and cache["stamp"] == stamp:
        return cache
    cache = {"stamp": stamp, "data": None, "error": None}
    try:
        cache["data"] = exchange.read(folder, kind)
    except exchange.ExchangeError as error:
        cache["error"] = str(error)
    scriptcontext.sticky[key] = cache
    return cache


def layer_objects(name):
    """The geometry of the objects on a layer of the open Rhino document, by its full path ("voxels", "grid::voxels")
    or, failing that, its name."""
    document = Rhino.RhinoDoc.ActiveDoc
    index = document.Layers.FindByFullPath(name, -1)
    if index < 0:
        layer = document.Layers.FindName(name)
        index = layer.Index if layer is not None else -1
    if index < 0:
        raise ValueError('There is no layer "{}" in the Rhino document.'.format(name))
    found = document.Objects.FindByLayer(document.Layers[index]) or []
    return [item.Geometry for item in found if item.Geometry is not None]


def watch_layer(component, name):
    """Has Grasshopper solve the component again whenever an object is added to, moved or changed on, or deleted from
    the layer `name` of the Rhino document, or moved onto or off it: once for a burst of changes."""
    key = "timber_grids:watch:{}".format(component.InstanceGuid)
    watcher = scriptcontext.sticky.get(key)
    if watcher is not None and watcher.get("version") == VERSION and watcher["layer"] == name:
        watcher["component"] = component
        return
    if watcher is not None:
        watcher["stop"]()
    watcher = {"component": component, "layer": name, "version": VERSION}

    def layer_index():
        document = Rhino.RhinoDoc.ActiveDoc
        index = document.Layers.FindByFullPath(name, -1)
        if index < 0:
            layer = document.Layers.FindName(name)
            index = layer.Index if layer is not None else -1
        return index

    def solve_again(indices):
        if watcher["component"].OnPingDocument() is None:  # the component was deleted
            watcher["stop"]()
            return
        if layer_index() in indices:
            changed(watcher["component"])  # the timer solves it again once the changes are over

    def on_object(sender, event):
        solve_again([event.TheObject.Attributes.LayerIndex])

    def on_replace(sender, event):
        solve_again([event.NewRhinoObject.Attributes.LayerIndex, event.OldRhinoObject.Attributes.LayerIndex])

    def on_attributes(sender, event):
        solve_again([event.NewAttributes.LayerIndex, event.OldAttributes.LayerIndex])

    events = [
        ("AddRhinoObject", on_object),
        ("DeleteRhinoObject", on_object),
        ("UndeleteRhinoObject", on_object),
        ("ReplaceRhinoObject", on_replace),
        ("ModifyObjectAttributes", on_attributes),
    ]
    for event, handler in events:
        _subscribe(event, handler)

    def stop():
        for event, handler in events:
            _unsubscribe(event, handler)
        if scriptcontext.sticky.get(key) is watcher:
            del scriptcontext.sticky[key]

    watcher["stop"] = stop
    scriptcontext.sticky[key] = watcher


def _subscribe(event, handler):
    # spelled out: `+=` on RhinoDoc's static events is how Rhino's Python subscribes to them
    if event == "AddRhinoObject":
        Rhino.RhinoDoc.AddRhinoObject += handler
    elif event == "DeleteRhinoObject":
        Rhino.RhinoDoc.DeleteRhinoObject += handler
    elif event == "UndeleteRhinoObject":
        Rhino.RhinoDoc.UndeleteRhinoObject += handler
    elif event == "ReplaceRhinoObject":
        Rhino.RhinoDoc.ReplaceRhinoObject += handler
    elif event == "ModifyObjectAttributes":
        Rhino.RhinoDoc.ModifyObjectAttributes += handler


def _unsubscribe(event, handler):
    if event == "AddRhinoObject":
        Rhino.RhinoDoc.AddRhinoObject -= handler
    elif event == "DeleteRhinoObject":
        Rhino.RhinoDoc.DeleteRhinoObject -= handler
    elif event == "UndeleteRhinoObject":
        Rhino.RhinoDoc.UndeleteRhinoObject -= handler
    elif event == "ReplaceRhinoObject":
        Rhino.RhinoDoc.ReplaceRhinoObject -= handler
    elif event == "ModifyObjectAttributes":
        Rhino.RhinoDoc.ModifyObjectAttributes -= handler


def warn(component, message):
    component.AddRuntimeMessage(Grasshopper.Kernel.GH_RuntimeMessageLevel.Warning, message)


def fail(component, message):
    component.AddRuntimeMessage(Grasshopper.Kernel.GH_RuntimeMessageLevel.Error, message)


def check_units(component):
    """Warns where the Rhino file is not in millimetres, which the workflow works in."""
    units = Rhino.RhinoDoc.ActiveDoc.ModelUnitSystem
    if units != Rhino.UnitSystem.Millimeters:
        warn(component, "The Rhino file is in {}: the workflow works in millimetres.".format(units))


# --------------------------------------------------------------------------
# to Rhino
# --------------------------------------------------------------------------


def point(values):
    return Rhino.Geometry.Point3d(*[float(value) for value in values])


def vector(values):
    return Rhino.Geometry.Vector3d(*[float(value) for value in values])


def line(start, end):
    return Rhino.Geometry.Line(point(start), point(end))


def cell_box(voxels, cell):
    low, high = voxels.box(cell)
    return Rhino.Geometry.BoundingBox(point(low), point(high)).ToBrep()


def centre(geometry):
    return geometry.GetBoundingBox(True).Center


# --------------------------------------------------------------------------
# from Rhino
# --------------------------------------------------------------------------


def corners(geometry):
    """The lowest and highest corners of the bounding box of a Box, Brep, Extrusion, Mesh or other geometry."""
    if isinstance(geometry, Rhino.Geometry.Box):
        bounds = geometry.BoundingBox
    elif isinstance(geometry, Rhino.Geometry.BoundingBox):
        bounds = geometry
    else:
        bounds = geometry.GetBoundingBox(True)
    return (bounds.Min.X, bounds.Min.Y, bounds.Min.Z), (bounds.Max.X, bounds.Max.Y, bounds.Max.Z)
