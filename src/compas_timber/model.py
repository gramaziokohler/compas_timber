from __future__ import annotations

import warnings
from typing import List

from compas_joining.model import JointModel
from compas_joining.structural import StructuralModel
from compas_joining.structural import StructuralSegment
from compas_joining.structural import StructuralSurface
from compas_joining.structural import StructuralSurfaceLine
from compas_model.elements import Element

from compas_timber.elements import Beam
from compas_timber.elements import Plate
from compas_timber.errors import BeamJoiningError


def _warn_structural_forwarder(name):
    warnings.warn("TimberModel.{0}() is deprecated; use TimberModel.structural.{0}() instead.".format(name), DeprecationWarning, stacklevel=3)


class TimberModel(JointModel):
    """Represents a timber model containing different elements such as beams, plates and joints.

    The timber model allows expressing the hierarchy and interactions between the different elements it contains.
    All joinery (joints, joint candidates, fasteners, topology finding) is provided by
    :class:`~compas_joining.model.JointModel`; this class adds typed accessors and the structural analysis data.

    Attributes
    ----------
    beams : list[:class:`~compas_timber.elements.Beam`]
        A list of all beams assigned to this model.
    plates : list[:class:`~compas_timber.elements.Plate`]
        A list of all plates assigned to this model.
    joints : Iterable[:class:`~compas_timber.connections.Joint`]
        A view of all actual joints assigned to this model.
    joint_candidates : set[:class:`~compas_timber.connections.JointCandidate`]
        A set of all joint candidates in the model.
    unpromoted_joint_candidates : set[:class:`~compas_timber.connections.JointCandidate`]
        A set of all joint candidates in the model which have not been promoted to joints.
    fasteners : list[:class:`~compas_timber.fasteners.Fastener`]
        A list of all fasteners assigned to this model.
    structural : :class:`~compas_joining.structural.StructuralModel`
        The structural analysis data of this model (segments, surfaces and the lines connecting them).
    center_of_mass : :class:`~compas.geometry.Point`
        The calculated center of mass of the model.
    topologies :  list(dict)
        A list of JointTopology for model. dict is: {"detected_topo": detected_topo, "beam_a_key": beam_a_key, "beam_b_key":beam_b_key}
        See :class:`~compas_timber.connections.JointTopology`.
    tolerance : :class:`~compas.tolerance.Tolerance`
        The tolerance configuration used for this model. TOL if none provided.
    volume : float
        The calculated total volume of the model.

    """

    JOINING_ERROR = BeamJoiningError

    @property
    def __data__(self):
        data = super(TimberModel, self).__data__
        data["structural"] = self._structural
        return data

    @classmethod
    def __from_data__(cls, data):
        model = super(TimberModel, cls).__from_data__(data)
        structural = data.get("structural")
        if structural is not None:
            model._structural = structural
            structural.bind(model)
        return model

    def __init__(self, tolerance=None, **kwargs):
        super(TimberModel, self).__init__(tolerance=tolerance, **kwargs)
        self._topologies = []  # added to avoid calculating multiple times
        self._structural = StructuralModel(self)

    # =============================================================================
    # Attributes
    # =============================================================================

    @property
    def beams(self):
        # type: () -> List[Beam]
        return self.find_all_elements_of_type(Beam)

    @property
    def plates(self):
        # type: () -> List[Plate]
        return self.find_all_elements_of_type(Plate)

    @property
    def topologies(self):
        return self._topologies

    def set_topologies(self, topologies):
        """TODO: calculate the topologies inside the model using the ConnectionSolver."""
        self._topologies = topologies

    @property
    def structural(self):
        # type: () -> StructuralModel
        return self._structural

    def element_by_guid(self, guid):
        # type: (str) -> Element
        """DEPRECATED
        Get an element by its unique identifier.

        Parameters
        ----------
        guid : str
            The GUID of the element to retrieve.

        Returns
        -------
        :class:`~compas_model.elements.Element`
            The element with the specified GUID.

        """
        warnings.warn("element_by_guid() is deprecated;use get_element() for optional access or TimberModel[guid] for strict access.", DeprecationWarning, stacklevel=2)
        return self[guid]

    # =============================================================================
    # Elements
    # =============================================================================

    def remove_element(self, element):
        """Removes `element` from the model, with its joints, candidates and structural data."""
        super(TimberModel, self).remove_element(element)
        self._structural.remove_element_data(element)

    # =============================================================================
    # Topology
    # =============================================================================

    def connect_adjacent_beams(self, max_distance=None):
        """Connects adjacent beams in the model."""
        self.compute_topologies(self.beams, max_distance)

    def connect_adjacent_plates(self, max_distance=None):
        """Connects adjacent plates in the model.

        Parameters
        ----------
        max_distance : float, optional
            The maximum distance between plates to consider them adjacent. Default is 0.0.
        """
        self.compute_topologies(self.plates, max_distance)

    # =============================================================================
    # Structural data, stored in `self.structural`
    # Deprecated forwarders: use `model.structural.<method>` instead.
    # =============================================================================

    def create_beam_structural_segments(self, solver=None) -> None:
        """Creates structural segments for all beams in the model based on their joints.

        Same as ``model.structural.create_beam_structural_segments(solver)``.

        Parameters
        ----------
        solver : :class:`~compas_timber.structural.BeamStructuralElementSolver`, optional
            The solver to use for creating structural segments.
            If not provided, a default solver is created.

        """
        _warn_structural_forwarder("create_beam_structural_segments")
        self._structural.create_beam_structural_segments(solver)

    def add_beam_structural_segments(self, beam: Beam, segments: List[StructuralSegment]) -> None:
        """Adds structural segments to the given beam."""
        _warn_structural_forwarder("add_beam_structural_segments")
        self._structural.add_beam_structural_segments(beam, segments)

    def get_beam_structural_segments(self, beam: Beam) -> List[StructuralSegment]:
        """Returns the structural segments of the given beam."""
        _warn_structural_forwarder("get_beam_structural_segments")
        return self._structural.get_beam_structural_segments(beam)

    def remove_beam_structural_segments(self, beam: Beam) -> None:
        """Removes the structural segments of the given beam."""
        _warn_structural_forwarder("remove_beam_structural_segments")
        self._structural.remove_beam_structural_segments(beam)

    def add_structural_connector_segments(self, element_a: Element, element_b: Element, segments: List[StructuralSegment]) -> None:
        """Adds structural segments connecting two elements. The elements must interact in the model."""
        _warn_structural_forwarder("add_structural_connector_segments")
        self._structural.add_structural_connector_segments(element_a, element_b, segments)

    def get_structural_connector_segments(self, element_a: Element, element_b: Element) -> List[StructuralSegment]:
        """Returns the structural segments connecting two elements."""
        _warn_structural_forwarder("get_structural_connector_segments")
        return self._structural.get_structural_connector_segments(element_a, element_b)

    def remove_structural_connector_segments(self, element_a: Element, element_b: Element) -> None:
        """Removes the structural segments connecting two elements."""
        _warn_structural_forwarder("remove_structural_connector_segments")
        self._structural.remove_structural_connector_segments(element_a, element_b)

    def add_plate_structural_surfaces(self, plate: Plate, surfaces: List[StructuralSurface]) -> None:
        """Adds structural surfaces to the given plate."""
        _warn_structural_forwarder("add_plate_structural_surfaces")
        self._structural.add_plate_structural_surfaces(plate, surfaces)

    def get_plate_structural_surfaces(self, plate: Plate) -> List[StructuralSurface]:
        """Returns the structural surfaces of the given plate."""
        _warn_structural_forwarder("get_plate_structural_surfaces")
        return self._structural.get_plate_structural_surfaces(plate)

    def remove_plate_structural_surfaces(self, plate: Plate) -> None:
        """Removes the structural surfaces of the given plate."""
        _warn_structural_forwarder("remove_plate_structural_surfaces")
        self._structural.remove_plate_structural_surfaces(plate)

    def add_structural_surface_lines(self, element_a: Element, element_b: Element, lines: List[StructuralSurfaceLine]) -> None:
        """Adds structural surface lines connecting two elements. The elements must interact in the model."""
        _warn_structural_forwarder("add_structural_surface_lines")
        self._structural.add_structural_surface_lines(element_a, element_b, lines)

    def get_structural_surface_lines(self, element_a: Element, element_b: Element) -> List[StructuralSurfaceLine]:
        """Returns the structural surface lines connecting two elements."""
        _warn_structural_forwarder("get_structural_surface_lines")
        return self._structural.get_structural_surface_lines(element_a, element_b)

    def remove_structural_surface_lines(self, element_a: Element, element_b: Element) -> None:
        """Removes the structural surface lines connecting two elements."""
        _warn_structural_forwarder("remove_structural_surface_lines")
        self._structural.remove_structural_surface_lines(element_a, element_b)

    def connector_segment_items(self):
        """Yields ``(element_a, element_b, segments)`` for every element pair with connector segments."""
        _warn_structural_forwarder("connector_segment_items")
        return self._structural.connector_segment_items()

    def surface_line_items(self):
        """Yields ``(element_a, element_b, lines)`` for every element pair with surface lines."""
        _warn_structural_forwarder("surface_line_items")
        return self._structural.surface_line_items()
