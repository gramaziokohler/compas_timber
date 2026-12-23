"""Grasshopper: sends the finished beams to the toolpath planner and opens it (workflow/planner), as
gh_designer opens the joint designer.

`<folder>/beams.json` holds the beams by tag, their joints and, for each distinct shape of beam, its BTLx processings as
COMPAS Timber writes them; `<folder>/beams/<shape>.stp` its cut Brep, in the beam's own coordinates (x along the
centerline from its start). Beams cut alike share a shape::

    {
        "schema": "toolpath_beams/1",
        "sent": "2027-01-15 16:00:00",
        "design": "<digest>",
        "source": "timber_grid.gh",
        "beams": [
            {
                "tag": "X01",
                "category": "X",
                "shape": "0f3a...",
                "frame": [point, xaxis, yaxis],
                "joints": [{"id": "C01-X01", "type": "X-Rotational Lap", "role": "male", "with": "C01", "at": 950.0, "open": [3]}],
            }
        ],
        "shapes": {
            "0f3a...": {
                "length": 4200.0,
                "width": 100.0,
                "height": 100.0,
                "extension": [0.0, 0.0],
                "cuts": [{"joint": 0, "processing": {"dtype": ..., "data": ...}}],
                "problems": [],
            }
        },
    }

`at` is a joint's distance from the start of the blank, `open` the reference sides (1 to 6) its cuts are open to: the beam
lies with one of the four long ones up to be milled there; a cut's `joint` is the place of its joint among the beam's (None:
a feature of the beam's own).

"""

import hashlib
import json
import os
import re
import time

import gh_common
import gh_designer
import gh_launch
from timber_grids import exchange

from compas_timber.elements import Beam

SCHEMA = "toolpath_beams/1"
BEAMS, SHAPES = "beams.json", "beams"  # the file, and the folder of the Breps
PLANNER_PID, PLANNER_LOG = "planner.pid", "planner.log"
PLANNER = os.path.join(gh_launch.WORKFLOW, "planner", "planner.py")
TYPE_NAMES = dict((joint_type, name) for name, joint_type in gh_designer.JOINT_TYPES.items())


# --------------------------------------------------------------------------
# the beams as data
# --------------------------------------------------------------------------


def plain(value):
    """A value of a processing as JSON takes it, COMPAS's objects as COMPAS writes them, but without their guids, which
    differ between beams cut alike."""
    if isinstance(value, float):
        return round(value, 6) + 0.0
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, dict):
        return dict((str(name), plain(item)) for name, item in value.items())
    if hasattr(value, "unproxified"):
        value = value.unproxified()
    if hasattr(value, "__data__") and hasattr(value, "__dtype__"):
        return {"dtype": value.__dtype__, "data": plain(value.__data__)}
    if hasattr(value, "item"):  # a number of numpy's
        return plain(value.item())
    return value


def _digest(value):
    """What tells one shape from another: to 0.0001, so that beams cut alike in different places are the same."""

    def coarse(item):
        if isinstance(item, float):
            return round(item, 4) + 0.0
        if isinstance(item, list):
            return [coarse(one) for one in item]
        if isinstance(item, dict):
            return dict((name, coarse(one)) for name, one in item.items())
        return item

    return hashlib.sha1(json.dumps(coarse(value), sort_keys=True).encode("utf-8")).hexdigest()[:12]


def _open(joint, beam, role, made):
    """The reference sides of a beam which a joint's cuts are open to: a lap's own side, 5 or 6 for a cut into an end. The
    contours of a rotational lap's female beam are written on the sides they go through, beside that."""
    if role == "female" and getattr(joint, "female_lap_side_index", None) is not None:
        sides = [joint.female_lap_side_index]
    else:
        features = [feature for feature in beam.features if id(feature) in made]
        floors = [feature for feature in features if feature.PROCESSING_NAME in ("Pocket", "Lap")]  # they have a floor
        sides = [feature.ref_side_index for feature in floors or features]
    return sorted(set(int(side) + 1 for side in sides if side is not None))


def _joints(model):
    """The joints of each beam (by id), from the start of its blank, with the ids of the processings they cut."""
    found = {}
    for joint in model.joints:
        elements = list(joint.elements)
        if len(elements) != 2:
            continue
        joint_type = TYPE_NAMES.get(type(joint), type(joint).__name__)
        made = set(id(feature) for feature in getattr(joint, "features", None) or [])
        for beam, other, role in ((elements[0], elements[1], "male"), (elements[1], elements[0], "female")):
            if not isinstance(beam, Beam):
                continue
            start = beam._resolve_blank_extensions()[0]
            along = (joint.location - beam.frame.point).dot(beam.frame.xaxis) + start
            entry = {"id": "{}-{}".format(elements[1].name, elements[0].name), "type": joint_type, "role": role, "with": other.name, "at": round(along, 3) + 0.0}
            entry["open"] = _open(joint, beam, role, made)
            found.setdefault(id(beam), []).append((entry, made))
    for entries in found.values():
        entries.sort(key=lambda pair: (pair[0]["at"], pair[0]["role"], pair[0]["id"]))
    return found


