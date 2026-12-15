import warnings

from compas.data import Data
from compas.geometry import Transformation
from compas_joining.elements import PlateLike


class PlateGeometry(PlateLike, Data):
    """Deprecated: the plate geometry now lives on the plate itself, see :class:`~compas_joining.elements.PlateLike`.

    A standalone plate geometry in local space: two outlines with their edge (extension) planes.
    Use :class:`~compas_timber.elements.Plate` (``Plate(local_outline_a=..., local_outline_b=...)``) instead.

    Parameters
    ----------
    local_outline_a : :class:`~compas.geometry.Polyline`
        The outline of the A face, in local space.
    local_outline_b : :class:`~compas.geometry.Polyline`
        The outline of the B face, in local space.

    """

    treenode = None  # not part of a model

    def __init__(self, local_outline_a, local_outline_b, **kwargs):
        warnings.warn("PlateGeometry is deprecated; the plate geometry now lives on Plate (PlateLike).", DeprecationWarning, stacklevel=2)
        super(PlateGeometry, self).__init__(**kwargs)
        self._init_plate_like(local_outline_a, local_outline_b)

    @property
    def __data__(self):
        return self._plate_like_data()

    def __repr__(self):
        return "PlateGeometry(outline_a={!r}, outline_b={!r})".format(self.outline_a, self.outline_b)

    @property
    def modeltransformation(self):
        # not part of a model: model space is local space
        return Transformation()

    @property
    def length(self):
        return self.plate_dimensions[0]

    @property
    def width(self):
        return self.plate_dimensions[1]

    def compute_shape(self):
        """Applies the edge extensions and returns the solid between the outlines.

        Returns
        -------
        :class:`compas_brep.Brep`

        """
        return self.compute_plate_shape()
