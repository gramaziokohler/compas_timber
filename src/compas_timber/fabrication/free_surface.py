from __future__ import annotations

import math
import warnings
import xml.etree.ElementTree as ET
from typing import Optional

from compas.geometry import Point
from compas.geometry import Polygon
from compas.geometry import Transformation
from compas.geometry import Vector
from compas.tolerance import TOL
from compas_brep import Brep
from compas_brep.surfaces import NurbsSurface

from compas_timber.base import TimberElement
from compas_timber.errors import FeatureApplicationError
from compas_timber.geometry import brep_difference_first

from .btlx import AttributeSpec
from .btlx import BTLxProcessing
from .btlx import BTLxWriter
from .btlx import _compress_knotvector
from .btlx import _set_point_attributes
from .btlx import knotvector_from_btlx
from .btlx import knotvector_to_btlx


class FreeSurface(BTLxProcessing):
    """Represents a free surface processing: a NURBS patch, the material beyond which is milled away.

    As specified by BTLx, the material lies below the surface and the machining above it: seen from the reference
    side, along its normal, the patch is a height field, and everything between it and the reference side is removed.
    The patch must therefore not fold over itself when seen from there. Where it does not cover the reference side,
    nothing is removed: its boundary is extruded square to the reference side.

    The patch is given in the coordinates of the reference side, the same as the contours of a
    :class:`~compas_timber.fabrication.FreeContour`: inside the element, its points have a negative Z.

    Parameters
    ----------
    surface : :class:`compas_brep.surfaces.NurbsSurface`
        The patch, in the coordinates of the reference side.
    tool_id : int, optional
        The tool ID for the processing.
    tessellation_count : int, optional
        Only where the geometry cannot be made from the exact patch (not every Brep backend extrudes a NURBS face):
        the number of straight pieces each curved direction of the patch is approximated with. Does not affect the
        BTLx output.

    """

    PROCESSING_NAME = "FreeSurface"  # type: ignore
    ATTRIBUTE_MAP = {
        "Surface": AttributeSpec("surface", NurbsSurface),
    }

    def __init__(self, surface: NurbsSurface, tool_id: Optional[int] = None, tessellation_count: int = 16, **kwargs):
        super(FreeSurface, self).__init__(tool_id=tool_id, **kwargs)
        self.surface = surface
        self.tessellation_count = tessellation_count

    ########################################################################
    # Properties
    ########################################################################

    @property
    def __data__(self):
        data = super(FreeSurface, self).__data__
        data["surface"] = self.surface
        data["tool_id"] = self.tool_id
        data["tessellation_count"] = self.tessellation_count
        return data

    @property
    def surface(self) -> NurbsSurface:
        return self._surface

    @surface.setter
    def surface(self, value: NurbsSurface):
        if not isinstance(value, NurbsSurface):
            raise ValueError("surface must be a NurbsSurface, got: {}".format(type(value)))
        self._surface = value

    ########################################################################
    # Alternative constructors
    ########################################################################

    @classmethod
    def from_surface_and_element(cls, surface: NurbsSurface, element: TimberElement, ref_side_index: int, **kwargs) -> "FreeSurface":
        """Construct a FreeSurface processing from a patch in model coordinates.

        Parameters
        ----------
        surface
            The patch, in model coordinates. Seen from the reference side, it must not fold over itself.
        element
            The element which is milled.
        ref_side_index
            The index of the reference side the patch is milled from: the material beyond the patch, towards this
            side, is removed.

        Returns
        -------
        :class:`~compas_timber.fabrication.FreeSurface`

        """
        ref_side = element.ref_sides[ref_side_index]
        local_surface = surface.transformed(Transformation.from_frame(ref_side).inverse())
        return cls(local_surface, ref_side_index=ref_side_index, **kwargs)

    ########################################################################
    # Methods
    ########################################################################

    def apply(self, geometry, element):
        """Apply the feature to the element geometry.

        Raises
        ------
        :class:`compas_timber.errors.FeatureApplicationError`
            If nothing is left of the element.

        Returns
        -------
        :class:`compas_brep.Brep`
            The resulting geometry after processing.

        """
        volume = self.to_brep()
        # the patch is defined in the ref_side local frame, transform first to global then to element local
        volume.transform(element.modeltransformation.inverse() * Transformation.from_frame(element.ref_sides[self.ref_side_index]))
        try:
            return brep_difference_first(geometry, volume)
        except IndexError:
            raise FeatureApplicationError(volume, geometry, "Nothing is left of the element after removing the material beyond the surface.")

    def to_brep(self):
        """The volume this processing removes, in the coordinates of the reference side.

        It is the patch extruded along the normal of the reference side to beyond it: everything between the patch
        and the reference side, and a little more.

        Returns
        -------
        :class:`compas_brep.Brep`
            The solid.

        """
        z_values = [point[2] for row in self.surface.points for point in row]
        extent = max(max(z_values) - min(z_values), 1.0)
        # the copy of the patch at the far end of the extrusion clears the reference side everywhere, as the control
        # points bound the patch
        height = max(0.0, -min(z_values)) + 0.01 * extent
        try:
            solid = self._extruded(height)
        except (NotImplementedError, TypeError, ValueError, RuntimeError, AttributeError):
            # the Rhino backend extrudes curves only
            solid = self._tessellated(max(z_values) + height)
        if TOL.is_negative(solid.volume):
            solid.flip()
        return solid

    def _extruded(self, height):
        face = Brep.from_surface(self.surface).faces[0]
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="cap_ends parameter is not implemented")
            return Brep.from_extrusion(face, Vector(0, 0, height))

    def _tessellated(self, top):
        """The patch in planar pieces, its boundary extruded square to the reference side up to a plane at Z `top`."""
        grid = self._sample_grid()
        polygons = []
        for i in range(len(grid) - 1):
            for j in range(len(grid[0]) - 1):
                polygons.extend(_planar_pieces([grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]]))

        last_u, last_v = len(grid) - 1, len(grid[0]) - 1
        boundary = (
            [grid[i][0] for i in range(last_u)]
            + [grid[last_u][j] for j in range(last_v)]
            + [grid[i][last_v] for i in range(last_u, 0, -1)]
            + [grid[0][j] for j in range(last_v, 0, -1)]
        )
        boundary = [point for index, point in enumerate(boundary) if not TOL.is_allclose(point, boundary[index - 1])]
        lifted = [Point(point[0], point[1], top) for point in boundary]
        for index in range(len(boundary)):
            polygons.extend(_planar_pieces([boundary[index - 1], boundary[index], lifted[index], lifted[index - 1]]))
        polygons.extend(_planar_pieces([point for index, point in enumerate(lifted) if not TOL.is_allclose(point, lifted[index - 1])]))
        return Brep.from_polygons(polygons)

    def _sample_grid(self):
        surface = self.surface
        u_values = _samples(surface.knotvector_u, surface.degree_u, self.tessellation_count)
        v_values = _samples(surface.knotvector_v, surface.degree_v, self.tessellation_count)
        return [[surface.point_at(u, v) for v in v_values] for u in u_values]

    def scale(self, factor):
        """Scale the parameters of this processing by a given factor.

        Parameters
        ----------
        factor : float
            The scaling factor. A value of 1.0 means no scaling, while a value of 2.0 means doubling the size.

        """
        self.surface.scale(factor)