def pack(model):
    """The beams of a model as beams.json holds them, without `sent` and `source`, and the cut geometry of each shape,
    in its beam's own coordinates (None: not cut)."""
    joints, beams, shapes, geometry = _joints(model), [], {}, {}
    for beam in model.beams:
        entries = joints.get(id(beam), [])
        cuts = []
        for feature in beam.features:
            index = next((index for index, (_, made) in enumerate(entries) if id(feature) in made), None)
            cuts.append({"joint": index, "processing": plain(feature)})
        cuts.sort(key=lambda cut: len(entries) if cut["joint"] is None else cut["joint"])  # from the beam's start, those of a joint as they come
        shape = {
            "length": plain(float(beam.length)),
            "width": plain(float(beam.width)),
            "height": plain(float(beam.height)),
            "extension": [plain(float(value)) for value in beam._resolve_blank_extensions()],
            "cuts": cuts,
        }
        parts = [[entry["type"], entry["role"], entry["at"], entry["open"]] for entry, _ in entries]
        key = _digest([shape, parts])
        if key not in shapes:
            shape["problems"] = [str(getattr(error, "message", None) or error) for error in getattr(beam, "debug_info", None) or []]
            shapes[key], geometry[key] = shape, getattr(beam, "_elementgeometry", None)
        frame = beam.frame
        beams.append(
            {
                "tag": beam.name,
                "category": beam.attributes.get("category"),
                "shape": key,
                "frame": [plain(list(vector)) for vector in (frame.point, frame.xaxis, frame.yaxis)],
                "joints": [entry for entry, _ in entries],
            }
        )
    data = {"schema": SCHEMA, "beams": beams, "shapes": shapes}
    data["design"] = _digest([[beam["tag"], beam["shape"], [joint["id"] for joint in beam["joints"]]] for beam in beams])
    return data, geometry


# --------------------------------------------------------------------------
# to files
# --------------------------------------------------------------------------


class StepWriter(object):
    """Writes Breps to STEP files, in millimetres, from a Rhino document of its own, never the open one."""

    def __init__(self):
        import Rhino

        self.document = Rhino.RhinoDoc.CreateHeadless(None)
        self.document.ModelUnitSystem = Rhino.UnitSystem.Millimeters
        self.document.ModelAbsoluteTolerance = 0.001
        self.options = Rhino.FileIO.FileStpWriteOptions()

    def write(self, brep, path):
        import Rhino

        added = self.document.Objects.AddBrep(getattr(brep, "native_brep", brep))
        try:
            if not Rhino.FileIO.FileStp.Write(path, self.document, self.options):
                raise IOError("Rhino could not write {}".format(path))
        finally:
            self.document.Objects.Delete(added, True)

    def close(self):
        self.document.Dispose()


def send(folder, data, geometry, source=None, writer=StepWriter):
    """Writes the beams for the planner: the Breps first, only those not there yet, then beams.json, which the planner
    watches. Returns how many Breps it wrote."""
    shapes = os.path.join(folder, SHAPES)
    if not os.path.isdir(shapes):
        os.makedirs(shapes)
    there = set(name[:-4] for name in os.listdir(shapes) if re.match(r"^[0-9a-f]{12}\.stp$", name))
    new = [key for key in geometry if key not in there]
    if new:
        steps = writer()
        try:
            for key in new:
                path = os.path.join(shapes, key + ".stp")
                half = os.path.join(shapes, key + ".writing.stp")
                steps.write(geometry[key], half)
                exchange.replace(half, path)
        finally:
            steps.close()
    data = dict(data, sent=time.strftime("%Y-%m-%d %H:%M:%S"), source=source)
    exchange.write_text(os.path.join(folder, BEAMS), json.dumps(data, separators=(",", ":")))
    for key in there.difference(geometry):  # of a design sent before
        try:
            os.remove(os.path.join(shapes, key + ".stp"))
        except OSError:
            pass  # being read, or synced: harmless, and gone with the next one sent
    return len(new)


