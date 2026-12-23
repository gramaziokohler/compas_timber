"""The .hop programs: the toolpaths of a beam lying one way, written for a machine run by HOPS. No window here, see
exporter.py.

`make` puts the toolpaths of a position in order (`in_order`) and makes the program with easyhops' vector milling: the
tool's tip, its direction and the feed at each point. `write` writes it, reads the file back and holds it
against the toolpaths; a program that is not complete is not written. The air run is the same program with each pass so far
back that the tool stays clear of the beam (`off_the_beam`).

The folder's `programs.json` keeps what was written from which plan, so that `state` can tell when a program is out of date.

"""

import hashlib
import json
import math
import os
import re
import sys
import time

import beams
import look
import numpy as np
import plans
import solids

EASYHOPS = os.path.join(look.ROOT, "..", "easyhops", "src")  # a clone beside compas_timber's, where it is not installed
NO_EASYHOPS = "The .hop programs need easyhops with vector milling: clone https://github.com/anjakunic/easyhops, branch feature/vector-milling, beside compas_timber."
SCHEMA = "toolpath_programs/1"
INDEX = "programs.json"
HOP, AIR, EARLIER = "hop", "air", "earlier"
ORDERS = (("Tool by tool, fewest changes", "tool"), ("Joint by joint", "joint"))
CLEAR = 30.0  # how far off the beam the tool stays in an air run [mm]
MAX_TILT = 90.0  # the tool lying level: further than that it is turned back [degrees]
SAME = 0.002  # how well what is read back must fit [mm; degrees]: HOPS programs have three decimals
MAKING = ("milling.py", "plans.py", "solids.py", "programs.py")  # what a program depends on besides the plan


def _easyhops():
    """easyhops, installed or from its clone, loaded when first needed."""
    if os.path.isdir(os.path.join(EASYHOPS, "easyhops")) and EASYHOPS not in sys.path:
        sys.path.insert(0, EASYHOPS)
    try:
        from easyhops import hop_core
        from easyhops.hop_job import HOPSJob
        from easyhops.strategies.frames import FrameToolpathStrategies
        from easyhops.tool_library import MachiningTool
    except ImportError:
        raise ValueError(NO_EASYHOPS)

    return hop_core, HOPSJob, FrameToolpathStrategies, MachiningTool


class Step(object):
    """A toolpath in a program: of which joint, the how manyeth of its plan, and its passes as (points, axes, feeds)."""

    def __init__(self, joint, number, path):
        self.joint, self.number, self.path = joint, number, path
        self.passes = [(run.points, _tidy(run.axes), _feeds(path, run)) for run in path.passes]

    @property
    def tool(self):
        return self.path.tool.number

    @property
    def speed(self):
        return float(self.path.speed)

    @property
    def title(self):
        joint = self.joint.joint
        return "{} {} no. {}".format(joint["id"], joint["role"], self.number) if joint.get("role") else "{} no. {}".format(joint["id"], self.number)


class Program(object):
    """What is to be written for a beam lying one way. `missing` tells why it cannot be written, `notes` what to look at."""

    def __init__(self, name, tag, side, size):
        self.name, self.tag, self.side, self.size = name, tag, side, size
        self.steps, self.missing, self.notes = [], [], []
        self.stamp = None

    @property
    def minutes(self):
        return sum(step.path.minutes for step in self.steps)

    @property
    def tools(self):
        """The tools in the order they are called, see `blocks`."""
        return [tool for tool, _, _ in self.blocks]

    @property
    def blocks(self):
        """[(tool, speed, steps)]: toolpaths one after the other with the same tool at the same speed share a call."""
        found = []
        for step in self.steps:
            if found and found[-1][:2] == (step.tool, step.speed):
                found[-1][2].append(step)
            else:
                found.append((step.tool, step.speed, [step]))
        return found


