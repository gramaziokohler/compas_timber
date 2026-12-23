"""Solids and faces for the toolpaths, on OCC: a beam's faces, what is inside it, the point of it closest to a tool, and
what a cut has taken out at a plane."""

import math
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import shapely
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepGProp import BRepGProp
from OCP.BRepLib import BRepLib_ToolTriangulatedShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.GCPnts import GCPnts_TangentialDeflection
from OCP.GeomAbs import GeomAbs_Line
from OCP.GeomAbs import GeomAbs_Plane
from OCP.GeomLib import GeomLib_IsPlanarSurface
from OCP.gp import gp_Dir
from OCP.gp import gp_Pln
from OCP.gp import gp_Pnt
from OCP.gp import gp_Trsf
from OCP.gp import gp_Vec
from OCP.GProp import GProp_GProps
from OCP.ShapeAnalysis import ShapeAnalysis_Surface
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopAbs import TopAbs_FACE
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.TopoDS import TopoDS_Compound
from scipy.spatial import cKDTree

THREADS = min(8, os.cpu_count() or 1)
FINE = 0.002  # how far drawn-out curves and meshes may be from the exact ones [mm]
CLEAR = 0.005  # the same for the solid a tool is kept clear of [mm]


def read_step(path):
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)).value != 1:
        raise ValueError("cannot read {}".format(path))
    reader.TransferRoots()
    return reader.OneShape()


def moved(shape, matrix):
    """A copy of a shape, moved by a 4 x 4 matrix."""
    trsf = gp_Trsf()
    trsf.SetValues(*[float(matrix[i][j]) for i in range(3) for j in range(4)])
    return BRepBuilderAPI_Transform(shape, trsf, True).Shape()


def together(shapes):
    """Several shapes as one."""
    whole = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(whole)
    for shape in shapes:
        builder.Add(whole, shape)
    return whole


def _explore(shape, kind, cast):
    explorer = TopExp_Explorer(shape, kind)
    while explorer.More():
        yield cast(explorer.Current())
        explorer.Next()


class Face(object):
    """A face of a beam: its kind, area, middle and outward normal, and its mesh and edges as numbers."""

    def __init__(self, face):
        self.face = face
        self.surface = BRepAdaptor_Surface(face)
        self.plane = self.surface.GetType() == GeomAbs_Plane or GeomLib_IsPlanarSurface(BRep_Tool.Surface_s(face), 1e-3).IsPlanar()
        properties = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, properties)
        self.area = properties.Mass()
        center = properties.CentreOfMass()
        self.center = np.array([center.X(), center.Y(), center.Z()])
        self._mesh = self._edges = self._normal = None
        low, high = _box_of(face)
        self.box = np.array([low, high])

    @property
    def mesh(self):
        """(points, outward normals, triangles) within FINE of the face."""
        if self._mesh is None:
            copy = TopoDS.Face(BRepBuilderAPI_Copy(self.face).Shape())
            BRepMesh_IncrementalMesh(copy, FINE, False, 0.2, False)
            self._mesh = _mesh(copy)
        return self._mesh

    @property
    def normal(self):
        """The outward normal, averaged over the face."""
        if self._normal is not None:
            return self._normal
        points, normals, triangles = self.mesh
        corners = points[triangles]
        sizes = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1)
        mean = (normals[triangles].mean(axis=1) * sizes[:, None]).sum(axis=0)
        self._normal = mean / max(np.linalg.norm(mean), 1e-12)
        return self._normal

    @property
    def edges(self):
        """The edges, as (OCC edge, points along it)."""
        if self._edges is None:
            self._edges = [(edge, _along(edge)) for edge in _explore(self.face, TopAbs_EDGE, TopoDS.Edge) if not BRep_Tool.Degenerated_s(edge)]
        return self._edges

    def ruling(self, point):
        """The direction of the straight line of the surface through the point of it closest to this one; None if the
        surface is not made of straight lines there, or is flat."""
        if self.plane:
            return None
        at = ShapeAnalysis_Surface(BRep_Tool.Surface_s(self.face)).ValueOfUV(gp_Pnt(*[float(value) for value in point]), 1e-3)
        p, vectors = gp_Pnt(), [gp_Vec() for _ in range(5)]
        self.surface.D2(at.X(), at.Y(), p, *vectors)
        du, dv, duu, dvv, _ = [np.array([vector.X(), vector.Y(), vector.Z()]) for vector in vectors]
        best = None
        for first, second in ((du, duu), (dv, dvv)):
            size = np.linalg.norm(first)
            if size > 1e-9:
                bend = np.linalg.norm(np.cross(first, second)) / size**3  # the curvature of the line
                if bend < 1e-5 and (best is None or bend < best[0]):
                    best = (bend, first / size)
        return best[1] if best else None