def _samples(knotvector, degree, count):
    """Parameters which sample a direction of a patch: its knots, and in between them, if it is curved, as many more as
    make `count` pieces in all."""
    knots = []
    for knot in knotvector[degree : len(knotvector) - degree]:
        if not knots or not TOL.is_close(knot, knots[-1]):
            knots.append(knot)
    spans = len(knots) - 1
    per_span = 1 if degree == 1 else max(1, int(math.ceil(float(count) / spans)))
    values = [knots[0]]
    for start, end in zip(knots[:-1], knots[1:]):
        values.extend(start + (end - start) * step / per_span for step in range(1, per_span + 1))
    return values


def _planar_pieces(points):
    """The polygon through `points`, or two triangles if it is a quadrangle which is not planar, without the pieces which
    have no area."""
    pieces = [points]
    if len(points) == 4:
        normal = Vector.from_start_end(points[0], points[1]).cross(Vector.from_start_end(points[0], points[2]))
        if normal.length < 1e-12 or abs(normal.unitized().dot(Vector.from_start_end(points[0], points[3]))) > 1e-6:
            pieces = [[points[0], points[1], points[2]], [points[0], points[2], points[3]]]
    polygons = []
    for piece in pieces:
        if len(piece) >= 3 and Polygon(piece).area > 1e-12:
            polygons.append(Polygon(piece))
    return polygons