# ----------------------------------------------------------------------------------------------------------------------
# what goes into a program
# ----------------------------------------------------------------------------------------------------------------------


def _tidy(axes):
    """Directions without the dust of rounding: a tool standing square to the front has the rotation 0, not 360."""
    axes = np.where(np.abs(axes) < 1e-6, 0.0, axes)
    return axes / np.linalg.norm(axes, axis=1)[:, None]


def _feeds(path, run):
    """The feed towards each point of a pass; to the first one, in the air, as fast as the tool travels."""
    return np.concatenate([[float(path.operation["travel"])], path.feeds(run)])


def in_order(joints, order="tool"):
    """The toolpaths of joints as one list: those of a joint stay in their order. "tool": a tool mills all it can before the
    next one is called, "joint": one joint after the other; along the beam either way."""
    left = [
        [Step(joint, number + 1, path) for number, path in enumerate(joint.results) if isinstance(path, plans.Toolpath)]
        for joint in sorted(joints, key=lambda joint: joint.place.at)
    ]
    left = [steps for steps in left if steps]
    if order == "joint":
        return [step for steps in left for step in steps]
    found = []
    while left:
        heads = []
        for steps in left:
            if steps[0].tool not in heads:
                heads.append(steps[0].tool)

        # the tool least often needed again later on, then the one most joints wait for
        def cost(tool):
            again = sum(any(step.tool == tool for step in steps[_same(steps, tool) :]) for steps in left)
            return again, -sum(steps[0].tool == tool for steps in left), heads.index(tool)

        tool = min(heads, key=cost)
        for steps in left:
            count = _same(steps, tool)
            found += steps[:count]
            del steps[:count]
        left = [steps for steps in left if steps]
    return found


def _same(steps, tool):
    """How many of the next toolpaths use this tool."""
    return next((number for number, step in enumerate(steps) if step.tool != tool), len(steps))


def shares(entry, shape):
    """The joints milled in each position of a beam: each one the first time it is open upwards."""
    done, found = set(), []
    for side in beams.positions(entry, shape):
        now = [index for index, joint in enumerate(entry["joints"]) if side in joint["open"] and index not in done]
        done.update(now)
        found.append((side, now))
    return found


def listed(data):
    """All programs of the beams sent: (name, tag, side, its joints)."""
    found = []
    for tag, entry in data["beams"].items():
        lies = shares(entry, data["shapes"][entry["shape"]])
        found += [(name, tag, side, joints) for name, (side, joints) in zip(beams.programs(tag, [side for side, _ in lies]), lies)]
    return found


def make(planning, name, tag, side, indices, order="tool"):
    """The :class:`Program` of a beam with a side up. Slow the first time: not for the window's own thread."""
    data = planning.data
    entry = data["beams"][tag]
    shape, lying = data["shapes"][entry["shape"]], planning.lying(tag, side)
    program = Program(name, tag, side, lying.blank)
    program.missing += ["the beam is not cut as designed: {}".format(text) for text in shape["problems"]]
    joints = []
    for index in indices:
        joint = planning.joint(tag, side, index)
        joints.append(joint)
        text = joint.joint["id"]
        problems = ["{}, toolpath {}: {}".format(text, number + 1, result) for number, result in enumerate(joint.results) if isinstance(result, str)]
        program.missing += problems
        if not joint.paths and not problems:
            program.notes.append("{} has no toolpaths: it is not milled".format(text))
        elif None in joint.results:
            off = [str(number + 1) for number, result in enumerate(joint.results) if result is None]
            program.notes.append("{}: toolpath {} switched off".format(text, ", ".join(off)))
    if not any(joint.paths for joint in joints) and not program.missing:
        program.missing.append("there is nothing to mill")
    found = set(index for _, taken in shares(entry, shape) for index in taken)
    left = [joint["id"] for index, joint in enumerate(entry["joints"]) if index not in found]
    if left:
        program.notes.append("in no program of this beam, as open to its end only: {}".format(", ".join(left)))
    loose = sum(cut["joint"] is None for cut in shape["cuts"])
    if loose:
        program.notes.append("in no program of this beam: {} BTLx cut{} of its own, not of a joint".format(loose, "" if loose == 1 else "s"))
    if lying.blank[0] > beams.LONGEST:
        program.notes.append("longer than the machine takes ({:g} mm)".format(beams.LONGEST))
    program.steps = in_order(joints, order)
    for step in program.steps:
        program.notes += ["{}, tool {}: {}".format(step.title, step.tool, note) for note in step.path.notes]
        if _into_full_wood(step):
            program.notes.append("{}, tool {}: the dovetail cutter goes into the full wood, no other tool has cleared it before".format(step.title, step.tool))
        program.notes += _into_the_rest(step, lying)
    program.notes += _under(program)
    program.stamp = stamp(planning, tag, side, indices, [joint.operations for joint in joints], order)
    if planning.data is not data:
        program.missing.append("the beams were sent again meanwhile")
    return program


