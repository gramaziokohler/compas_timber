from __future__ import annotations

from typing import Optional
from typing import Union

from compas.datastructures import Mesh  # noqa: F401
from compas.geometry import Frame
from compas.geometry import Polyline
from compas.geometry import Vector
from compas.tolerance import TOL
from compas_brep import Brep  # noqa: F401
from compas_joining.base import RigidPlacement
from compas_joining.elements import PlateLike
from compas_joining.elements import global_outlines_to_local

from compas_timber.base import TimberElement
from compas_timber.base import clear_element_cache
from compas_timber.errors import FeatureApplicationError
from compas_timber.fabrication import FreeContour
from compas_timber.utils import get_plate_geometry_outlines_from_brep
from compas_timber.utils import get_polyline_normal_vector
from compas_timber.utils import polylines_from_brep_face


class Plate(PlateLike, RigidPlacement, TimberElement):
    """
    A class to represent timber plates (plywood, CLT, etc.) defined by polylines on top and bottom faces of material.

    Parameters
    ----------
    frame : :class:`~compas.geometry.Frame`, optional
        The coordinate system (frame) of this plate, relative to its parent. Defaults to worldXY.
    length : float, optional
        Length of the plate, for a rectangular plate. Not with the local outlines.
    width : float, optional
        Width of the plate, for a rectangular plate. Not with the local outlines.
    thickness : float, optional
        Thickness of the plate, for a rectangular plate. Not with the local outlines.
    local_outline_a : :class:`~compas.geometry.Polyline`, optional
        The principal outline of the plate in its local space, on the XY plane. Not with the dimensions.
    local_outline_b : :class:`~compas.geometry.Polyline`, optional
        The associated outline of the plate in its local space, parallel to `local_outline_a` in +Z.
    **kwargs : dict, optional
        Additional keyword arguments.

    Attributes
    ----------
    frame : :class:`~compas.geometry.Frame`
        The coordinate system (frame) of this plate.
    length : float
        Length of the plate.
    width : float
        Width of the plate.
    height : float
        Height of the plate (same as thickness).
    thickness : float
        Thickness of the plate.
    local_outline_a, local_outline_b : :class:`~compas.geometry.Polyline`
        The outlines of this plate in its local space, including edge extensions once applied.
    outline_a : :class:`~compas.geometry.Polyline`
        A polyline representing the principal outline of this plate in global space.
    outline_b : :class:`~compas.geometry.Polyline`
        A polyline representing the associated outline of this plate in global space.
    is_plate : bool
        Always True for plates.
    blank : :class:`~compas.geometry.Box`
        A feature-less box representing the material stock geometry to produce this plate.
    blank_length : float
        Length of the plate blank.
    features : list[:class:`~compas_timber.fabrication.BTLxProcessing`]
        List of features applied to this plate.
    key : int, optional
        Once plate is added to a model, it will have this model-wide-unique integer key.

    """

    MODEL_CACHE = TimberElement.MODEL_CACHE + PlateLike.PLATE_MODEL_CACHE + ("_outline_feature", "_opening_features")

    @property
    def __data__(self):
        data = {}
        data["frame"] = Frame.from_transformation(self.transformation)
        data.update(self._plate_like_data())
        data["features"] = [f for f in self._features if not f.is_joinery]
        data.update(self.attributes)
        return data

    def __init__(
        self,
        frame: Optional[Frame] = None,
        length: Optional[float] = None,
        width: Optional[float] = None,
        thickness: Optional[float] = None,
        local_outline_a: Optional[Polyline] = None,
        local_outline_b: Optional[Polyline] = None,
        **kwargs,
    ) -> None:
        has_outlines = local_outline_a is not None or local_outline_b is not None
        has_dims = any(x is not None for x in [length, width, thickness])
        if has_outlines and has_dims:
            raise ValueError("Plate cannot be instantiated with both local outlines and dimension arguments.")
        if not has_outlines:
            if not all(x is not None for x in [length, width, thickness]):
                raise ValueError("Plate must be instantiated with either local outlines or all of: length, width, thickness.")
            local_outline_a, local_outline_b = self.local_outlines_from_dims(length, width, thickness)
        elif local_outline_a is None or local_outline_b is None:
            raise ValueError("Plate requires both local_outline_a and local_outline_b.")
        super(Plate, self).__init__(frame=frame, **kwargs)
        self._init_plate_like(local_outline_a, local_outline_b)
        self._outline_feature = None

    def __repr__(self):
        # type: () -> str
        return "Plate(outline_a={!r}, outline_b={!r})".format(self.local_outline_a, self.local_outline_b)

    def __str__(self):
        # type: () -> str
        return "Plate {}, {} ".format(self.local_outline_a, self.local_outline_b)

    # ==========================================================================
    # Computed attributes
    # ==========================================================================

    @property
    def is_plate(self):
        return True

    @property
    def length(self):
        return self.plate_dimensions[0]

    @property
    def width(self):
        return self.plate_dimensions[1]

    @property
    def height(self):
        return self.plate_dimensions[2]

    @property
    def blank(self):
        if not self._blank:
            box = self.local_aabb()
            box.xsize += 2 * self.attributes.get("blank_extension", 0.0)
            box.ysize += 2 * self.attributes.get("blank_extension", 0.0)
            self._blank = box.transformed(self.modeltransformation)
        return self._blank

    @property
    def blank_length(self):
        return self.blank.xsize

    @property
    def features(self):
        if not self._outline_feature:
            self._outline_feature = FreeContour.from_top_bottom_and_elements(self.outline_a, self.outline_b, self, interior=False)
        return [self._outline_feature] + self._features

    @features.setter
    def features(self, features):
        # type: (list[FreeContour]) -> None
        """Sets the features of the plate."""
        self._features = features

    def reset(self):
        """Resets the element to its initial state by removing all features, extensions, and debug_info."""
        self.reset_outlines()  # removes the edge extensions
        self._features = []
        self.debug_info = []
        clear_element_cache(self)

    # ==========================================================================
    #  Implementation of abstract methods
    # ==========================================================================

    def compute_collision_mesh(self) -> Mesh:
        """Computes the collision geometry of the element.

        Returns
        -------
        :class:`compas.datastructures.Mesh`
            The collision geometry of the element.

        """
        return self.obb.to_mesh()

    def compute_elementgeometry(self, include_features: Optional[bool] = True) -> Union[Brep, Mesh]:
        """Compute the geometry of the element.

        Parameters
        ----------
        include_features : bool, optional
            If ``True``, include the features in the computed geometry.
            If ``False``, return only the plate shape.

        Returns
        -------
        :class:`compas.datastructures.Mesh` | :class:`compas.geometry.Brep`

        """

        # TODO: consider if Brep.from_curves(curves) is faster/better
        plate_geo = self.compute_plate_shape()
        if include_features:
            for feature in self._features:
                try:
                    plate_geo = feature.apply(plate_geo, self)
                except FeatureApplicationError as error:
                    self.debug_info.append(error)
        return plate_geo

    @classmethod
    def from_outlines(cls, outline_a: Polyline, outline_b: Polyline, openings: Optional[list[Polyline]] = None, orientation: Optional[Vector] = None, **kwargs):
        """
        Constructs a Plate from two polyline outlines.

        Parameters
        ----------
        outline_a : :class:`~compas.geometry.Polyline`
            A polyline representing the principal outline of the plate geometry in parent space.
        outline_b : :class:`~compas.geometry.Polyline`
            A polyline representing the associated outline of the plate geometry in parent space.
            This should have the same number of points as outline_a.
        openings : list[:class:`~compas.geometry.Polyline`], optional
            A list of openings to be added to the plate geometry.
        orientation : :class:`~compas.geometry.Vector`, optional
            A vector indicating the desired orientation of the plate's local y-axis. If None, orientation is determined from the outline.
        **kwargs : dict, optional
            Additional keyword arguments to be passed to the constructor.

        Returns
        -------
        :class:`~compas_timber.elements.Plate`
            A Plate object representing the plate geometry with the given outlines.
        """
        frame, local_outline_a, local_outline_b = global_outlines_to_local(outline_a, outline_b, orientation=orientation)
        plate = cls(frame=frame, local_outline_a=local_outline_a, local_outline_b=local_outline_b, **kwargs)
        if openings:
            for opening in openings:
                plate.add_feature(FreeContour.from_polyline_and_element(opening, plate, interior=True))
        return plate

    @classmethod
    def from_outline_thickness(
        cls, outline: Polyline, thickness: float, vector: Optional[Vector] = None, openings: Optional[list[Polyline]] = None, orientation: Optional[Vector] = None, **kwargs
    ):
        """
        Constructs a Plate from a polyline outline and a thickness.
        The outline is the top face of the plate, and the thickness is the distance to the bottom face.

        Parameters
        ----------
        outline : :class:`~compas.geometry.Polyline`
            A polyline representing the outline of the plate geometry.
        thickness : float
            The thickness of the plate geometry.
        vector : :class:`~compas.geometry.Vector`, optional
            The direction of the thickness vector. If None, the thickness vector is determined from the outline.
        openings : list[:class:`~compas.geometry.Polyline`], optional
            A list of polyline openings to be added to the plate geometry.
        orientation : :class:`~compas.geometry.Vector`, optional
            A vector indicating the desired orientation of the plate's local y-axis. If None, orientation is determined from the outline.
        **kwargs : dict, optional
            Additional keyword arguments to be passed to the constructor.

        Returns
        -------
        :class:`~compas_timber.elements.Plate`
            A Plate object representing the plate geometry with the given outline and thickness.
        """
        # this ensure the plate geometry can always be computed
        if TOL.is_zero(thickness):
            thickness = TOL.absolute

        offset_vector = get_polyline_normal_vector(outline, vector)  # gets vector perpendicular to outline
        offset_vector *= thickness
        outline_b = Polyline(outline).translated(offset_vector)
        return cls.from_outlines(outline, outline_b, openings=openings, orientation=orientation, **kwargs)

    @classmethod
    def from_face_thickness(cls, brep: Brep, thickness: float, vector: Optional[Vector] = None, orientation: Optional[Vector] = None, **kwargs):
        """Creates a plate from a single-face brep.

        Parameters
        ----------
        brep : :class:`~compas.geometry.Brep`
            A single-face brep representing the plate surface.
        thickness : float
            The thickness of the plate.
        vector : :class:`~compas.geometry.Vector`, optional
            The vector in which the plate is extruded.
        orientation : :class:`~compas.geometry.Vector`, optional
            A vector indicating the desired orientation of the plate's local y-axis. If None, orientation is determined from the outline.
        **kwargs : dict, optional
            Additional keyword arguments.
            These are passed to the :class:`~compas_timber.elements.Plate` constructor.

        Returns
        -------
        :class:`~compas_timber.elements.Plate`
            A Plate object representing the plate with the given brep face and thickness.
        """

        if len(brep.faces) > 1:
            raise ValueError("Can only use single-face breps to create a Plate. This brep has {}".format(len(brep.faces)))
        face = brep.faces[0]
        outer_polyline, inner_polylines = polylines_from_brep_face(face)
        return cls.from_outline_thickness(outer_polyline, thickness, vector=vector, openings=inner_polylines, orientation=orientation, **kwargs)

    @classmethod
    def from_brep(cls, brep: Brep, orientation: Optional[Vector] = None, **kwargs):
        """Creates a plate from a brep by automatically detecting two parallel faces.

        This method identifies the two main faces of the brep using topological analysis
        (edge counts and adjacency) and uses them as the top and bottom faces of the plate.

        Parameters
        ----------
        brep : :class:`~compas.geometry.Brep`
            The brep representing the plate geometry. Must have at least 5 faces.
        orientation : :class:`~compas.geometry.Vector`, optional
            A vector indicating the desired orientation of the plate's local y-axis. If None, orientation is determined from the outline.
        **kwargs : dict, optional
            Additional keyword arguments.
            These are passed to the :class:`~compas_timber.elements.Plate` constructor.

        Returns
        -------
        :class:`~compas_timber.elements.Plate`
            A Plate object created from the two parallel faces of the brep.
        """
        if len(brep.faces) < 5:
            raise ValueError("Brep must have at least 5 faces (2 main + 3 side for a triangular plate). This brep has {}".format(len(brep.faces)))
        outline_a, outline_b, openings = get_plate_geometry_outlines_from_brep(brep)
        return cls.from_outlines(outline_a, outline_b, openings=openings, orientation=orientation, **kwargs)
