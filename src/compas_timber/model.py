from __future__ import annotations

import warnings
from itertools import combinations
from typing import Iterable
from typing import List
from typing import cast

from compas.geometry import Point
from compas.geometry import Transformation
from compas.tolerance import TOL
from compas_model.elements import Element
from compas_model.models import Model

from compas_timber.base import clear_model_cache
from compas_timber.connections import ConnectionSolver
from compas_timber.connections import Joint
from compas_timber.connections import JointCandidate
from compas_timber.connections import get_connection_candidate
from compas_timber.elements import Beam
from compas_timber.elements import Layer
from compas_timber.elements import Panel
from compas_timber.elements import Plate
from compas_timber.errors import BeamJoiningError
from compas_timber.errors import FastenerApplicationError
from compas_timber.errors import FeatureApplicationError
from compas_timber.fasteners import Fastener
from compas_timber.structural import BeamStructuralElementSolver
from compas_timber.structural import StructuralSegment
from compas_timber.structural import StructuralSurface
from compas_timber.structural import StructuralSurfaceLine


class TimberModel(Model):
    """Represents a timber model containing different elements such as panels, beams and joints.

    The timber model allows expressing the hierarchy and interactions between the different elements it contains.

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
    panels : list[:class:`~compas_timber.elements.Panel`]
        A list of all panels assigned to this model.
    layers : list[:class:`~compas_timber.elements.Layer`]
        A list of all layers assigned to this model.
    fasteners : list[:class:`~compas_timber.fasteners.Fastener`]
        A list of all fasteners assigned to this model.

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

    _TIMBER_GRAPH_EDGE_ATTRIBUTES = {"joints": None, "candidates": None, "structural_segments": None, "structural_surface_lines": None}
    _TIMBER_GRAPH_NODE_ATTRIBUTES = {"structural_segments": None, "structural_surfaces": None}

    @property
    def __data__(self):
        data = super().__data__
        data["joints"] = self._joints
        # Fasteners are now regular elements in the model tree, so they serialize with the rest of the elements.
        return data

    @classmethod
    def __from_data__(cls, data):
        model = super().__from_data__(data)
        joints_data = data["joints"]
        for guid_str, joint in joints_data.items():
            model._joints[guid_str] = joint

        for joint in model._joints.values():
            joint.restore_elements_from_keys(model)

        for fastener in model.fasteners:
            for part in fastener.all_parts:
                part.restore_elements_from_keys(model)
        for candidate in model.joint_candidates:
            candidate.restore_elements_from_keys(model)

        model._restore_structural_surface_parents()

        return model

    def _restore_structural_surface_parents(self):
        # Structural surfaces and surface lines serialize their parents by guid only, to avoid embedding
        # the plates (and surfaces) a second time. Restore the references after deserialization.
        surfaces_by_guid = {}
        for plate in self.plates:
            for surface in self.get_plate_structural_surfaces(plate):
                surface.parent_plate = plate
                surfaces_by_guid[str(surface.guid)] = surface

        for edge in self._graph.edges():
            for line in self._graph.edge_attribute(edge, "structural_surface_lines") or []:
                if line.parent_plate is None and line.parent_plate_guid in self._elements:
                    line.parent_plate = self._elements[line.parent_plate_guid]
                if line.parent_surface is None and line.parent_surface_guid in surfaces_by_guid:
                    line.parent_surface = surfaces_by_guid[line.parent_surface_guid]

    def __init__(self, tolerance=None, **kwargs):
        super(TimberModel, self).__init__()
        self._joints = {}
        self._topologies = []  # added to avoid calculating multiple times
        self._tolerance = tolerance or TOL
        self._graph.update_default_edge_attributes(**self._TIMBER_GRAPH_EDGE_ATTRIBUTES)
        self._graph.update_default_node_attributes(**self._TIMBER_GRAPH_NODE_ATTRIBUTES)

    def __str__(self):
        # type: () -> str
        return "TimberModel ({}) with {} elements(s) and {} joint(s).".format(str(self.guid), len(list(self.elements())), len(list(self.joints)))

    # =============================================================================
    # Attributes
    # =============================================================================

    @property
    def tolerance(self):
        # type: () -> Tolerance
        return self._tolerance

    @property
    def beams(self):
        # type: () -> List[Beam]
        return self.find_all_elements_of_type(Beam)

    @property
    def plates(self):
        # type: () -> List[Plate]
        return self.find_all_elements_of_type(Plate)

    @property
    def panels(self):
        # type: () -> List[Panel]
        return self.find_all_elements_of_type(Panel)

    @property
    def layers(self):
        # type: () -> List[Layer]
        return self.find_all_elements_of_type(Layer)

    @property
    def fasteners(self):
        # type: () -> List[Fastener]
        return self.find_all_elements_of_type(Fastener)

    @property
    def joints(self) -> Iterable[Joint]:
        return self._joints.values()

    @property
    def joint_candidates(self) -> Iterable[JointCandidate]:
        candidates = set()
        for edge in self._graph.edges():
            edge_candidate = self._graph.edge_attribute(edge, "candidates")
            if edge_candidate is not None:
                candidates.add(edge_candidate)
        return candidates

    @property
    def unpromoted_joint_candidates(self) -> set[JointCandidate]:
        unpromoted = set()
        for edge in self._graph.edges():
            edge_candidate = self._graph.edge_attribute(edge, "candidates")
            edge_joint = self._graph.edge_attribute(edge, "joints")
            if edge_candidate is not None and edge_joint is None:
                unpromoted.add(edge_candidate)
        return unpromoted

    @property
    def topologies(self):
        return self._topologies

    @property
    def center_of_mass(self):
        # type: () -> Point
        total_vol = 0
        total_position = Point(0, 0, 0)

        for element in self.elements():
            vol = element.obb.volume  # TODO: include material density...? this uses volume as proxy for mass, which assumes all parts have equal density
            point = element.obb.frame.point
            total_vol += vol
            total_position += point * vol

        return Point(*total_position) * (1.0 / total_vol)

    @property
    def volume(self):
        # type: () -> float
        return sum([element.obb.volume for element in self.elements()])

    # =============================================================================
    # Elements
    # =============================================================================

    def get_element(self, guid):
        # type: (str) -> Element | None
        """Get an element by its unique identifier.

        Parameters
        ----------
        guid : str
            The GUID of the element to retrieve.

        Returns
        -------
        :class:`~compas_model.elements.Element` or None
            The element with the specified GUID.
            None if an element with this GUID is not in the Model.

        """
        return self._elements.get(guid)

    def __getitem__(self, guid):
        # type: (str) -> Element
        """Get an element by its unique identifier.

        Parameters
        ----------
        guid : str
            The GUID of the element to retrieve.

        Returns
        -------
        :class:`~compas_model.elements.Element`
            The element with the specified GUID.

        """
        return self._elements[guid]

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
    # Groups
    # =============================================================================

    def has_group(self, group_element):
        # type: (TimberElement) -> bool
        """Check if a group with `group_element` exists in the model.

        Parameters
        ----------
        group_element : class:`~compas_timber.elements.TimberElement`
            The group element to check for existence.

        Returns
        -------
        bool
            True if the group element exists in the model.
        """
        return self.has_element(group_element)

    def get_elements_in_group(self, group_element, filter_=None):
        """Get all elements in a group element.

        TODO: upstream this to compas_model

        Parameters
        ----------
        group_element : :class:`~compas_timber.elements.TimberElement`
            The group element to query.
        filter_ : callable, optional
            A filter function to apply to the elements.

        Returns
        -------
        Generator[:class:`~compas_timber.elements.TimberElement`]
            A generator of elements in the group.

        """
        # type: (TimberElement, callable | None) -> Generator[TimberElement, None, None]
        if not self.has_group(group_element):
            raise ValueError("Group {} not found in model.".format(group_element.name))

        filter_ = filter_ or (lambda _: True)
        elements = group_element.children
        return filter(filter_, elements)

    # =============================================================================
    # Interactions
    # =============================================================================

    def _safely_get_edge_attribute(self, node_pair, attribute):
        results = []
        node_a, node_b = node_pair
        try:
            attr_value = self._graph.edge_attribute((node_a, node_b), attribute)
            if attr_value:
                results.append(attr_value)
        except KeyError:
            pass
        try:
            attr_value = self._graph.edge_attribute((node_b, node_a), attribute)
            if attr_value:
                results.append(attr_value)
        except KeyError:
            pass
        return results

    def get_joint(self, element_a, element_b):
        # type: (Element, Element) -> Joint | None
        """Get the joint instance that joins two given elements, if any.

        Parameters
        ----------
        element_a : :class:`~compas_model.elements.Element`
            The first element.
        element_b : :class:`~compas_model.elements.Element`
            The second element.

        Returns
        -------
        :class:`~compas_timber.connections.Joint` or None
            The joint connecting the two elements, or None if they are not joined.
        """
        joint_guids = self._safely_get_edge_attribute((element_a.graphnode, element_b.graphnode), "joints")
        for guid in joint_guids:
            if guid in self._joints:
                return self._joints[guid]
        return None

    def get_joints_for_element(self, element) -> List[Joint]:
        """Get all joints for a given element.

        Parameters
        ----------
        element : :class:`~compas_model.elements.Element`
            The element to query.

        Returns
        -------
        list[:class:`~compas_timber.connections.Joint`]
            A list of joints for the given element.
        """
        neighbors = self._graph.neighbors(element.graphnode)
        result = []
        for nbr in neighbors:
            joint_guids = self._safely_get_edge_attribute((element.graphnode, nbr), "joints")
            result.extend([self._joints[guid] for guid in joint_guids if guid in self._joints])
        return result

    def get_candidates_for_element(self, element) -> List[JointCandidate]:
        """Get all joint candidates for a given element.

        Parameters
        ----------
        element : :class:`~compas_model.elements.Element`
            The element to query.

        Returns
        -------
        list[:class:`~compas_timber.connections.JointCandidate`]
            A list of joint candidates for the given element.
        """
        neighbors = self._graph.neighbors(element.graphnode)
        result = []
        for nbr in neighbors:
            candidates = self._safely_get_edge_attribute((element.graphnode, nbr), "candidates")
            result.extend(candidates)
        return result

    def get_interactions_for_element(self, element):
        # type: (Element) -> List[Interaction]
        """Get all interactions (joints and candidates) for a given element.

        Parameters
        ----------
        element : :class:`~compas_model.elements.Element`
            The element to query.

        Returns
        -------
        list[:class:`~compas_model.interactions.Interaction`]
            A list of interactions for the given element.
        """
        result = self.get_joints_for_element(element)
        result.extend(self.get_candidates_for_element(element))
        return result

    def add_joint(self, joint):
        # type: (Joint) -> None
        """Add a joint object to the model.

        Parameters
        ----------
        joint : :class:`~compas_timber.connections.joint`
            An instance of a Joint class.
        """
        # explicitly remove old joint instances between the same elements.
        # This ensures that the joint being removed clears its features from the elements
        # before the new is added, which will add its own features to the elements.
        # NOTE: in the case where a 2 element joint is added between elements previously in a 3+ element joint, one or more elements will be left unconnected.
        for pair in combinations(joint.elements, 2):
            old = self.get_joint(pair[0], pair[1])
            if old:
                self.remove_joint(old)

        joint_guid = str(joint.guid)
        self._joints[joint_guid] = joint
        self.add_elements(joint.generated_elements)
        for interaction in joint.interactions:
            element_a, element_b = interaction
            edge = self.add_interaction(element_a, element_b)
            self._graph.edge_attribute(edge, "joints", value=joint_guid)

    def get_candidate(self, element_a, element_b):
        # type: (Element, Element) -> JointCandidate | None
        """Get the joint candidate that joins two given elements, if any.

        Parameters
        ----------
        element_a : :class:`~compas_model.elements.Element`
            The first element.
        element_b : :class:`~compas_model.elements.Element`
            The second element.

        Returns
        -------
        :class:`~compas_timber.connections.JointCandidate` or None
            The joint candidate connecting the two elements, or None if they are not connected by one.
        """
        candidates = self._safely_get_edge_attribute((element_a.graphnode, element_b.graphnode), "candidates")
        return candidates[0] if candidates else None

    def add_joint_candidate(self, candidate):
        # type: (JointCandidate) -> None
        """Add a joint candidate to the model.

        Unlike actual joints (tracked in `self._joints`), candidates are stored only on the graph edge, under
        the "candidates" attribute, separate from actual joints which are stored under the "joints" attribute.
        Since a candidate always connects exactly two elements, this is enough to look it up again without a
        separate registry.

        Parameters
        ----------
        candidate : :class:`~compas_timber.connections.JointCandidate`
            An instance of a JointCandidate class.
        """
        for interaction in candidate.interactions:
            element_a, element_b = interaction
            edge = (element_a.graphnode, element_b.graphnode)
            if edge not in self._graph.edges():
                self._graph.add_edge(*edge)

            # this is how joints and candidates co-exist on the same edge, they are stored under different attributes
            # (``joints`` vs. ``candidates``)
            self._graph.edge_attribute(edge, "candidates", candidate)

    def add_fastener(self, fastener, elements: list):
        """
        Adds a fastener to the model.

        The fastener is added to the model as a regular element. Its parts are added as children of the fastener in the
        model tree. A reference to the fastener (its guid) is stored under the "fasteners" attribute on the edge(s)
        connecting the specified elements. If two elements are not yet connected by an edge, a new edge is created.

        Parameters
        ----------

        fastener : :class:`~compas_timber.fasteners.Fastener`
            The fastener to be added to the model and connecting the elements.
        elements : list[:class:`~compas_timber.elements.Element`]
            The elements to be connected by the fastener.

        """
        # 1: add the fastener and its (staged) part subtree to the model tree
        # parts may be nested (a part can own child parts), so the staged subtree is added depth-first, each part
        # becoming a child of its parent.
        staged_parts = list(fastener.parts)
        self.add_element(fastener)
        for part in staged_parts:
            self._add_staged_part_subtree(part, fastener)

        fastener_guid = str(fastener.guid)

        # 2: reference the fastener on the edge(s) connecting the elements it fastens
        # (this is how the fastener sits on the beam-beam edge alongside the joint)
        for ia, element_a in enumerate(elements):
            for ib, element_b in enumerate(elements):
                if element_a is element_b or ia < ib:
                    continue
                interaction = self.has_interaction(element_a, element_b)
                if interaction:
                    edge = (element_a.graphnode, element_b.graphnode)
                    if not self._graph.has_edge(edge):
                        edge = (element_b.graphnode, element_a.graphnode)

                else:
                    edge = self.add_interaction(element_a, element_b)

                edge_fasteners = list(self._graph.edge_attribute(edge, "fasteners") or [])
                edge_fasteners.append(fastener_guid)
                self._graph.edge_attribute(edge, "fasteners", value=edge_fasteners)

    def _add_staged_part_subtree(self, part, parent):
        """Recursively add a staged fastener part and its staged children to the model tree.

        The staged children must be captured before ``part`` is added to the model, because adding it flips
        ``part.parts`` from the staging list to the (still empty) tree children.
        """
        staged_children = list(part.parts)
        self.add_element(part, parent=parent)
        for child in staged_children:
            self._add_staged_part_subtree(child, part)

    def add_structural_connector_segments(self, element_a: Element, element_b: Element, segments: List[StructuralSegment]) -> None:
        """Adds structural segments to the interaction (edge) between two elements.

        Notes
        -----
        Normally, this method shouldn't be called directy. Use :meth:`create_beam_structural_segments` when possible to add structural segments.

        Parameters
        ----------
        element_a : :class:`~compas_timber.elements.TimberElement`
            The first element.
        element_b : :class:`~compas_timber.elements.TimberElement`
            The second element.
        segments : list[:class:`~compas_timber.structural.StructuralSegment`]
            The structural segments to add.
        """
        edge = (element_a.graphnode, element_b.graphnode)
        if edge not in self._graph.edges():
            edge = (element_b.graphnode, element_a.graphnode)
            if edge not in self._graph.edges():
                raise ValueError("Interaction between elements {} and {} does not exist in the model.".format(element_a.name, element_b.name))

        existing_segments = self._graph.edge_attribute(edge, "structural_segments") or []
        existing_segments.extend(segments)
        self._graph.edge_attribute(edge, "structural_segments", existing_segments)

    def get_structural_connector_segments(self, element_a: Element, element_b: Element) -> List[StructuralSegment]:
        """Gets the structural segments assigned to the interaction between two elements.

        Parameters
        ----------
        element_a : :class:`~compas_timber.elements.TimberElement`
            The first element.
        element_b : :class:`~compas_timber.elements.TimberElement`
            The second element.

        Returns
        -------
        list[:class:`~compas_timber.structural.StructuralSegment`]
            The structural segments assigned to the interaction.
        """
        edge = (element_a.graphnode, element_b.graphnode)
        if edge not in self._graph.edges():
            edge = (element_b.graphnode, element_a.graphnode)
            if edge not in self._graph.edges():
                return []

        return self._graph.edge_attribute(edge, "structural_segments") or []

    def remove_structural_connector_segments(self, element_a: Element, element_b: Element) -> None:
        """Removes all structural segments assigned to the interaction between two elements.

        Parameters
        ----------
        element_a : :class:`~compas_timber.elements.TimberElement`
            The first element.
        element_b : :class:`~compas_timber.elements.TimberElement`
            The second element.
        """
        edge = (element_a.graphnode, element_b.graphnode)
        if edge in self._graph.edges():
            self._graph.unset_edge_attribute(edge, "structural_segments")

    def add_beam_structural_segments(self, beam: Beam, segments: List[StructuralSegment]) -> None:
        """Adds a structural segment to the model node corresponding to the given beam.

        Notes
        -----
        Normally, this method shouldn't be called directy. Use :meth:`create_beam_structural_segments` when possible to add structural segments.

        Parameters
        ----------
        beam : :class:`~compas_timber.elements.Beam`
            The beam to which the structural segments belong.
        segments : list[:class:`~compas_timber.structural.StructuralSegment`]
            The structural segments to add.
        """
        node = beam.graphnode
        existing_segments = cast(List[StructuralSegment], self._graph.node_attribute(node, "structural_segments")) or []
        existing_segments.extend(segments)
        self._graph.node_attribute(node, "structural_segments", existing_segments)

    def get_beam_structural_segments(self, beam: Beam) -> List[StructuralSegment]:
        """Gets the structural segments assigned to the given beam.

        Parameters
        ----------
        beam : :class:`~compas_timber.elements.Beam`
            The beam whose structural segments to retrieve.

        Returns
        -------
        list[:class:`~compas_timber.structural.StructuralSegment`]
            The structural segments assigned to the beam.
        """
        segments = cast(List[StructuralSegment], self._graph.node_attribute(beam.graphnode, "structural_segments"))
        return segments or []

    def add_plate_structural_surfaces(self, plate: Plate, surfaces: List[StructuralSurface]) -> None:
        """Adds structural surfaces to the model node corresponding to the given plate.

        Notes
        -----
        Normally, this method shouldn't be called directly. Use :class:`~compas_timber.structural.PlateStructuralElementSolver` to add structural surfaces.

        Parameters
        ----------
        plate : :class:`~compas_timber.elements.Plate`
            The plate to which the structural surfaces belong.
        surfaces : list[:class:`~compas_timber.structural.StructuralSurface`]
            The structural surfaces to add.
        """
        node = plate.graphnode
        existing_surfaces = cast(List[StructuralSurface], self._graph.node_attribute(node, "structural_surfaces")) or []
        existing_surfaces.extend(surfaces)
        self._graph.node_attribute(node, "structural_surfaces", existing_surfaces)

    def get_plate_structural_surfaces(self, plate: Plate) -> List[StructuralSurface]:
        """Gets the structural surfaces assigned to the given plate.

        Parameters
        ----------
        plate : :class:`~compas_timber.elements.Plate`
            The plate whose structural surfaces to retrieve.

        Returns
        -------
        list[:class:`~compas_timber.structural.StructuralSurface`]
            The structural surfaces assigned to the plate.
        """
        surfaces = cast(List[StructuralSurface], self._graph.node_attribute(plate.graphnode, "structural_surfaces"))
        return surfaces or []

    def remove_plate_structural_surfaces(self, plate: Plate) -> None:
        """Removes the structural surfaces assigned to the given plate.

        Parameters
        ----------
        plate : :class:`~compas_timber.elements.Plate`
            The plate whose structural surfaces to remove.
        """
        # not node_attribute(..., None): a value of None makes that a read
        self._graph.unset_node_attribute(plate.graphnode, "structural_surfaces")

    def add_structural_surface_lines(self, element_a: Element, element_b: Element, lines: List[StructuralSurfaceLine]) -> None:
        """Adds structural surface lines to the interaction (edge) between two elements.

        Notes
        -----
        Normally, this method shouldn't be called directly. Use :class:`~compas_timber.structural.PlateStructuralElementSolver` to add structural surface lines.

        Parameters
        ----------
        element_a : :class:`~compas_timber.elements.TimberElement`
            The first element.
        element_b : :class:`~compas_timber.elements.TimberElement`
            The second element.
        lines : list[:class:`~compas_timber.structural.StructuralSurfaceLine`]
            The structural surface lines to add.
        """
        edge = (element_a.graphnode, element_b.graphnode)
        if edge not in self._graph.edges():
            edge = (element_b.graphnode, element_a.graphnode)
            if edge not in self._graph.edges():
                raise ValueError("Interaction between elements {} and {} does not exist in the model.".format(element_a.name, element_b.name))

        existing_lines = cast(List[StructuralSurfaceLine], self._graph.edge_attribute(edge, "structural_surface_lines")) or []
        existing_lines.extend(lines)
        self._graph.edge_attribute(edge, "structural_surface_lines", existing_lines)

    def remove_structural_surface_lines(self, element_a: Element, element_b: Element) -> None:
        """Removes the structural surface lines from the interaction (edge) between two elements.

        Parameters
        ----------
        element_a : :class:`~compas_timber.elements.TimberElement`
            The first element.
        element_b : :class:`~compas_timber.elements.TimberElement`
            The second element.
        """
        edge = (element_a.graphnode, element_b.graphnode)
        if edge not in self._graph.edges():
            edge = (element_b.graphnode, element_a.graphnode)
        if edge in self._graph.edges():
            self._graph.unset_edge_attribute(edge, "structural_surface_lines")

    def remove_beam_structural_segments(self, beam: Beam) -> None:
        """Removes all structural segments assigned to the given beam.

        Parameters
        ----------
        beam : :class:`~compas_timber.elements.Beam`
            The beam whose structural segments to remove.
        """
        self._graph.unset_node_attribute(beam.graphnode, "structural_segments")

    def remove_joint_candidate(self, candidate):
        # type: (JointCandidate) -> None
        """Removes this joint candidate from the model.

        Parameters
        ----------
        candidate : :class:`~compas_timber.connections.JointCandidate`
            The joint candidate to remove.
        """
        for interaction in candidate.interactions:
            element_a, element_b = interaction
            edge = (element_a.graphnode, element_b.graphnode)

            if edge in self._graph.edges():
                stored_candidate = self._graph.edge_attribute(edge, "candidates")
                if stored_candidate is candidate:
                    self._graph.unset_edge_attribute(edge, "candidates")

            if not self._is_remaining_attrs_on_edge(edge):
                # if there's no other timber related attributes on that edge, then remove the edge as well
                super().remove_interaction(element_a, element_b)

    def remove_joint(self, joint):
        # type: (Joint) -> None
        """Removes this joint object from the model.

        Parameters
        ----------
        joint : :class:`~compas_timber.connections.Joint`
            The joint to remove.

        """
        # clear the features of the joint before removing it from the model, to avoid leaving any features on the elements that are no longer part of a joint
        joint.clear_features()
        joint.clear_extensions()

        self._joints.pop(str(joint.guid), None)
        for interaction in joint.interactions:
            element_a, element_b = interaction
            self.remove_interaction(element_a, element_b)
        for element in joint.generated_elements:
            self.remove_element(element)
        joint.reset_location()

    def detach_joint(self, joint):
        # type: (Joint) -> None
        """Removes this joint object from the model and returns it without removing features or extensions from elements.

        Parameters
        ----------
        joint : :class:`~compas_timber.connections.Joint`
            The joint to remove.

        Returns
        -------
        :class:`~compas_timber.connections.Joint`
            The joint that was removed from the model.

        """

        self._joints.pop(str(joint.guid), None)
        for interaction in joint.interactions:
            element_a, element_b = interaction
            self.remove_interaction(element_a, element_b)
        for element in joint.generated_elements:
            self.remove_element(element)
        joint.reset_location()
        return joint

    def remove_interaction(self, a, b, _=None):
        """Remove the interaction between two elements.

        Extends :meth:`Model.remove_interaction` to not remove the edge if there are still other timber related attribute on the same edge.

        Parameters
        ----------
        a : :class:`TimberElement`
        b : :class:`TimberElement`

        Returns
        -------
        None

        """
        edge = (a.graphnode, b.graphnode)
        if edge not in self._graph.edges():
            return

        self._graph.unset_edge_attribute(edge, "joints")

        if not self._is_remaining_attrs_on_edge(edge):
            # if there's no other timber related attributes on that edge, then remove the edge as well
            super().remove_interaction(a, b)

    def add_element(self, element, parent=None, material=None, keep_world_placement=False):
        """Add an element to the model.

        Parameters
        ----------
        element : :class:`~compas_model.elements.Element`
            The element to add.
        parent : :class:`~compas_model.elements.Element`, optional
            The parent element. The element's `transformation` is relative to it.
        material : :class:`~compas_model.materials.Material`, optional
            A material already added to the model.
        keep_world_placement : bool, optional
            If True, `element` is taken to be placed in world coordinates and its `transformation` is converted
            to be relative to `parent` (or to the model), so it stays where it is.
            If False (default), its `transformation` is used as is, i.e. already relative to `parent`.

        Returns
        -------
        :class:`~compas_model.elements.Element`

        """
        if keep_world_placement:
            reference = parent.modeltransformation if parent else self.transformation
            if reference:
                element.transformation = reference.inverted() * (element.transformation or Transformation())
        super().add_element(element, parent=parent, material=material)
        # the element's model transformation now composes with its new ancestors'
        clear_model_cache(element)
        return element

    def remove_element(self, element):
        # compas_model.Model removes the interactions and edges connected to the element,
        # but joints are stored in a separate dict, so we remove those explicitly first.
        # JointCandidates are stored directly on edges, removing them handled by compas_model.model.remove_element()
        for joint in self.get_joints_for_element(element):
            self.remove_joint(joint)
        return super().remove_element(element)

    def _is_remaining_attrs_on_edge(self, edge):
        # returns True if any TimeberModel attributes are left on edge
        for attr in self._TIMBER_GRAPH_EDGE_ATTRIBUTES:
            if self._graph.edge_attribute(edge, attr):
                return True
        return False

    # =============================================================================
    # Other Methods
    # =============================================================================

    def transform(self, transformation):
        """Transform the model and clear the model-space caches of all elements."""
        super().transform(transformation)
        for node in self.tree.root.children:
            clear_model_cache(node.element)

    def set_topologies(self, topologies):
        """TODO: calculate the topologies inside the model using the ConnectionSolver."""
        self._topologies = topologies

    def process_joinery(self, joints_to_process=None, stop_on_first_error=False):
        """Process the joinery of the model. This methods checks the feasibility of the joints and instructs all joints to add their extensions and features.

        The sequence is important here since the feature parameters must be calculated based on the extended blanks.
        For this reason, the first iteration will only extend the beams, and the second iteration will add the features.

        Parameters
        ----------
        stop_on_first_error : bool, optional
            If True, the method will raise an exception on the first error it encounters. Default is False.

        Returns
        -------
        list[:class:`~compas_timber.errors.BeamJoiningError`]
            A list of errors that occurred during the joinery process.

        """
        errors = []
        joints = joints_to_process if joints_to_process is not None else self.joints

        for joint in joints:
            joint.clear_extensions()
            joint.clear_features()

        for joint in joints:
            try:
                joint.check_elements_compatibility(joint.elements)  # TODO: is this necessary here? This should be done at joint creation.
                joint.add_extensions()
            except BeamJoiningError as bje:
                errors.append(bje)
                if stop_on_first_error:
                    raise bje

        for joint in joints:
            try:
                joint.add_features()
            except BeamJoiningError as bje:
                errors.append(bje)
                if stop_on_first_error:
                    raise bje
            # TODO: should we be handling the BTLxProcessing application errors differently?
            # TODO: Maybe a ProcessingApplicationError raised for the processing(s) that failed when adding the features to the elements?
            # TODO: This would allow us to catch the processing that failed with the necessary info, while applying the rest of the required by the joint processings that were sucessfull.  # noqa: E501
            except ValueError as ve:
                bje = BeamJoiningError(joint.elements, joint, debug_info=str(ve))
                errors.append(bje)
                if stop_on_first_error:
                    raise bje
        return errors

    def process_fasteners(self, stop_on_first_error=False):
        """
        Process the fasteners of the model.
        Applies the features of the fasteners in the model to their respective elements.

        Parameters
        ----------
        stop_on_first_error : bool, optional
            If True, the method will raise an exception on the first error it encounters. Default is False.

        Returns
        -------
        list[:class:`~compas_timber.errors.FastenerApplicationError`]
            A list of errors that occurred during the fastener application process.
        """
        errors = []

        for fastener in self.fasteners:
            try:
                fastener.apply_fastening_features()
            except (ValueError, FeatureApplicationError) as error:
                elements = self._elements_connected_by_fastener(fastener)
                bje = FastenerApplicationError(elements, fastener, message=str(error))
                errors.append(bje)
                if stop_on_first_error:
                    raise bje

        return errors

    def _elements_connected_by_fastener(self, fastener):
        """Return the timber elements referenced by the given fastener on the interaction graph."""
        fastener_guid = str(fastener.guid)
        elements = []
        for edge in self._graph.edges():
            edge_fasteners = self._graph.edge_attribute(edge, "fasteners")
            if not edge_fasteners or fastener_guid not in edge_fasteners:
                continue
            for node in edge:
                element_guid = self._graph.node_attribute(node, "element")
                element = self._elements[element_guid]
                if element not in elements:
                    elements.append(element)
        return elements

    def create_beam_structural_segments(self, solver=None) -> None:
        """Creates structural segments for all beams in the model based on their joints.

        Parameters
        ----------
        solver : :class:`~compas_timber.structural.BeamStructuralElementSolver`, optional
            The solver to use for creating structural segments.
            If not provided, a default solver is created.

        """
        if not self.beams:
            raise ValueError("No beams in the model to create structural segments for.")

        for beam in self.beams:
            self.remove_beam_structural_segments(beam)

        for edge in self._graph.edges():
            self._graph.unset_edge_attribute(edge, "structural_segments")

        solver = solver or BeamStructuralElementSolver()
        _, joints_traversed = solver.add_structural_segments(model=self)
        solver.add_joint_structural_segments(model=self, joints=joints_traversed)

    def compute_topologies(self, elements=None, max_distance=None):
        """Detects adjacent elements and creates joint candidates for them.

        Dispatches each adjacent pair to a handler based on the pair's element types (beam-beam,
        plate-plate, and panel-panel are supported today). Additional type combinations can be
        supported by registering a handler in `_CONNECTION_HANDLERS`; unregistered combinations are
        silently skipped.

        Clears all existing joint candidates before recomputing, regardless of the element types
        involved. Concrete (already promoted) joints are left untouched.

        Parameters
        ----------
        elements : list[:class:`~compas_model.elements.Element`], optional
            The elements to connect. If not provided, defaults to all beams, plates, and panels in the model.
        max_distance : float, optional
            The maximum distance between elements to consider them adjacent. Defaults to `TOL.absolute`.

        """

        if elements is None:
            to_remove = list(self.joint_candidates)
        else:
            # use `all` here so that e.g. a beam-plate candidate is not removed when only beams are passed in.
            to_remove = [candidate for candidate in self.joint_candidates if all(e in elements for e in candidate.elements)]

        for candidate in to_remove:
            self.remove_joint_candidate(candidate)

        elements = list(elements) if elements is not None else list(self.beams) + list(self.plates) + list(self.panels)

        max_distance = max_distance or TOL.absolute
        pairs = ConnectionSolver.find_intersecting_pairs(elements, rtree=True, max_distance=max_distance)
        for pair in pairs:
            element_a, element_b = tuple(pair)
            candidate = get_connection_candidate(element_a, element_b, max_distance)
            if candidate is not None:
                self.add_joint_candidate(candidate)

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

    def connect_adjacent_panels(self, max_distance=None):
        """Connects adjacent panels in the model.

        Parameters
        ----------
        max_distance : float, optional
            The maximum distance between panels to consider them adjacent. Default is 0.0.
        """
        self.compute_topologies(self.panels, max_distance)

    # =============================================================================
    # Model sub-tree surgery
    # =============================================================================

    def remove_element_subtree(self, element):
        """Remove all children (and their descendants) of *element* from the model.

        *element* itself is kept in the model as a childless leaf.  Any joints
        whose both elements are among the removed descendants are also removed;
        joints that span a removed element and an element outside the subtree are
        removed as well.

        Parameters
        ----------
        element : :class:`~compas_model.elements.Element`
            The element whose descendants are removed.  Must already be in the model.
        """
        _, _ = self._detach_subtree(element)

    def _detach_subtree(self, parent=None):
        # type: (Element | None) -> tuple[list, list]
        """Remove elements from the model and return the information needed to re-attach them.

        Parameters
        ----------
        parent : :class:`~compas_model.elements.Element`, optional
            When given, *parent* is **kept** in the model and only its descendants
            are removed.  The direct children are recorded under ``None`` in the
            returned tuples so they can be re-rooted under a different parent on
            re-insertion.
            When ``None``, every element in the model is removed.

        Returns
        -------
        tuple(list, list)
            * ``tuples`` — list of ``(parent_element_or_None, [children])`` pairs,
              ordered parents-before-children so ``_attach_subtree`` can re-insert
              them in a single pass while preserving hierarchy.
            * ``joints`` — list of joints that were removed because all their
              elements were part of the detached subtree.  Joints that spanned a
              removed element and a kept element are dropped entirely.
        """
        tuples = []
        elements_children_first = []

        def walk(element, is_kept_root):
            children = list(element.children)
            if children:
                tuples.append((None if is_kept_root else element, children))
                for child in children:
                    walk(child, is_kept_root=False)
            if not is_kept_root:
                elements_children_first.append(element)

        if parent:
            walk(parent, is_kept_root=True)
        else:
            tops = [element for element in self.elements() if element.parent is None]
            tuples.append((None, tops))
            for top in tops:
                walk(top, is_kept_root=False)

        joints = []
        for j in list(self.joints):
            elements_in_joint = [e in elements_children_first for e in j.elements]
            if all(elements_in_joint):
                joints.append(self.detach_joint(j)) #removes joint without clearing element features or extensions
            elif any(elements_in_joint):
                self.remove_joint(j) #removes joint and clears element features and extensions  

        for e in elements_children_first:
            self.remove_element(e)
            clear_model_cache(e)

        return tuples, joints

    def _attach_subtree(self, tuples, joints=None, parent=None):
        # type: (list, list | None, Element | None) -> None
        """Re-add elements described by *tuples* into this model.

        Parameters
        ----------
        tuples : list
            ``(tuple_parent, [children])`` pairs as returned by :meth:`_detach_subtree`.
            Pairs whose ``tuple_parent`` is ``None`` are rooted under *parent*
            (or at the model root when *parent* is also ``None``).
        joints : list, optional
            Joints to restore after all elements have been re-added.
        parent : :class:`~compas_model.elements.Element`, optional
            Default parent for top-level elements (those recorded under ``None``).
            When ``None``, they are added as model-root elements.
        """
        for tuple_parent, children in tuples:
            target_parent = tuple_parent if tuple_parent is not None else parent
            for child in children:
                self.add_element(child, parent=target_parent)
        if joints:
            for joint in joints:
                self.add_joint(joint)

    def extract_model_from_parent(self, parent):
        # type: (Element) -> TimberModel
        """Detach *parent*'s child subtree into a new, standalone :class:`TimberModel`.

        The *parent* element itself stays in its current model; its descendants are
        removed from that model and re-rooted (hierarchy preserved) in a fresh
        :class:`TimberModel`, which is returned.

        A child element detached from its parent reports its geometry in the
        parent's local frame — convenient for operating on, e.g., a panel's layers
        in isolation, then merging them back with :func:`merge_model_into_model`.

        Parameters
        ----------
        parent : :class:`~compas_model.elements.Element`
            The element whose children are extracted.  Must be in a model.

        Returns
        -------
        :class:`TimberModel`
            A new model containing *parent*'s former subtree.
        """
        tuples, joints = self._detach_subtree(parent)
        new_model = TimberModel()
        new_model._attach_subtree(tuples, joints=joints)
        return new_model

    def merge_model(self, model, parent=None):
        # type: (TimberModel, TimberModel, Element | None) -> None
        """Move every element (and joints) of *model* into *target_model* under *parent*.

        All of *model*'s top-level elements and their subtrees are detached and
        re-added beneath *parent* in *target_model* (or under the root when *parent*
        is ``None``), preserving the hierarchy and resetting each moved element's
        computed properties.  Joints defined on *model* are copied across.

        Parameters
        ----------
        model : :class:`TimberModel`
            The source model whose contents are moved out.
        target_model : :class:`TimberModel`
            The model to merge *model*'s elements into.
        parent : :class:`~compas_model.elements.Element`, optional
            The element under which the moved elements are re-rooted.  ``None``
            attaches them under the target model's root.
        """
        tuples, joints = model._detach_subtree()
        self._attach_subtree(tuples, joints=joints, parent=parent)
