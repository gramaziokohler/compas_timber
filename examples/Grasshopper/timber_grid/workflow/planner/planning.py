"""The plans of the beams sent: which operations a joint has, and their toolpaths, worked out once for joints that are
alike. No window here, see planner.py and dock.py.

A plan belongs to a kind of joint and its role ("X-Rotational Lap, female"), and holds for all of them; a single joint of a
beam can have one of its own. A kind without a plan yet starts with `plans.starting`.

"""

import copy
import json

import numpy as np
import plans
import tools
from milling import MillingError


class Joint(object):
    """A joint of a beam with one side up, planned: its place, its operations and what each came to."""

    def __init__(self, tag, side, index, joint, place, turn, operations, own):
        self.tag, self.side, self.index, self.joint = tag, side, index, joint
        self.place, self.turn, self.operations, self.own = place, turn, operations, own
        self.results = []  # per operation a plans.Toolpath, a text why there is none, or None if it is switched off

    @property
    def paths(self):
        return [result for result in self.results if isinstance(result, plans.Toolpath)]

    @property
    def minutes(self):
        return sum(path.minutes for path in self.paths)


def kind_of(joint):
    return "{}, {}".format(joint["type"], joint["role"]) if joint.get("role") else joint["type"]


def own_key(tag, joint):
    return "{}/{}".format(joint["id"], tag)


class Planning(object):
    def __init__(self, folder):
        self.folder = folder
        self.tools = tools.read(tools.find(folder))
        self.plans = plans.read(folder)
        self.data = None
        self.past, self.future = [], []  # the plans before the last changes, and those taken back, as text
        self._kept = json.dumps(self.plans)
        self.unsaved, self.on_unsaved = False, lambda: None  # told when toolpaths.json is locked: see `write`
        self._lying, self._done = {}, {}

    def take(self, data):
        """The beams sent, see beams.read."""
        self.data = data
        self._lying = {}

    def count(self, kind):
        """How many cuts there are of a kind of joint, in all beams."""
        return sum(kind_of(joint) == kind for beam in self.data["beams"].values() for joint in beam["joints"])

    # -- plans

    def has_own(self, tag, joint):
        return own_key(tag, joint) in self.plans["joints"]

    def set_operations(self, tag, joint, operations):
        """Changes the plan of a joint, that is of all of its kind if it has none of its own, and saves it."""
        if self.has_own(tag, joint):
            self.plans["joints"][own_key(tag, joint)] = operations
        else:
            self.plans["kinds"][kind_of(joint)] = operations
        self.save()

    def set_own(self, tag, joint, own, operations=None):
        """Gives a joint a plan of its own, to start with the one it has, or takes it away again."""
        key = own_key(tag, joint)
        if own:
            self.plans["joints"][key] = copy.deepcopy(operations)
        else:
            self.plans["joints"].pop(key, None)
        self.save()

    def _order(self, tag, joint):
        """Where a joint's plan is kept, and its tools in their order."""
        operations = self.operations(tag, joint) or []
        return own_key(tag, joint) if self.has_own(tag, joint) else kind_of(joint), [operation.get("tool") for operation in operations if operation.get("active", True)]

    def keep_order(self, tag, joint):
        """The order of a joint's plan is meant as it is: no other one is suggested until its tools change."""
        key, order = self._order(tag, joint)
        self.plans.setdefault("kept", {})[key] = order
        self.save()

    def keeps_order(self, tag, joint):
        key, order = self._order(tag, joint)
        return self.plans.get("kept", {}).get(key) == order

    def forget(self, tag, joint):
        """Goes back to the starting plan."""
        if self.has_own(tag, joint):
            self.plans["joints"].pop(own_key(tag, joint))
        else:
            self.plans["kinds"].pop(kind_of(joint), None)
        self.save()

    def save(self):
        now = json.dumps(self.plans)
        if now != self._kept:
            self.past, self.future = (self.past + [self._kept])[-100:], []
            self._kept = now
        self.write()

    def write(self, waits=(0.02, 0.05)):
        """Writes toolpaths.json. If it is locked the plans hold all the same, and it has to be written again soon."""
        try:
            plans.write(self.folder, self.plans, waits)
            self.unsaved = False
        except OSError:
            self.unsaved = True
            self.on_unsaved()

    def undo(self):
        return self._go(self.past, self.future)

    def redo(self):
        return self._go(self.future, self.past)

    def _go(self, here, there):
        """Takes the plans as they were from one pile, and puts those of now on the other; False if there are none."""
        if not here:
            return False
        there.append(self._kept)
        self._kept = here.pop()
        self.plans = json.loads(self._kept)
        self.write()
        return True

    def operations(self, tag, joint):
        """The plan of a joint, its own or its kind's; None if there is none yet."""
        return self.plans["joints"].get(own_key(tag, joint)) if self.has_own(tag, joint) else self.plans["kinds"].get(kind_of(joint))

    # -- toolpaths

    def lying(self, tag, side):
        entry = self.data["beams"][tag]
        key = (entry["shape"], side)
        if key not in self._lying:
            self._lying[key] = plans.Lying(self.folder, self.data, entry, side)
        return self._lying[key]

    def open(self, tag, side):
        """The joints of a beam that can be milled with a side up."""
        return [index for index, joint in enumerate(self.data["beams"][tag]["joints"]) if side in joint["open"]]

    def joint(self, tag, side, index):
        """A joint with its toolpaths. Slow the first time: not for the window's own thread."""
        joint = self.data["beams"][tag]["joints"][index]
        place = self.lying(tag, side).place(index)
        own = self.has_own(tag, joint)
        plan = self.operations(tag, joint)
        if plan is None:
            plan = plans.starting(place, joint["role"])  # not saved before it is changed: it does not count as one
            plan = self.plans["kinds"].setdefault(kind_of(joint), plan)
            self._kept = json.dumps(self.plans)
        operations = list(plan)
        planned = Joint(tag, side, index, joint, place, place.turn(operations), operations, own)
        where = self._where(place)
        for operation in operations:
            planned.results.append(self._result(operation, planned, where) if operation.get("active", True) else None)
        return planned

    def cuts(self, tag, side, index):
        """What each BTLx cut of a joint takes out (`plans.Cut`). Slow the first time."""
        return self.lying(tag, side).place(index).cuts

    def by_btlx(self, tag, side, index):
        """The operations that follow the BTLx processings of a joint."""
        place = self.lying(tag, side).place(index)
        return [plans.complete(operation) for operation in plans.from_btlx(place)]

    def _result(self, operation, planned, where):
        """The toolpath of an operation, from an earlier joint which is alike if there is one, moved along the beam."""
        key = (json.dumps(operation, sort_keys=True), where, planned.turn)
        if key not in self._done:
            try:
                self._done[key] = (planned.place.at, plans.work_out(operation, planned.place, self.tools, planned.turn))
            except MillingError as error:
                self._done[key] = (planned.place.at, str(error))
            except Exception as error:  # e.g. a boolean of OCC that failed: the other toolpaths are shown
                self._done[key] = (planned.place.at, "{}: {}".format(type(error).__name__, error))
        at, result = self._done[key]
        return result if isinstance(result, str) or at == planned.place.at else result.moved(planned.place.at - at)

    @staticmethod
    def _where(place):
        """What tells places apart: the faces around the joint, and what else is near it."""
        near = [round(other - place.at, 1) for other in place.others if abs(other - place.at) < 1.6 * plans.AROUND]  # a cut reaches further than its middle
        ends = [round(min(distance, 1.6 * plans.AROUND), 1) for distance in (place.at, place.blank[0] - place.at)]
        faces = sorted((tuple(np.round(key["at"], 1) + 0.0), round(key["area"]), tuple(np.round(key["normal"], 2) + 0.0)) for key in place.keys if key["area"] > 1.0)
        return json.dumps([place.blank[1:], near, ends, [[list(at), area, list(normal)] for at, area, normal in faces]])