def nurbs_surface_to_xml(surface: NurbsSurface) -> ET.Element:
    """Converts a NURBS patch to the ``Surface`` element of a BTLx ``FreeSurface``.

    The control points are written row by row along U, one row per control point along V, as the BTLx specification
    numbers them. The knot vectors are written in the reduced form, see :func:`~compas_timber.fabrication.knotvector_to_btlx`.

    Parameters
    ----------
    surface
        The patch to be converted.

    Returns
    -------
    :class:`~xml.etree.ElementTree.Element`
        The element which represents the patch.

    """
    count_u = len(surface.points)
    count_v = len(surface.points[0])
    root = ET.Element(
        "Surface",
        {"DegreeU": str(surface.degree_u), "DegreeV": str(surface.degree_v), "CountU": str(count_u), "CountV": str(count_v)},
    )
    control_points = ET.SubElement(root, "ControlPoints")
    for j in range(count_v):
        for i in range(count_u):
            _set_point_attributes(ET.SubElement(control_points, "ControlPoint"), surface.points[i][j], weight=surface.weights[i][j])
    for tag, knotvector in (("KnotsU", surface.knotvector_u), ("KnotsV", surface.knotvector_v)):
        knots = ET.SubElement(root, tag)
        knots.text = " ".join("{:.{prec}f}".format(knot, prec=BTLxWriter.NURBS_PARAM_PRECISION) for knot in knotvector_to_btlx(knotvector))
    return root


BTLxWriter.register_type_serializer(NurbsSurface.__name__, nurbs_surface_to_xml)


def nurbs_surface_from_btlx(
    points: list[Point],
    weights: list[float],
    count_u: int,
    count_v: int,
    knots_u: list[float],
    knots_v: list[float],
    degree_u: int,
    degree_v: int,
) -> NurbsSurface:
    """Creates a NURBS patch from the parameters as they appear in the ``Surface`` element of a BTLx ``FreeSurface``.

    Parameters
    ----------
    points
        The control points, row by row along U, one row per control point along V.
    weights
        The weight of each control point, in the same order.
    count_u
        The number of control points along U.
    count_v
        The number of control points along V.
    knots_u
        The knot vector along U in BTLx form, see :func:`~compas_timber.fabrication.knotvector_from_btlx`.
    knots_v
        The knot vector along V in BTLx form.
    degree_u
        The degree along U.
    degree_v
        The degree along V.

    Returns
    -------
    :class:`compas_brep.surfaces.NurbsSurface`
        The resulting patch.

    """
    if len(points) != count_u * count_v or len(weights) != len(points):
        raise ValueError("Expected {} x {} control points and weights, got {} and {}.".format(count_u, count_v, len(points), len(weights)))
    grid = [[points[j * count_u + i] for j in range(count_v)] for i in range(count_u)]
    weight_grid = [[weights[j * count_u + i] for j in range(count_v)] for i in range(count_u)]
    unique_u, multiplicities_u = _compress_knotvector(knotvector_from_btlx(knots_u))
    unique_v, multiplicities_v = _compress_knotvector(knotvector_from_btlx(knots_v))
    return NurbsSurface.from_parameters(grid, weight_grid, unique_u, unique_v, multiplicities_u, multiplicities_v, degree_u, degree_v)
