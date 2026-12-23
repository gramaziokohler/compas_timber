"""Brep operations made with RhinoCommon where the Rhino backend of `compas_brep` cannot do them, or falls back on many
flat faces. Importable in Rhino only: use them through `compas_timber.geometry`, which works with any backend."""

import math

import Rhino.Geometry as rg  # type: ignore
from compas_brep.backend.rhino.conversion import brep_to_rhino
from compas_brep.backend.rhino.conversion import rhino_to_brep
from compas_brep.errors import BrepError

# In millimetres, the best first: at 1e-6, what `compas_brep` asks for, more booleans between curved faces fail.
# Not coarser than these: at 3e-3 and 1e-2, a solid without volume can come back, valid, for the whole beam
BOOLEAN_TOLERANCES = (1e-4, 1e-5, 1e-6, 1e-3)
BOOLEAN_TOLERANCE = BOOLEAN_TOLERANCES[0]
# Rhino's booleans take no tolerance below 1e-6, too coarse in metres: what is smaller than this must be in metres, and
# is made in millimetres and scaled back
SMALLEST_ELEMENT = 50.0
SMALLEST_OUTLINE = 5.0

# How much smaller to make a Brep whose edges lie on edges of the one it is subtracted from, where Rhino makes no valid
# solid at any tolerance: some thousandths of a millimetre over a beam's joint
SHRINKAGES = (0.99999, 0.9999)

MERGING_TOLERANCE = 1e-5  # how far the planes of two faces made one may lie apart, in millimetres
SMALLEST_OVERLAP = 0.1  # cubic millimetres: with less in common, two solids only touch

ARC_TOLERANCE = 0.002  # how far an outline's points may lie off the arc it stands for, as in BTLx, in millimetres
ARC_MINIMUM_PIECES = 4  # fewer straight pieces than this stay straight pieces
ARC_MAXIMUM_TURN = 12.0  # degrees from one straight piece of an arc to the next


def _native(brep):
    return brep.native_brep if brep.native_brep is not None else brep_to_rhino(brep)


def _scaled(native_brep, factor):
    if factor == 1.0:
        return native_brep
    native_brep = native_brep.DuplicateBrep()
    native_brep.Transform(rg.Transform.Scale(rg.Point3d.Origin, factor))
    return native_brep


def _solid(native_brep):
    """The Brep facing outwards, or None if it is no valid solid."""
    if native_brep is None or not native_brep.IsValid or not native_brep.IsSolid:
        return None
    if native_brep.SolidOrientation == rg.BrepSolidOrientation.Inward:
        native_brep.Flip()
    return rhino_to_brep(native_brep)


def boolean_difference(brep_a, brep_b):
    """`brep_a` minus `brep_b`, a Brep per piece.

    Rhino can fail at one tolerance what it does at another. It then returns nothing, an open Brep, or `brep_a` as it
    was, as if `brep_b` did not touch it. So after any of these the other tolerances are tried, before it is believed.

    """
    a, b = _native(brep_a), _native(brep_b)
    scale = 1.0 if a.GetBoundingBox(False).Diagonal.Length > SMALLEST_ELEMENT else 1000.0
    a, b = _scaled(a, scale), _scaled(b, scale)
    unchanged = None
    for tolerance in BOOLEAN_TOLERANCES:
        results = _difference(a, b, tolerance)
        if results is None:
            continue
        if len(results) == 1 and _counts(results[0]) == _counts(a):
            unchanged = results
            continue
        break
    else:
        results = unchanged
        if unchanged is None or _overlap(a, b):
            results = _difference_with_smaller(a, b)
    if results is None:
        raise BrepError("Boolean difference failed" + (": it left the Brep as it was" if unchanged else ""))
    return [rhino_to_brep(_scaled(result, 1.0 / scale)) for result in results]


def _difference(a, b, tolerance):
    """The pieces of `a` minus `b`, or None unless all are valid solids."""
    results = rg.Brep.CreateBooleanDifference([a], [b], tolerance)
    if results is None or any(not result.IsSolid or not result.IsValid for result in results):
        return None
    return list(results)


def _difference_with_smaller(a, b):
    """The pieces of `a` minus `b` made smaller by next to nothing, or None unless they lack what `a` and `b` share.

    Where Rhino fails to tell what they share, as it can for the same reason as the difference, `a` and the smaller `b`
    are asked instead; and where that fails too, two differences have to lack the same.

    """
    shared, lacking = _shared(a, b), None
    for shrinkage in SHRINKAGES:
        smaller = b.DuplicateBrep()
        smaller.Transform(rg.Transform.Scale(b.GetBoundingBox(True).Center, shrinkage))
        results = _difference(a, smaller, BOOLEAN_TOLERANCE)
        if not results:
            continue
        removed = a.GetVolume() - sum(result.GetVolume() for result in results)
        expected = shared if shared is not None else _shared(a, smaller)
        if expected is None:
            expected, lacking = lacking, removed
        if expected and abs(removed - expected) < 0.01 * expected:
            return results
    return None


def _shared(a, b):
    """The volume two solids share, or None where Rhino cannot make their intersection."""
    pieces = rg.Brep.CreateBooleanIntersection([a], [b], BOOLEAN_TOLERANCE)
    if pieces is None or any(not piece.IsSolid or not piece.IsValid for piece in pieces):
        return None
    return sum(piece.GetVolume() for piece in pieces)