def _into_full_wood(step):
    """Whether a dovetail cutter comes before its joint has been cleared there."""
    before = step.joint.paths[: next(number for number, path in enumerate(step.joint.paths) if path is step.path)]
    return step.path.tool.dovetail and plans.into_full_wood(step.path.operation, [(path.tool, path.operation) for path in before])


def _into_the_rest(step, lying):
    """Whether a toolpath cuts into the finished beam further along than its own joint, which its own check cannot see."""
    place, tool, blank = step.joint.place, step.path.tool, np.asarray(lying.blank)
    if not hasattr(lying, "whole"):
        lying.whole = solids.Solid(lying.shape)
    points, axes = [np.concatenate(parts) for parts in zip(*[(points[1:-1], axes[1:-1]) for points, axes, _ in step.passes])]
    x = np.cross(axes, [1.0, 0.0, 0.0])
    short = np.linalg.norm(x, axis=1) < 0.1
    x[short] = np.cross(axes[short], [0.0, 1.0, 0.0])
    x /= np.linalg.norm(x, axis=1)[:, None]
    y = np.cross(axes, x)
    for height, radius in plans._rings(points, axes, tool, blank):
        # a little smaller than the tool, which may touch the part; a ball has no edge at its tip
        radius = np.maximum(radius - 0.3 if not tool.ball else np.sqrt(np.maximum(tool.radius**2 - np.maximum(tool.radius - height, 0.0) ** 2, 0.0)) - 0.3, 0.0)
        for turn in np.arange(12) * math.pi / 6.0:
            rim = points + axes * (height + 0.3) + (x * math.cos(turn) + y * math.sin(turn)) * radius
            far = ((rim > 0.0) & (rim < blank)).all(axis=1) & ((rim[:, 0] < place.low) | (rim[:, 0] > place.high))
            if far.any() and lying.whole.inside(rim[far]).any():
                return ["{}, tool {}: cuts into the beam away from its joint, near x {:.0f}".format(step.title, tool.number, rim[far][lying.whole.inside(rim[far])][0][0])]
    return []


def _under(program):
    """How far tools go under the beam, and where: nothing that holds it may be there."""
    spots = []
    for step in program.steps:
        for points, axes, _ in step.passes:
            low = _reach(points[1:-1], axes[1:-1], step.path.tool, np.array([0.0, 0.0, 1.0]))
            under = low < -0.5
            if under.any():
                wide = step.path.tool.widest / 2.0
                spots.append((points[1:-1][under, 0].min() - wide, points[1:-1][under, 0].max() + wide, low.min()))
    ranges = []
    for start, end, low in sorted(spots):
        if ranges and start <= ranges[-1][1]:
            ranges[-1] = [ranges[-1][0], max(end, ranges[-1][1]), min(low, ranges[-1][2])]
        else:
            ranges.append([start, end, low])
    if not ranges:
        return []
    return [
        "keep clear under the beam: x {}".format(
            ", ".join("{:.0f} to {:.0f} ({:.0f} mm deep)".format(math.floor(start), math.ceil(end), math.ceil(-low)) for start, end, low in ranges)
        )
    ]