def _box_of(shape):
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box)
    low, high = box.CornerMin(), box.CornerMax()
    return (low.X(), low.Y(), low.Z()), (high.X(), high.Y(), high.Z())


def faces_of(shape):
    return [Face(face) for face in _explore(shape, TopAbs_FACE, TopoDS.Face)]


def _mesh(face):
    """The mesh a face has, as numbers."""
    place = TopLoc_Location()
    mesh = BRep_Tool.Triangulation_s(face, place)
    if mesh is None:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), dtype=int)
    BRepLib_ToolTriangulatedShape.ComputeNormals_s(face, mesh)
    trsf, flip = place.Transformation(), face.Orientation() == TopAbs_REVERSED
    points, normals = [], []
    for index in range(1, mesh.NbNodes() + 1):
        p, n = mesh.Node(index).Transformed(trsf), mesh.Normal(index).Transformed(trsf)
        points.append((p.X(), p.Y(), p.Z()))
        normals.append((n.X(), n.Y(), n.Z()))
    triangles = np.array([mesh.Triangle(index).Get() for index in range(1, mesh.NbTriangles() + 1)], dtype=int) - 1
    normals = np.array(normals)
    corners = np.array(points)[triangles]
    ways = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    if flip:
        ways, triangles = -ways, triangles[:, ::-1]
    if (np.einsum("ij,ij->i", ways, normals[triangles].mean(axis=1))).sum() < 0:  # to the outside, as the triangles turn
        normals = -normals
    return np.array(points), normals, triangles


def _along(edge):
    """Points along an edge, within FINE of it."""
    curve = BRepAdaptor_Curve(edge)
    if curve.GetType() == GeomAbs_Line:
        ends = [curve.Value(curve.FirstParameter()), curve.Value(curve.LastParameter())]
    else:
        points = GCPnts_TangentialDeflection(curve, 0.1, FINE, 5)
        ends = [points.Value(index) for index in range(1, points.NbPoints() + 1)]
    return np.array([[p.X(), p.Y(), p.Z()] for p in ends])


def box(low, high):
    return BRepPrimAPI_MakeBox(gp_Pnt(*[float(v) for v in low]), gp_Pnt(*[float(v) for v in high])).Shape()


