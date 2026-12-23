"""Where each beam is at a moment of the assembly or the disassembly, one beam moving at a time."""

from . import vectors


def moment(parts, time, disassemble=False, distance=500.0):
    """`parts`: the beams in the order they go in, as {"tag", "insertion"}, the insertion {"slide": direction} or
    {"swing": {"start", "end", "radius", "angle"}} out of the joints, or None for a beam placed as it is.

    The beams at a time of the assembly (0 to the number of beams; at 4.75 the fifth is three quarters of the way
    in), or of the disassembly (the last one out first): `placed` (tags), `moving` (the part, or None) and how far out
    it is, `out` (1 where it starts, 0 in place), as `offset` (a slide by `distance`) or `angle` (a swing, in degrees,
    by the right-hand rule about its axis), and `index`, its place in the sequence."""
    count = len(parts)
    if count == 0:
        return {"placed": [], "moving": None, "out": 0.0, "offset": (0.0, 0.0, 0.0), "angle": 0.0, "index": 0}
    time = min(max(float(time), 0.0), float(count))
    if disassemble:
        done = min(int(time), count - 1)
        index = count - 1 - done
        out = time - done if time < count else 1.0
    else:
        index = min(int(time), count - 1)
        out = 1.0 - (time - index) if time < count else 0.0
    part = parts[index]
    placed = [other["tag"] for other in parts[:index]]
    offset, angle = (0.0, 0.0, 0.0), 0.0
    insertion = part["insertion"] or {}
    if "slide" in insertion:
        offset = vectors.scale(insertion["slide"], distance * out)
    elif "swing" in insertion:
        angle = insertion["swing"]["angle"] * out
    return {"placed": placed, "moving": part, "out": out, "offset": offset, "angle": angle, "index": index}