def _reach(points, axes, tool, way):
    """How far along a direction the tool stays at each point at least: its lowest part, all the way up its cutting length."""
    lean = np.sqrt(np.clip(1.0 - axes.dot(way) ** 2, 0.0, 1.0))
    return points.dot(way) + np.min([height * axes.dot(way) - radius * lean for height, radius in tool.profile], axis=0)


def off_the_beam(points, axes, tool, size):
    """How far a pass is moved for the air run, a vector: back to the side its tool comes from, until all of the tool stays
    CLEAR of the beam."""
    sides = np.array([[0.0, 0.0, 1.0], [0.0, -1.0, 0.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    way = sides[int((sides.dot(axes.T)).min(axis=1).argmax())]
    face = max(0.0, float(way.dot(size)))
    return way * max(0.0, face + CLEAR - _reach(points, axes, tool, way).min())


# ----------------------------------------------------------------------------------------------------------------------
# writing
# ----------------------------------------------------------------------------------------------------------------------


def _plain(text):
    """For a comment of the program, which HOPS reads as plain ASCII, on one line."""
    return re.sub(r"[^ -~]+", " ", text.replace("Ø", "D").replace("°", " deg")).replace(";", ",")


def _frames(points, axes):
    from compas.geometry import Frame

    found = []
    for point, axis in zip(points.tolist(), axes):
        x = np.cross(axis, [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0])
        found.append(Frame(point, x.tolist(), np.cross(axis, x).tolist()))
    return found


def job_of(program, air=False):
    """easyhops' HOPSJob of a program, the frames of its passes, and what planes were turned back to MAX_TILT."""
    hop_core, HOPSJob, strategies, MachiningTool = _easyhops()
    name, machinings, passes, turned = program.name + ("_air" if air else ""), [], [], []
    for tool, speed, steps in program.blocks:
        frames, feeds, texts = [], [], []
        for step in steps:
            texts.append("; {}: {} pass(es)".format(_plain(step.title), len(step.passes)))
            for points, axes, speeds in step.passes:
                by = off_the_beam(points[1:-1], axes[1:-1], step.path.tool, program.size) if air else 0.0
                frames.append(_frames(points + by, axes))
                feeds.append([round(float(feed), 3) for feed in speeds])
        frames, changes = strategies.limit_tilt(frames, MAX_TILT)
        turned += [tilt - MAX_TILT for _, _, tilt in changes]
        comment = "{}: tool {}, {:g} rpm, {} pass(es){}".format(name, tool, speed, len(frames), ", AIR RUN" if air else "")
        machining = strategies.vector_milling(frames, MachiningTool(position=tool, motor_speed=speed), feedrates=feeds, max_tilt=MAX_TILT, comment=comment)[0]
        machining.comments[2:2] = texts
        machinings.append(machining)
        passes += frames
    header = hop_core.hop_header(name, info="easyhops vector milling from the Toolpath Planner" + (", AIR RUN" if air else ""))
    size = [round(float(value), 3) for value in program.size]
    job = HOPSJob(hop_core.VarsDefinition(dx=size[0], dy=size[1], dz=size[2]), hop_core.FinishedPart(), hop_core.ParkPosition(), machinings, header=header)
    return job, passes, turned


def check(text, program, passes, air=False):
    """Holds the text of a program against its toolpaths: (what is wrong with it, what to look at on the machine)."""
    _, HOPSJob, strategies, _ = _easyhops()
    job = HOPSJob.from_hop_string(text)
    wrong, notes = [], []
    report = strategies.check(job, passes)
    if report["max_position_error"] > SAME or report["max_axis_error_deg"] > SAME:
        wrong.append("the points read back are {:.3f} mm and {:.3f} degrees off".format(report["max_position_error"], report["max_axis_error_deg"]))
    if report["points"] != sum(len(frames) for frames in passes):
        wrong.append("{} points read back, not {}".format(report["points"], sum(len(frames) for frames in passes)))
    calls = [(machining.tool.position, machining.tool.motor_speed) for machining in job.machinings]
    if [(int(tool), float(speed)) for tool, speed in calls] != [(tool, speed) for tool, speed, _ in program.blocks]:
        wrong.append("the tools or their speeds read back are not the ones planned")
    size = [float(getattr(job.vars, name)) for name in ("dx", "dy", "dz")]
    if max(abs(a - b) for a, b in zip(size, program.size)) > SAME:
        wrong.append("the size of the beam read back is not the one planned")
    feeds = [feed for step in program.steps for _, _, values in step.passes for feed in values]
    back = [float(move.feedrate) for machining in job.machinings for operation in machining.operations for move in operation.moves]
    if len(feeds) != len(back) or max(abs(a - b) for a, b in zip(feeds, back)) > 0.01:
        wrong.append("the feeds read back are not the ones planned")
    jumps = sum("rotation DW jumps" in warning for warning in report["warnings"])
    if jumps:
        notes.append(
            "the head's rotation goes over 0/360 degrees {} time{}: look in the HOPS simulation that it does not turn the long way round".format(jumps, "" if jumps == 1 else "s")
        )
    notes += [warning for warning in report["warnings"] if "rotation DW jumps" not in warning]
    if air and not wrong:
        low = min(_gap(frames, tool, program.size) for frames, tool in zip(passes, (step.path.tool for step in program.steps for _ in step.passes)))
        if low < CLEAR - 0.01:
            wrong.append("the tool comes as near as {:.1f} mm to the beam".format(low))
    return wrong, notes


def _gap(frames, tool, size):
    """How far a tool stays off the box of the beam over a pass: along the side it is off by most."""
    points = np.array([list(frame.point) for frame in frames])
    axes = np.array([list(frame.zaxis) for frame in frames])
    best = -np.inf
    for way in np.vstack([np.eye(3), -np.eye(3)]):
        if (axes.dot(way) > -1e-6).all():
            best = max(best, float(_reach(points, axes, tool, way).min() - max(0.0, float(way.dot(size)))))
    return best


def paths(folder, name, air=True):
    """The files of a program: its own, and the one of its air run."""
    return [os.path.join(folder, name + ".hop")] + ([os.path.join(folder, AIR, name + "_air.hop")] if air else [])


def write(program, folder, air=True, before=None):
    """Writes a program and its air run, and reads both back from the disk. Gives the files; raises ValueError if the
    program cannot be written, and leaves nothing half done. A file there that is not as the planner left it (`before`, its
    `record`) is somebody's own: it is moved to the folder "earlier"."""
    if program.missing:
        raise ValueError("; ".join(program.missing))
    files, news = [], []
    try:
        for flying, path in enumerate(paths(folder, program.name, air)):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            job, passes, turned = job_of(program, flying)
            news.append(path + ".new")
            job.to_hop_file(path + ".new")
            with open(path + ".new", encoding="utf-8") as stream:
                wrong, notes = check(stream.read(), program, passes, flying)
            if wrong:
                raise ValueError("{}: {}".format(os.path.basename(path), "; ".join(wrong)))
            if not flying:
                program.notes += notes
                if turned and max(turned) > 0.01:
                    program.notes.append("{} planes leaned up to {:.2f} degrees further than level: turned back".format(len(turned), max(turned)))
            files.append(path)
        for path in files:
            if os.path.isfile(path) and (before or {}).get("digests", {}).get(path) != _digest(path):
                _put(path)
            plans.replace(path + ".new", path)
    finally:
        for path in news:
            if os.path.isfile(path):
                os.remove(path)
    return files


def _put(path):
    """Moves a file to the folder "earlier" beside it, under a name that is still free there."""
    folder, (name, ending) = os.path.join(os.path.dirname(path), EARLIER), os.path.splitext(os.path.basename(path))
    os.makedirs(folder, exist_ok=True)
    there, number = os.path.join(folder, name + ending), 1
    while os.path.exists(there):
        number += 1
        there = os.path.join(folder, "{} ({}){}".format(name, number, ending))
    plans.replace(path, there)


def _digest(path):
    with open(path, "rb") as stream:
        return hashlib.sha1(stream.read()).hexdigest()


# ----------------------------------------------------------------------------------------------------------------------
# what has been written
# ----------------------------------------------------------------------------------------------------------------------


def _code():
    here = os.path.dirname(os.path.abspath(__file__))
    found = hashlib.sha1()
    for name in MAKING:
        with open(os.path.join(here, name), "rb") as stream:
            found.update(stream.read().replace(b"\r\n", b"\n"))
    return found.hexdigest()


CODE = _code()


def stamp(planning, tag, side, indices, plan, order):
    """What a program is made from, as a short text: another one means that it is out of date. `plan` has the operations of
    each joint."""
    entry = planning.data["beams"][tag]
    numbers = sorted(set(operation["tool"] for operations in plan if operations for operation in operations))
    used = [str(planning.tools[number].profile) + str(planning.tools[number].feed) + str(planning.tools[number].speed) for number in numbers if number in planning.tools]
    text = json.dumps([CODE, entry["shape"], [entry["joints"][index]["at"] for index in indices], side, plan, used, order], sort_keys=True)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def nothing():
    return {"schema": SCHEMA, "settings": {"folder": None, "order": "tool", "air": True}, "programs": {}}


def read(folder):
    """programs.json of the planner's folder: the `settings` (folder, order, air) and what was written, by name."""
    found = nothing()
    path = os.path.join(folder, INDEX)
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
        if data.get("schema") != SCHEMA:
            raise ValueError("{} holds {}, not {}".format(path, data.get("schema") or "no schema", SCHEMA))
        found["settings"].update(data.get("settings", {}))
        found["programs"] = data.get("programs", {})
    return found


def save(folder, index):
    path = os.path.join(folder, INDEX)
    with open(path + ".new", "w", encoding="utf-8", newline="\n") as stream:
        json.dump(index, stream, indent=1)
    plans.replace(path + ".new", path)


def output(folder, index):
    """The folder the programs go to: `hop` beside beams.json, if no other one was chosen."""
    return index["settings"]["folder"] or os.path.join(folder, HOP)


def record(program, files):
    """What programs.json keeps of a program written."""
    return {
        "beam": program.tag,
        "side": program.side,
        "stamp": program.stamp,
        "written": time.strftime("%Y-%m-%d %H:%M:%S"),
        "files": files,
        "digests": dict((path, _digest(path)) for path in files),
        "minutes": round(program.minutes, 2),
        "toolpaths": len(program.steps),
        "tools": program.tools,
        "notes": program.notes,
    }


def state(record, now, files):
    """How the `files` wanted of a program are: "new" (not written yet), "gone" (written, but not there any more), "old"
    (made from another plan) or "written"."""
    if record is None or not set(files) <= set(record["files"]):
        return "new"
    if not all(os.path.isfile(path) for path in files):
        return "gone"
    return "written" if record["stamp"] == now else "old"


def put_away(index, names):
    """Moves programs written before which no beam has any more to the folder "earlier", so that nobody mills them. Gives
    their names."""
    moved = []
    for name in [name for name in index["programs"] if name not in names]:
        for path in index["programs"].pop(name)["files"]:
            if os.path.isfile(path):
                _put(path)
        moved.append(name)
    return moved