def _sent(folder):
    """What beams.json says of the design sent last: its digest, when, and how many beams."""
    path = os.path.join(folder, BEAMS)
    stamp = gh_common.file_stamp(path)
    if stamp is None:
        return None
    key = "timber_grids:sent:" + path
    known = gh_common.sticky().get(key)
    if known is None or known["stamp"] != stamp:
        try:
            with open(path, encoding="utf-8") as stream:
                data = json.load(stream)
            known = {"stamp": stamp, "design": data["design"], "sent": data["sent"], "count": len(data["beams"])}
        except (OSError, ValueError, KeyError):
            return None
        gh_common.sticky()[key] = known
    return known


# --------------------------------------------------------------------------
# the component
# --------------------------------------------------------------------------


def _packed(component, model):
    """The model's beams as data, once per model: each solution of the Model component makes a new one."""
    key = "timber_grids:packed:{}".format(component.InstanceGuid)
    known = gh_common.sticky().get(key)
    if known is None or known[0] is not model:
        known = (model,) + pack(model)
        gh_common.sticky()[key] = known
    return known[1], known[2]


def launcher(component, model=None, folder=None, pressed=None):
    """Sends the model's beams to the toolpath planner, and opens it, when the button is pressed. Returns the report."""
    folder = gh_common.project_folder(component, folder)
    if folder is None:
        component.Message = "no folder"
        return "Save the Grasshopper file first, or give the project folder."
    root, python = gh_launch.COMPAS_TIMBER, gh_launch.python()
    if python is None:
        gh_common.fail(component, gh_launch.MISSING)
        return gh_launch.MISSING
    pid_path, log = os.path.join(folder, PLANNER_PID), os.path.join(folder, PLANNER_LOG)
    key = "timber_grids:planner:{}".format(component.InstanceGuid)
    was, pressed = gh_common.sticky().get(key, False), bool(pressed)
    gh_common.sticky()[key] = pressed
    model = getattr(model, "Value", model)
    lines, data, geometry = [], None, {}
    if model is not None and list(model.beams):
        data, geometry = _packed(component, model)
    if pressed and not was:
        problem = _unready(data, geometry)
        if problem:
            gh_common.warn(component, problem)
            component.Message = "not sent"
            return problem
        started = time.time()
        document = component.OnPingDocument()
        source = os.path.basename(document.FilePath) if document is not None and document.FilePath else None
        open_already = gh_launch.read_pid(pid_path)
        _let_forward()
        written = send(folder, data, geometry, source)
        lines.append("Sent in {:.1f} s: {} new Breps, the others were there.".format(time.time() - started, written))
        if open_already is None:
            running = {"pid": gh_launch.spawn([python, "-X", "faulthandler", PLANNER, folder, "--return-to", str(os.getpid())], root, log)}
            gh_launch.write_pid(pid_path, running)
            lines.append("The planner is opening; it takes some seconds.")
    running = gh_launch.read_pid(pid_path)
    sent = _sent(folder)
    stale = sent is not None and data is not None and sent["design"] != data["design"]
    if sent is None:
        lines.append("Nothing sent yet: press plan toolpaths once the design is final.")
    else:
        lines.append("{} beams sent on {}.".format(sent["count"], sent["sent"]))
    if stale:
        lines.append("The design has changed since: press plan toolpaths to send it again.")
    if data is not None:
        lines.append("Now: {} beams, {} different.".format(len(data["beams"]), len(data["shapes"])))
        problems = [beam["tag"] for beam in data["beams"] if data["shapes"][beam["shape"]]["problems"]]
        if problems:
            gh_common.warn(component, "Not cut as designed: {}. See the Model's DebugInfo.".format(", ".join(problems)))
    if running is not None:
        lines.append("The toolpath planner is open: pick a beam by its tag there.")
    else:
        said = gh_launch.tail(log, 12)
        if any("Traceback" in line or "Error" in line for line in said):
            lines += ["The planner stopped with:"] + ["  " + line for line in said[-6:]]
    gh_common.follow(component, [pid_path], check=lambda: gh_launch.read_pid(pid_path) is not None)
    component.Message = "design changed" if stale else ("open" if running is not None else "closed")
    return "\n".join(lines)


def _unready(data, geometry):
    """Why the beams cannot be sent, if so."""
    if data is None:
        return "No beams to send: connect the Model component's Model."
    if any(brep is None for brep in geometry.values()):
        return "The beams are not cut: set the Model's CreateGeometry to True, then press again."
    tags = [beam["tag"] for beam in data["beams"]]
    twice = sorted(set(str(tag) for tag in tags if tags.count(tag) > 1 or not tag))
    if twice:
        return "Beams need a tag of their own: {}. Connect the Joints component's Elements to the Model.".format(", ".join(twice))
    return None


def _let_forward():
    """Lets the planner's window, if it is open, come to the front when it finds the new beams: Windows only lets the
    program in front hand this on."""
    try:
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except Exception:
        pass
