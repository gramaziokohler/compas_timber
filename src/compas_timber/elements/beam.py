from compas.geometry import Line
from compas_brep import Brep
from compas_joining.elements import BeamLike

from compas_timber.base import TimberElement
from compas_timber.errors import FeatureApplicationError


class Beam(BeamLike, TimberElement):
    """
    A class to represent timber beams (studs, slats, etc.) with rectangular cross-sections.

    Parameters
    ----------
    frame : :class:`compas.geometry.Frame`
        The frame representing the beam's local coordinate system in its hierarchical context:
        Origin is located at the starting point of the centerline.
        x-axis corresponds to the centerline (major axis), usually also the fibre direction in solid wood beams.
        y-axis corresponds to the width of the cross-section, usually the smaller dimension.
        z-axis corresponds to the height of the cross-section, usually the larger dimension.
    length : float
        Length of the beam
    width : float
        Width of the cross-section
    height : float
        Height of the cross-section

    Attributes
    ----------
    transformation : :class:`~compas.geometry.Transformation`
        The transformation matrix representing the beam's local coordinate system in its hierarchical context.
        This is the internal interface for the constructor `frame` parameter.
    frame : :class:`~compas.geometry.Frame`
        The coordinate system (frame) of this beam in model space.
        This property may be different from the constructor parameter if the beam belongs to a model hierarchy.
    length : float
        Length of the beam.
    width : float
        Width of the cross-section
    height : float
        Height of the cross-section
    shape : :class:`~compas.geometry.Box`
        A feature-less box representing the parametric geometry of this beam in global coordinates.
    blank : :class:`~compas.geometry.Box`
        A feature-less box representing the material stock geometry to produce this beam in global coordinates.
        Compared to `shape`, this box includes any extensions added to the beam.
    blank_length : float
        The length of the blank including any extensions added to the beam.
    centerline : :class:`~compas.geometry.Line`
        A line representing the centerline of this beam.
    ref_frame : :class:`~compas.geometry.Frame`
        Reference frame for machining processings according to BTLx standard.
    ref_sides : tuple(:class:`~compas.geometry.Frame`)
        A tuple containing the 6 frames representing the sides of the beam according to BTLx standard.
    ref_edges : tuple(:class:`~compas.geometry.Line`)
        A tuple containing the 4 lines representing the long edges of the beam according to BTLx standard.
    aabb : :class:`~compas.geometry.Box`
        An axis aligned bounding box of this beam.
    obb : :class:`~compas.geometry.Box`
        An oriented bounding box of this beam.


    """

    MODEL_CACHE = TimberElement.MODEL_CACHE + BeamLike.BEAM_MODEL_CACHE

    @property
    def __data__(self):
        data = super(Beam, self).__data__
        data["length"] = self.length
        data["width"] = self.width
        data["height"] = self.height
        return data

    def __init__(self, frame, length, width, height, **kwargs):
        super(Beam, self).__init__(frame=frame, **kwargs)
        self.length = length
        self.width = width
        self.height = height
        self._init_beam_like()

    def __repr__(self):
        # type: () -> str
        return "Beam(frame={!r}, length={}, width={}, height={})".format(self.frame, self.length, self.width, self.height)

    def __str__(self):
        return "Beam {:.3f} x {:.3f} x {:.3f} at {}".format(
            self.width,
            self.height,
            self.length,
            self.frame,
        )

    @property
    def is_beam(self):
        return True

    # ==========================================================================
    # Implementations of abstract methods
    # ==========================================================================

    def compute_elementgeometry(self, include_features=True):
        # type: (bool) -> compas.geometry.Brep
        """Compute the geometry of the element in local coordinates.

        Parameters
        ----------
        include_features : bool, optional
            If True, the features should be included in the element geometry.

        Returns
        -------
        :class:`compas.geometry.Brep`

        Raises
        ------
        :class:`compas_timber.errors.FeatureApplicationError`
            If there is an error applying features to the element.

        """
        geometry = Brep.from_box(self.blank.transformed(self.transformation_to_local()))
        if include_features:
            for feature in self.features:
                try:
                    geometry = feature.apply(geometry, self)
                except FeatureApplicationError as error:
                    self.debug_info.append(error)
        return geometry

    # ==========================================================================
    # Alternative constructors
    # ==========================================================================

    @classmethod
    def from_centerline(cls, centerline, width, height, z_vector=None, **kwargs):
        """Define the beam from its centerline.

        Parameters
        ----------
        centerline : :class:`~compas.geometry.Line`
            The centerline of the beam to be created.
        width : float
            Width of the cross-section.
        height : float
            Height of the cross-section.
        z_vector : :class:`~compas.geometry.Vector`
            A vector indicating the height direction (z-axis) of the cross-section.
            Defaults to WorldZ or WorldX depending on the centerline's orientation.

        Returns
        -------
        :class:`~compas_timber.elements.Beam`

        """
        frame, length = cls.frame_from_centerline(centerline, z_vector)
        return cls(frame, length, width, height, **kwargs)

    @classmethod
    def from_endpoints(cls, point_start, point_end, width, height, z_vector=None, **kwargs):
        """Creates a Beam from the given endpoints.

        Parameters
        ----------
        point_start : :class:`~compas.geometry.Point`
            The start point of a centerline
        point_end : :class:`~compas.geometry.Point`
            The end point of a centerline
        width : float
            Width of the cross-section.
        height : float
            Height of the cross-section.
        z_vector : :class:`~compas.geometry.Vector`
            A vector indicating the height direction (z-axis) of the cross-section.
            Defaults to WorldZ or WorldX depending on the centerline's orientation.

        Returns
        -------
        :class:`~compas_timber.elements.Beam`

        """
        line = Line(point_start, point_end)
        return cls.from_centerline(line, width, height, z_vector, **kwargs)

    @classmethod
    def from_box(cls, box, **kwargs):
        """Define the beam from a box.

        Parameters
        ----------
        box : :class:`~compas.geometry.Box`
            A box whose dimensions and orientation define the beam.
            The box's x-axis is taken as the beam's centerline direction (length),
            y-axis as the width direction, and z-axis as the height direction.

        Returns
        -------
        :class:`~compas_timber.elements.Beam`

        """
        frame, length, width, height = cls.frame_from_box(box)
        return cls(frame, length, width, height, **kwargs)