# ----------------------------------------------------------------------------------------------------------------------
# faces, contours and cuts picked in the window
# ----------------------------------------------------------------------------------------------------------------------


def flipped(key, turn):
    """The key of a face, an edge or a cut seen from a joint that sits turned (see `plans.Place.turn`), and back."""
    flip = (turn[0], turn[1], 1)
    return dict(key, **dict((name, [value * sign for value, sign in zip(key[name], flip)]) for name in ("at", "normal") if name in key))


def side_seen(side, turn):
    """The side of the beam an operation reaches a joint from that sits turned, and back."""
    if (side in ("front", "back") and turn[1] < 0) or (side in ("start", "end") and turn[0] < 0):
        return plans.OPPOSITE[side]
    return side


def target_of(operation, planned):
    """What an operation mills on a joint: ("face", "edge" or "cut", their numbers there)."""
    operation, place, turn = plans.complete(operation), planned.place, planned.turn
    if operation["on"] == "contour":
        return "edge", [index for index in (place.find_edge(key, turn) for key in operation["edges"]) if index is not None]
    if operation["on"] == "cut":
        index = place.find_cut(operation["cut"], turn) if operation["cut"] else None
        return "cut", [] if index is None else [index]
    return "face", [index for index in (place.find(key, turn) for key in operation["faces"]) if index is not None]


def with_target(operation, planned, kind, numbers):
    """The operation milling these faces, edges or this cut instead; the rest of it stays, but what does not go with them."""
    operation, place, turn = plans.complete(operation), planned.place, planned.turn
    if kind == "face":
        found = dict(operation, faces=[flipped(place.keys[number], turn) for number in numbers])
        if operation["on"] not in ("faces", "level", "plane"):
            found["on"] = "faces"
    elif kind == "edge":
        found = dict(operation, on="contour", edges=[flipped(place.edge_keys[number], turn) for number in numbers])
    else:
        found = dict(operation, on="cut", cut=flipped(place.cuts[numbers[0]].key, turn) if numbers else None)
    if numbers and (found["on"] != operation["on"] and not {found["on"], operation["on"]} <= {"faces", "level", "plane"} or not target_of(operation, planned)[1]):
        fresh = fresh_operation(planned, kind, numbers)
        found.update((name, fresh[name]) for name in ("side", "axis", "strategy", "part"))
        found["both"] = False
    return found


def fresh_operation(planned, kind, numbers):
    """A new operation for what is picked, see `plans.suggested`."""
    target = {"cut": numbers[0]} if kind == "cut" else {{"face": "faces", "edge": "edges"}[kind]: numbers}
    found = plans.complete(plans.suggested(planned.place, target))
    found["side"] = side_seen(found["side"], planned.turn)
    found["faces"] = [flipped(key, planned.turn) for key in found["faces"]]
    found["edges"] = [flipped(key, planned.turn) for key in found["edges"]]
    found["cut"] = flipped(found["cut"], planned.turn) if found["cut"] else None
    return found