def _counts(native_brep):
    return native_brep.Faces.Count, native_brep.Edges.Count, native_brep.Vertices.Count


def _overlap(a, b):
    """Whether two solids, in millimetres, share some volume, rather than touch or lie apart."""
    if not rg.BoundingBox.Intersection(a.GetBoundingBox(True), b.GetBoundingBox(True)).IsValid:
        return False
    shared = rg.Brep.CreateBooleanIntersection([a], [b], BOOLEAN_TOLERANCE) or []
    return any(piece.IsSolid and piece.GetVolume() > SMALLEST_OVERLAP for piece in shared)


def merged_faces(brep):
    """The solid with its faces which lie in one plane, next to each other, made one, or `brep` if there are none."""
    native_brep = _native(brep).DuplicateBrep()
    tolerance = MERGING_TOLERANCE if native_brep.GetBoundingBox(False).Diagonal.Length > SMALLEST_ELEMENT else MERGING_TOLERANCE / 1000.0
    if not native_brep.MergeCoplanarFaces(tolerance):
        return brep
    return _solid(native_brep) or brep


def extruded_face(brep, vector):
    """The solid between the only face of `brep` and that face moved by `vector`: exact, whatever the surface."""
    path = rg.LineCurve(rg.Point3d(0, 0, 0), rg.Point3d(vector[0], vector[1], vector[2]))
    solid = _solid(_native(brep).Faces[0].CreateExtrusion(path, True))
    if solid is None:
        raise BrepError("The extruded face is not a solid")
    return solid


def rounded_solid(outline_a, outline_b):
    """The solid between two closed outlines with the same number of points, in which each run of short pieces along an
    arc makes one curved side face.

    Returns None where the outlines have no such run, or make no solid that way.

    """
    scale = 1.0 if rg.BoundingBox([rg.Point3d(*point) for point in outline_a]).Diagonal.Length > SMALLEST_OUTLINE else 1000.0
    a, b = [[[scale * value for value in point] for point in outline] for outline in (outline_a, outline_b)]
    if len(a) != len(b):
        return None
    stretches = _stretches(a, b)
    if all(end - start == 1 for start, end in stretches):
        return None
    sides = []
    for start, end in stretches:
        curves = [_curve(points[start : end + 1]) for points in (a, b)]
        if None in curves:
            return None
        surface = rg.NurbsSurface.CreateRuledSurface(*curves)
        if surface is None:
            return None
        sides.append(surface.ToBrep())
    joined = rg.Brep.JoinBreps(sides, BOOLEAN_TOLERANCE)
    if joined is None or len(joined) != 1:
        return None
    capped = joined[0].CapPlanarHoles(10 * BOOLEAN_TOLERANCE)
    return _solid(_scaled(capped, 1.0 / scale)) if capped is not None else None


def _stretches(*outlines):
    """The outlines, alike, as (first, last) indices of their stretches: a straight piece, or a run of pieces along an
    arc in each of them."""
    count = len(outlines[0]) - 1
    stretches, start = [], 0
    for index in range(1, count + 1):
        if index == count or not all(_turns_gently(*points[index - 1 : index + 2]) for points in outlines):
            if index - start < ARC_MINIMUM_PIECES:
                stretches.extend((i, i + 1) for i in range(start, index))
            else:
                stretches.append((start, index))
            start = index
    return stretches


def _turns_gently(previous, point, following):
    u, v = [[q[axis] - p[axis] for axis in range(3)] for p, q in ((previous, point), (point, following))]
    length_u, length_v = [math.sqrt(sum(value * value for value in vector)) for vector in (u, v)]
    if min(length_u, length_v) < 1e-9 or max(length_u, length_v) > 2.2 * min(length_u, length_v):
        return False  # the first and last piece of a run of tangents are half as long as the others
    cosine = sum(x * y for x, y in zip(u, v)) / (length_u * length_v)
    return 0.01 < math.degrees(math.acos(max(-1.0, min(1.0, cosine)))) < ARC_MAXIMUM_TURN


def _curve(points):
    """A line, or the arc the pieces between the points stand for, over the domain 0 to 1; None if there is no such arc."""
    points = [rg.Point3d(*point) for point in points]
    if len(points) == 2:
        curve = rg.LineCurve(points[0], points[1])
    else:
        arc = _arc(points) or _arc(_points_of_contact(points))
        if arc is None:
            return None
        curve = rg.ArcCurve(arc).ToNurbsCurve()
    curve.Domain = rg.Interval(0.0, 1.0)
    return curve


def _points_of_contact(points):
    """Where pieces which are tangents of an arc touch it: at both ends, and halfway along each piece in between."""
    middles = [(start + end) / 2.0 for start, end in zip(points[1:-2], points[2:-1])]
    return [points[0]] + middles + [points[-1]]


def _arc(points):
    arc = rg.Arc(points[0], points[len(points) // 2], points[-1])
    if arc.IsValid and all(arc.ClosestPoint(point).DistanceTo(point) <= ARC_TOLERANCE for point in points):
        return arc
    return None
