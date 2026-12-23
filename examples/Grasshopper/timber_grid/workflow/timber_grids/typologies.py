"""Timber grid typologies: rules which turn the edges of a voxel model into timber members.

A member is a dict: `type`, `start` and `end` of its centerline, `width` and `height` (as in compas_timber's Beam: the
height along `z_vector`), `z_vector`, `level` (the coarsest level of the voxel edges it runs along), `grounded` (a column standing on the
ground: fixed once in place) and `resting` (a beam lying on the lowest level: the ground stops it moving down).
`assembly` adds its `tag`, `step` and `motion`.

`contacts` finds where members cut into each other, which is where they are joined.

"""

import copy

from . import vectors

TYPES = ("column", "x", "y", "lock")
TYPE_OF_AXIS = {0: "x", 1: "y", 2: "column"}

# Crossing lines, by default: the columns on the nodes; the X beams through them, so that each crosses the columns as a
# lap with a vertical lap face; the Y beams level with the X beams, set off along X to clear the columns, so that each
# crosses the X beams as a lap with a horizontal lap face. No beam then laps onto faces on two planes, which a beam
# turning about one rotation axis could not. Members run `extension` past their end nodes, for the laps there to be
# crossings, with room for the hooks.
# Lock beams (`locks`): with the columns standing first, an X beam is swung into the columns it crosses, on a vertical
# lap face, so it can't be swung into a Y beam too: every Y beam comes after the X beams it lies on, and nothing would
# be placed after it to lock it. A lock beam runs along X between two rows of X beams, level with them, across the Y
# beams and clear of the columns: it is swung into the Y beams placed before it, locking them, and a Y beam placed
# after it locks it in turn.
CROSSING_LINES = {
    "column": {"width": 100.0, "height": 100.0, "offset": [0.0, 0.0, 0.0], "z_vector": [1.0, 0.0, 0.0]},
    "x": {"width": 100.0, "height": 100.0, "offset": [0.0, 0.0, 0.0], "z_vector": [0.0, 0.0, 1.0]},
    "y": {"width": 100.0, "height": 100.0, "offset": [150.0, 0.0, 0.0], "z_vector": [0.0, 0.0, 1.0]},
    "lock": {"width": 100.0, "height": 100.0, "z_vector": [0.0, 0.0, 1.0]},
    "extension": 400.0,
    "locks": True,
}


def settings_with(defaults, changes):
    """The settings of a typology, `changes` (a dict, by member type, then key) taking the place of the defaults."""
    settings = copy.deepcopy(defaults)
    for key, value in (changes or {}).items():
        if isinstance(value, dict) and isinstance(settings.get(key), dict):
            settings[key].update(value)
        else:
            settings[key] = value
    return settings


def crossing_lines(voxels, settings=None):
    """Crossing lines: every line of voxel edges, as long as its edges follow on from each other, becomes one member:
    a column along Z, an X beam or a Y beam, set off from the line by its type's `offset` and running `extension`
    past its end nodes. With `locks`, lock beams are added (see :func:`lock_beams`).

    Parameters
    ----------
    voxels : :class:`timber_grids.voxels.VoxelModel`
    settings : dict, optional
        Changes to :data:`CROSSING_LINES`.

    Returns
    -------
    list(dict)
        The members, sorted by type, then position.

    """
    settings = settings_with(CROSSING_LINES, settings)
    extension = float(settings["extension"])
    edges = voxels.edges()
    lowest = min([node[2] for node in voxels.nodes()] or [0])

    lines = {}
    for edge in edges:
        axis = edge["axis"]
        key = (axis,) + tuple(edge["start"][other] for other in range(3) if other != axis)
        lines.setdefault(key, []).append(edge)

    members = []
    for key, line in sorted(lines.items()):
        axis = key[0]
        line.sort(key=lambda edge: edge["start"][axis])
        runs = [[line[0]]]
        for edge in line[1:]:
            if edge["start"] == runs[-1][-1]["end"]:
                runs[-1].append(edge)
            else:
                runs.append([edge])
        member_type = TYPE_OF_AXIS[axis]
        kind = settings[member_type]
        direction = [0.0, 0.0, 0.0]
        direction[axis] = 1.0
        for run in runs:
            start = vectors.add(voxels.point(run[0]["start"]), kind["offset"])
            end = vectors.add(voxels.point(run[-1]["end"]), kind["offset"])
            members.append(
                {
                    "type": member_type,
                    "start": vectors.sub(start, vectors.scale(direction, extension)),
                    "end": vectors.add(end, vectors.scale(direction, extension)),
                    "width": float(kind["width"]),
                    "height": float(kind["height"]),
                    "z_vector": tuple(float(value) for value in kind["z_vector"]),
                    "level": min(edge["level"] for edge in run),
                    "grounded": member_type == "column" and run[0]["start"][2] == lowest,
                    "resting": member_type != "column" and run[0]["start"][2] == lowest,
                }
            )
    if settings.get("locks"):
        members += lock_beams(members, settings)
    members.sort(key=lambda member: (TYPES.index(member["type"]), _position(member)))
    return members