class Solid(object):
    """The finished beam, or the piece of it around a joint, which is quicker to ask.

    `inside(points)` tells which points are in the material; `closest(points)` gives the closest point of its surface to
    each. Both ask one mesh of the whole solid, within CLEAR of it.
    """

    SIDE = 3.0  # the longest side of a triangle `closest` looks at [mm]
    ASKEW = np.array([[0.8138, -0.4698, 0.3420], [0.5438, 0.8232, -0.1632], [-0.2049, 0.3188, 0.9254]])  # along no edge

    def __init__(self, shape, low=None, high=None):
        self.shape = BRepAlgoAPI_Common(shape, box(low, high)).Shape() if low is not None else shape
        self._faces = self._tree = self._seen = None

    @property
    def faces(self):
        if self._faces is None:
            copy = BRepBuilderAPI_Copy(self.shape).Shape()  # its own mesh: the beam's faces may have a finer one
            BRepMesh_IncrementalMesh(copy, CLEAR, False, 0.2, True)
            self._faces = [Face(face) for face in _explore(copy, TopAbs_FACE, TopoDS.Face)]
            for face in self._faces:
                face._mesh = _mesh(face.face)
        return self._faces

    def inside(self, points):
        """Counts the faces met on the way out of each point: an odd number means it is in the material."""
        if self._seen is None:
            corners = np.concatenate([face.mesh[0][face.mesh[2]] for face in self.faces]).dot(self.ASKEW.T)
            flat = corners[:, :, :2]
            self._sizes = _cross(flat[:, 1] - flat[:, 0], flat[:, 2] - flat[:, 0])
            keep = np.abs(self._sizes) > 1e-12
            self._turned, self._sizes = corners[keep], self._sizes[keep]
            self._seen = shapely.STRtree(shapely.polygons(self._turned[:, :, :2]))
        points = np.atleast_2d(np.asarray(points, dtype=float)).dot(self.ASKEW.T)
        at, over = self._seen.query(shapely.points(points[:, :2]), predicate="intersects")
        a, b, c = [self._turned[over][:, corner] for corner in range(3)]
        spot, size = points[at], self._sizes[over]
        v, w = _cross(spot - a, c - a) / size, _cross(b - a, spot - a) / size
        above = a[:, 2] + v * (b[:, 2] - a[:, 2]) + w * (c[:, 2] - a[:, 2]) > spot[:, 2]
        return np.bincount(at[above], minlength=len(points)) % 2 == 1

    def _build(self):
        corners, owners = [], []
        for index, face in enumerate(self.faces):
            points, _, triangles = face.mesh
            pieces = _split(points[triangles], self.SIDE)
            corners.append(pieces)
            owners.append(np.full(len(pieces), index))
        corners, self._owners = np.concatenate(corners), np.concatenate(owners)
        a, b, c = corners[:, 0], corners[:, 1], corners[:, 2]
        size = np.linalg.norm(b - a, axis=1)
        normal = np.cross(b - a, c - a)
        double = np.linalg.norm(normal, axis=1)
        sound = (size > 1e-9) & (double > 1e-12)
        corners, a, b, c, size, normal, double, self._owners = [values[sound] for values in (corners, a, b, c, size, normal, double, self._owners)]
        # each triangle in coordinates of its own: a at 0, 0, b on x, c above it
        x, normal = (b - a) / size[:, None], normal / double[:, None]
        y = np.cross(normal, x)
        self._start, self._ways = a, np.stack([x, y, normal], axis=1)
        self._shape = np.stack([size, np.einsum("ij,ij->i", c - a, x), np.einsum("ij,ij->i", c - a, y)], axis=1)
        middles = corners.mean(axis=1)
        self._reach = np.linalg.norm(corners - middles[:, None], axis=2).max()
        self._tree = cKDTree(middles)

    def closest(self, points, within=None):
        """(the closest points, how far away they are, the faces they are on). Where only what lies `within` a distance
        matters, points further away get one that is as far, infinitely."""
        if self._tree is None:
            self._build()
        points = np.atleast_2d(np.asarray(points, dtype=float))
        if len(points) <= 3000:
            return self._closest(points, within)
        pieces = np.array_split(points, min(THREADS, len(points) // 1500))
        return tuple(np.concatenate(parts) for parts in zip(*_threads().map(lambda piece: self._closest(piece, within), pieces)))

    def _closest(self, points, within):
        found, away, owner = np.empty_like(points), np.empty(len(points)), np.empty(len(points), dtype=int)
        left, count = np.arange(len(points)), min(32, len(self._owners))
        if within is not None:
            near = self._tree.query(points, distance_upper_bound=within + self._reach)[0]
            found[:], away[:], owner[:] = 1e9, np.inf, -1
            left = left[np.isfinite(near)]
        while len(left):
            to_middle, near = self._tree.query(points[left], k=count)
            to_middle, near = to_middle.reshape(len(left), -1), near.reshape(len(left), -1)
            x, y, z = np.moveaxis(np.einsum("ijkl,ijl->ijk", self._ways[near], points[left][:, None] - self._start[near]), 2, 0)
            u, v = _in_triangles(x, y, *np.moveaxis(self._shape[near], 2, 0))
            squares = (x - u) ** 2 + (y - v) ** 2 + z**2
            best = squares.argmin(axis=1)
            rows = np.arange(len(left))
            distances, chosen = np.sqrt(squares[rows, best]), near[rows, best]
            ways = self._ways[chosen]
            found[left] = self._start[chosen] + ways[:, 0] * u[rows, best][:, None] + ways[:, 1] * v[rows, best][:, None]
            away[left], owner[left] = distances, self._owners[chosen]
            sure = (to_middle[:, -1] - self._reach > (distances if within is None else np.minimum(distances, within))) | (count == len(self._owners))
            left, count = left[~sure], min(4 * count, len(self._owners))
        return found, away, owner


_pool = None


def _threads():
    """Threads for sums over many points, which numpy does without holding up the others."""
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(THREADS)
    return _pool


def _cross(a, b):
    """How far b lies to the left of a, times their lengths, seen along z."""
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _split(corners, side):
    """Triangles cut in two along their longest sides until none is longer."""
    done = []
    while len(corners):
        lengths = np.linalg.norm(corners - np.roll(corners, -1, axis=1), axis=2)
        longest = lengths.argmax(axis=1)
        small = lengths.max(axis=1) <= side
        done.append(corners[small])
        big, first = corners[~small], longest[~small]
        rows = np.arange(len(big))
        a, b, c = big[rows, first], big[rows, (first + 1) % 3], big[rows, (first + 2) % 3]
        middle = (a + b) / 2.0
        corners = np.concatenate([np.stack([a, middle, c], axis=1), np.stack([middle, b, c], axis=1)]) if len(big) else big
    return np.concatenate(done)


def _in_triangles(x, y, bx, cx, cy):
    """The place of a triangle (0, 0), (bx, 0), (cx, cy) closest to each place of its plane."""
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.clip(x / bx, 0.0, 1.0)  # along ab
        u, v = t * bx, np.zeros_like(x)
        best = (x - u) ** 2 + y**2
        t = np.clip((x * cx + y * cy) / (cx * cx + cy * cy), 0.0, 1.0)  # along ac
        square = (x - t * cx) ** 2 + (y - t * cy) ** 2
        nearer = square < best
        u, v, best = np.where(nearer, t * cx, u), np.where(nearer, t * cy, v), np.where(nearer, square, best)
        ex = cx - bx
        t = np.clip(((x - bx) * ex + y * cy) / (ex * ex + cy * cy), 0.0, 1.0)  # along bc
        square = (x - bx - t * ex) ** 2 + (y - t * cy) ** 2
        nearer = square < best
        u, v = np.where(nearer, bx + t * ex, u), np.where(nearer, t * cy, v)
    inside = (y >= 0.0) & (cx * y - cy * x <= 0.0) & (ex * y - cy * (x - bx) >= 0.0)
    return np.where(inside, x, u), np.where(inside, y, v)


def cut_out(solid, blank, low, high, point, normal):
    """What was cut out of the blank (its size) at a plane, between two places along the beam: per piece, its outlines as
    points, the outer one first. The plane must not lie on a face of the beam: keep it a little off."""
    reach = 2.0 * math.sqrt(sum(value * value for value in blank)) + 100.0
    plane = gp_Pln(gp_Pnt(*[float(v) for v in point]), gp_Dir(*[float(v) for v in normal]))
    face = BRepBuilderAPI_MakeFace(plane, -reach, reach, -reach, reach).Face()
    face = BRepAlgoAPI_Common(face, box((max(low, 0.0), 0.0, 0.0), (min(high, blank[0]), blank[1], blank[2]))).Shape()
    return [chain([points for _, points in piece.edges]) for piece in faces_of(BRepAlgoAPI_Cut(face, solid.shape).Shape())]


def section(shape, point, normal):
    """What a plane cuts out of a solid: per piece, its outlines as points, the outer one first."""
    plane = gp_Pln(gp_Pnt(*[float(v) for v in point]), gp_Dir(*[float(v) for v in normal]))
    face = BRepBuilderAPI_MakeFace(plane, -1e4, 1e4, -1e4, 1e4).Face()
    return [chain([points for _, points in piece.edges]) for piece in faces_of(BRepAlgoAPI_Common(face, shape).Shape())]


def chain(curves, tolerance=0.02):
    """Curves joined end to end into closed outlines, each a list of the curves in order, turned to follow on, tidied. The
    longest outline comes first."""
    left, loops = list(curves), []
    while left:
        loop = [left.pop(0)]
        while np.linalg.norm(loop[-1][-1] - loop[0][0]) > tolerance or len(loop) == 1 and len(loop[0]) == 2:
            end = loop[-1][-1]
            gaps = [(min(np.linalg.norm(curve[0] - end), np.linalg.norm(curve[-1] - end)), index) for index, curve in enumerate(left)]
            if not gaps or min(gaps)[0] > tolerance:
                if sum(np.linalg.norm(np.diff(curve, axis=0), axis=1).sum() for curve in loop) < 2.0 * tolerance:
                    loop = None  # a tiny edge left over from an outline that closed without it
                    break
                raise ValueError("the edges of the faces do not close")
            curve = left.pop(min(gaps)[1])
            loop.append(curve if np.linalg.norm(curve[0] - end) <= np.linalg.norm(curve[-1] - end) else curve[::-1])
        if loop is not None:
            loops.append(loop)
    loops = [loop for loop in map(tidy, loops) if loop]
    return sorted(loops, key=lambda loop: -sum(np.linalg.norm(np.diff(curve, axis=0), axis=1).sum() for curve in loop))


def tidy(loop, least=0.01):
    """An outline without what booleans leave behind: pieces with no length, and spikes, where it runs out and straight
    back. None if nothing is left."""
    points = [(point, number) for number, curve in enumerate(loop) for point in curve[:-1]]
    index, still = 0, 0
    while len(points) > 2 and still < len(points):
        index %= len(points)
        here, before, after = points[index][0], points[index - 1][0], points[(index + 1) % len(points)][0]
        into, out = here - before, after - here
        sizes = np.linalg.norm(into), np.linalg.norm(out)
        if sizes[0] < least or sizes[1] > least and np.dot(into, out) < -0.9998 * sizes[0] * sizes[1]:
            points.pop(index)
            index, still = max(index - 1, 0), 0
        else:
            index, still = index + 1, still + 1
    if len(points) < 3:
        return None
    first = next((index for index in range(len(points)) if points[index][1] != points[index - 1][1]), 0)
    points = points[first:] + points[:first]
    curves = []
    for point, number in points:
        if not curves or curves[-1][0] != number:
            curves.append((number, []))
        curves[-1][1].append(point)
    ends = [curves[(index + 1) % len(curves)][1][0] for index in range(len(curves))]
    return [np.array(kept + [end]) for (_, kept), end in zip(curves, ends)]


def outlines(faces):
    """The outlines of faces taken together: their edges but for those two of them share."""
    kept = []
    for face in faces:
        for edge, points in face.edges:
            same = next((index for index, (other, _) in enumerate(kept) if other.IsSame(edge)), None)
            if same is None:
                kept.append((edge, points))
            else:
                kept.pop(same)
    return chain([points for _, points in kept])