def lock_beams(members, settings=None):
    """Lock beams for a crossing-lines grid: at each level, beams along X, midway between two rows of X beams, each
    across two or more Y beams which run on past it, clear of the columns and of the ends of other Y beams, and running
    `extension` past the outer Y beams it crosses. Those across the most Y beams no lock beam crosses yet come first,
    until every Y beam a lock beam can cross is crossed.

    Returns
    -------
    list(dict)
        The lock beams, of type "lock".

    """
    settings = settings_with(CROSSING_LINES, settings)
    kind = settings["lock"]
    extension = float(settings["extension"])
    half = float(kind["width"]) / 2.0
    columns = [m for m in members if m["type"] == "column"]
    locks = []
    for z in sorted(set(m["start"][2] for m in members if m["type"] == "y")):
        level = [m for m in members if m["type"] != "column" and abs(m["start"][2] - z) < 1e-6 and abs(m["end"][2] - z) < 1e-6]
        ys = sorted((m for m in level if m["type"] == "y"), key=lambda m: m["start"][0])
        rows = sorted(set(m["start"][1] for m in level if m["type"] == "x"))
        candidates = []
        for y in [(a + b) / 2.0 for a, b in zip(rows, rows[1:])]:
            candidates += _locks_at(y, z, ys, columns, half, extension)
        crossed = set()
        while candidates:
            best = max(candidates, key=lambda c: (len(set(c["crossed"]) - crossed), len(c["crossed"]), -c["y"]))
            if not set(best["crossed"]) - crossed:
                break
            candidates.remove(best)
            crossed.update(best["crossed"])
            across = [m for m in ys if id(m) in best["crossed"]]
            locks.append(
                {
                    "type": "lock",
                    "start": (across[0]["start"][0] - extension, best["y"], z),
                    "end": (across[-1]["start"][0] + extension, best["y"], z),
                    "width": float(kind["width"]),
                    "height": float(kind["height"]),
                    "z_vector": tuple(float(value) for value in kind["z_vector"]),
                    "level": min(m["level"] for m in across),
                    "grounded": False,
                    "resting": any(m.get("resting") for m in across),
                }
            )
    return locks


def _locks_at(y, z, ys, columns, half, extension):
    """The lock beams which could run along X at `y` on level `z`: runs of two or more Y beams (`ys`, by X) which run on
    past `y` on both sides, broken where a column stands in the way, and kept only if no column and no end of another
    Y beam lies under the lock beam. Each is a dict: `y` and `crossed`, the ids of the Y beams it crosses."""

    def meets(m):
        low, high = sorted((m["start"][1], m["end"][1]))
        reach = half + m["width"] / 2.0
        if low + reach < y < high - reach:
            return "spans"
        if low - reach < y < high + reach:
            return "touches"
        return None

    def blocked(x0, x1):
        for column in columns:
            low, high = sorted((column["start"][2], column["end"][2]))
            clear = half + column["width"] / 2.0
            if low <= z <= high and abs(column["start"][1] - y) < clear and x0 - clear < column["start"][0] < x1 + clear:
                return True
        return False

    runs, run = [], []
    for m in ys:
        state = meets(m)
        if state is None:
            continue
        if state == "spans" and not (run and blocked(run[-1]["start"][0], m["start"][0])):
            run.append(m)
            continue
        runs.append(run)
        run = [m] if state == "spans" else []
    runs.append(run)
    found = []
    for run in runs:
        if len(run) < 2:
            continue
        x0, x1 = run[0]["start"][0] - extension, run[-1]["start"][0] + extension
        if blocked(x0, x1) or any(meets(m) == "touches" and x0 - half - m["width"] / 2.0 < m["start"][0] < x1 + half + m["width"] / 2.0 for m in ys):
            continue
        found.append({"y": y, "crossed": [id(m) for m in run]})
    return found


def _position(member):
    """The key members of a type are sorted by: their lowest end, by Z, then Y, then X."""
    low = min(member["start"], member["end"], key=lambda point: (point[2], point[1], point[0]))
    return (round(low[2], 6), round(low[1], 6), round(low[0], 6))
