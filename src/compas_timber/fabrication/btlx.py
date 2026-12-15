from __future__ import annotations

import itertools
import math
import os
import typing
import uuid
import xml.dom.minidom as MD
import xml.etree.ElementTree as ET
from abc import ABC
from abc import abstractmethod
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from datetime import datetime
from itertools import chain
from warnings import warn

import compas
from compas.data import Data
from compas.geometry import Frame
from compas.geometry import Plane
from compas.geometry import Transformation
from compas.geometry import angle_vectors
from compas.tolerance import TOL

import compas_timber
from compas_timber.errors import BTLxProcessingError
from compas_timber.errors import FeatureApplicationError
from compas_timber.geometry import brep_from_outlines
from compas_timber.utils import correct_polyline_direction
from compas_timber.utils import move_polyline_segment_to_plane

if typing.TYPE_CHECKING:
    from compas_brep import Brep

    from compas_timber.base import TimberElement


class BTLxWriter(object):
    """Class for writing BTLx files from a given model.

    BTLx is a format used for representing timber fabrication data.

    Use BTLxWriter.write() to write a BTLx file from a model and a file path.

    Parameters
    ----------
    company_name : str, optional
        The name of the company. Defaults to "Gramazio Kohler Research".
    file_name : str, optional
        The name of the file. Defaults to None.
    comment : str, optional
        A comment to be included in the file. Defaults to None.


    """

    SERIALIZERS = {}

    POINT_PRECISION = 3
    ANGLE_PRECISION = 3
    FILE_ATTRIBUTES = OrderedDict(
        [
            ("xmlns", "https://www.design2machine.com"),
            ("Version", "2.4.0"),
            ("Language", "en"),
            ("xmlns:xsi", "http://www.w3.org/2001/XMLSchema-instance"),
            (
                "xsi:schemaLocation",
                "https://www.design2machine.com https://www.design2machine.com/btlx/BTLx_2_4_0.xsd",
            ),
        ]
    )

    def __init__(self, project_name=None, company_name=None, file_name=None, comment=None):
        self.company_name = company_name
        self.file_name = file_name
        self.comment = comment
        self._project_name = project_name or "COMPAS Timber Project"
        self._tolerance = TOL
        self._errors = []

    @property
    def errors(self):
        return self._errors

    def write(self, model, file_path, nesting_result=None):
        """Writes the BTLx file to the given file path.

        Parameters
        ----------
        model : :class:`~compas_timber.model.TimberModel`
            The model object.
        file_path : str
            The file path to write the BTLx file to.
        nesting_result : :class:`~compas_timber.planning.NestingResult`, optional
            The nesting result object. If provided, raw parts will be created for each stock in the nesting result.

        Returns
        -------
        str
            The XML string of the BTLx file.

        See Also
        --------
        :meth:`BTLxWriter.model_to_xml`

        """
        if not file_path.endswith(".btlx"):
            file_path += ".btlx"
        btlx_string = self.model_to_xml(model, nesting_result)
        with open(file_path, "w") as file:
            file.write(btlx_string)
        return btlx_string

    def model_to_xml(self, model, nesting_result=None):
        """Converts the model to an XML string.

        Parameters
        ----------
        model : :class:`~compas_timber.model.TimberModel`
            The model object.
        nesting_result : :class:`~compas_timber.planning.NestingResult`, optional
            The nesting result object. If provided, raw parts will be created for each stock in the nesting result.

        Returns
        -------
        str
            The XML string of the BTLx file.

        See Also
        --------
        :meth:`BTLxWriter.write`

        """
        self._errors = []
        self._tolerance = model.tolerance
        if self._tolerance.unit == "M":
            warn("Model units are set to {} and will auto-scale to mm for BTLx. Please design in mm if you intend to use BTLx.".format(self._tolerance.unit))

        root_element = ET.Element("BTLx", self.FILE_ATTRIBUTES)
        # first child -> file_history
        file_history_element = self._create_file_history()
        # second child -> project
        project_element = self._create_project_element(model, nesting_result)
        root_element.extend([file_history_element, project_element])
        return MD.parseString(ET.tostring(root_element)).toprettyxml(indent="   ")

    def _create_file_history(self):
        """Creates the file history element. This method creates the initial export program element and appends it to the file history element.

        Returns
        -------
        :class:`~xml.etree.ElementTree.Element`
            The file history element.

        """
        # create file history element
        file_history = ET.Element("FileHistory")
        # create initial export program element
        file_history_attributes = self._get_file_history_attributes()
        file_history.append(ET.Element("InitialExportProgram", file_history_attributes))
        return file_history

    def _get_file_history_attributes(self):
        """Generates the file history attributes with the current date and time."""
        file_history_attributes = OrderedDict(
            [
                ("CompanyName", self.company_name or "Gramazio Kohler Research"),
                ("ProgramName", "COMPAS_Timber"),
                ("ProgramVersion", "COMPAS Timber: {}; COMPAS: {}".format(compas_timber.__version__, compas.__version__)),
                ("ComputerName", "{}".format(os.getenv("computername"))),
                ("UserName", "{}".format(os.getenv("USERNAME"))),
                ("FileName", self.file_name or ""),
                ("Date", "{}".format(date.today())),
                ("Time", "{}".format(datetime.now().strftime("%H:%M:%S"))),
                ("Comment", self.comment or ""),
            ]
        )
        return file_history_attributes

    def _create_project_element(self, model, nesting_result=None):
        """Creates the project element. This method creates the parts element and appends it to the project element.

        Parameters
        ----------
        model : :class:`~compas_timber.model.TimberModel`
            The model object.
        nesting_result : :class:`~compas_timber.planning.NestingResult`, optional
            The nesting result object. If provided, raw parts will be created for each stock in the nesting result.

        Returns
        -------
        :class:`~xml.etree.ElementTree.Element`
            The project element.

        """
        # create project element
        project_element = ET.Element("Project", Name=self._project_name)
        # create raw parts element if nesting result is provided
        if nesting_result:
            # create raw parts elements for each beam
            raw_parts_element = ET.SubElement(project_element, "Rawparts")
            for i, stock in enumerate(nesting_result.stocks):
                raw_part = self._create_rawpart(stock, order_number=i)
                raw_parts_element.append(raw_part)

        # create parts element
        parts_element = ET.SubElement(project_element, "Parts")
        # create part elements for each beam
        elements = chain(model.beams, model.plates)
        for i, element in enumerate(elements):
            part_element = self._create_part(element, order_num=i)
            parts_element.append(part_element)
        return project_element

    def _create_rawpart(self, stock, order_number):
        """Creates a raw part element from a stock object.

        Parameters
        ----------
        stock : :class:`~compas_timber.planning.Stock`
            The stock object.
        order_number : int
            The order number of the raw part.

        Returns
        -------
        :class:`~xml.etree.ElementTree.Element`
            The raw part element.
        """
        assert self._tolerance
        # create raw part element
        scale_factor = 1000.0 if self._tolerance.unit == "M" else 1.0
        raw_part = BTLxRawpart(stock, order_number=order_number, scale_factor=scale_factor)

        raw_part_element = ET.Element("Rawpart", raw_part.attr)
        raw_part_element.extend([raw_part.et_transformations, raw_part.et_grain_direction, raw_part.et_reference_side])

        # Add part references if any beams are assigned to this stock
        if stock.element_data:
            for beam_guid, data in stock.element_data.items():
                position_frame = data.frame
                # Apply scale factor to the frame
                if scale_factor != 1.0:
                    position_frame = position_frame.scaled(scale_factor)
                raw_part.add_part_ref(beam_guid, position_frame)

        raw_part_element.append(raw_part.et_part_refs)
        return raw_part_element

    def _create_part(self, element, order_num):
        """Creates a part element. This method creates the processing elements and appends them to the part element.

        Parameters
        ----------
        element : :class:`~compas_timber.elements.TimberElement`
            The element object.
        order_num : int
            The order number of the part.

        Returns
        -------
        :class:`~xml.etree.ElementTree.Element`
            The part element.

        """
        assert self._tolerance
        # create part element
        scale_factor = 1000.0 if self._tolerance.unit == "M" else 1.0
        part = BTLxPart(element, order_num=order_num, scale_factor=scale_factor)

        part_element = ET.Element("Part", part.attr)
        part_element.extend([part.et_transformations, part.et_grain_direction, part.et_reference_side])
        # create processings element for the part if there are any
        if element.features:
            processings_element = ET.Element("Processings")
            self._assign_process_ids(part, element.features)
            for feature in element.features:
                try:
                    processing_element = self._create_processing(feature)
                except ValueError as ex:
                    self._errors.append(BTLxProcessingError("Failed to create processing: {}".format(ex), part, feature))
                else:
                    processings_element.append(processing_element)
            part_element.append(processings_element)
        if element._geometry:
            part_element.append(part.et_shape)
        return part_element

    def _assign_process_ids(self, part, features):
        """Gives each processing of a part without a ``process_id`` the next number from 1 up that no processing of
        the part uses, as BTLx requires the ``ProcessID`` to be unique within a part. A ``process_id`` already used by
        an earlier processing of the part is reassigned the same way, and reported as an error.

        Parameters
        ----------
        part : :class:`BTLxPart`
            The part.
        features : list(:class:`BTLxProcessing`)
            The processings of the part.

        """
        processings = list(self._flattened(features))
        used = {p.process_id for p in processings if p.process_id is not None}
        free = (i for i in itertools.count(1) if i not in used)
        seen = set()
        for processing in processings:
            process_id = processing.process_id
            if process_id is None or process_id in seen:
                processing.process_id = next(free)
                if process_id is not None:
                    message = "ProcessID {} is not unique in the part, reassigned to {}.".format(process_id, processing.process_id)
                    self._errors.append(BTLxProcessingError(message, part, processing))
            seen.add(processing.process_id)

    @classmethod
    def _flattened(cls, features):
        # the processings, those of a group following it; a proxy as its processing, as it is written
        for processing in features:
            if hasattr(processing, "unproxified"):
                try:
                    processing = processing.unproxified()
                except ValueError:
                    continue  # reported by _create_part
            yield processing
            if isinstance(processing, ProcessingGroup):
                yield from cls._flattened(processing.subprocessings)

    def _create_processing(self, processing):
        """Creates a processing element. This method creates the subprocess elements and appends them to the processing element.

        The subprocessings of a :class:`~compas_timber.fabrication.ProcessingGroup` are wrapped in a ``<Processings>`` element,
        as the BTLx schema requires.

        Parameters
        ----------
        processing : :class:`~compas_timber.fabrication.btlx.BTLxProcessing`
            The processing object.

        Returns
        -------
        :class:`~xml.etree.ElementTree.Element`
            The processing element.

        """
        assert self._tolerance
        # taken before scaling: each subprocessing is scaled when its own element is created
        is_group = isinstance(processing, ProcessingGroup)
        subprocessings = processing.subprocessings if is_group else []
        if is_group and not subprocessings:
            raise ValueError("The ProcessingGroup '{}' has no subprocessings, BTLx requires at least one.".format(processing.name))

        # BTLx always uses mm
        if self._tolerance.unit == "M":
            processing = processing.scaled(1000.0)

        processing_params = processing.params
        params_dict = processing_params.as_dict()

        processing_element = ET.Element(
            processing.PROCESSING_NAME,
            processing_params.header_attributes,
        )

        # first, as the schema requires
        if processing.user_attributes:
            processing_element.append(self._create_user_attributes(processing.user_attributes))

        for key, value in params_dict.items():
            if isinstance(value, dict):
                # childless element:
                # <Element key1="value1" key2="value2" />
                param = ET.Element(key)
                for sub_key, sub_value in value.items():
                    param.set(sub_key, sub_value)

            elif isinstance(value, str):
                # single value element:
                # <Element>value</Element>
                param = ET.Element(key)
                param.text = value

            else:
                # complex parameter:
                # <Element><SubElement1 /><SubElement2 /></Element>
                param = self._element_from_complex_param(value)
            processing_element.append(param)

        if subprocessings:  # TODO: expose this in Params as well so this logic only interacts with it
            subprocessings_element = ET.SubElement(processing_element, "Processings")
            for subprocessing in subprocessings:
                subprocessings_element.append(self._create_processing(subprocessing))
        return processing_element

    @staticmethod
    def _create_user_attributes(user_attributes):
        """Creates a ``UserAttributes`` element.

        Parameters
        ----------
        user_attributes : list(tuple(str, str | int | float))
            The user attributes, as ``(name, value)`` pairs.

        Returns
        -------
        :class:`~xml.etree.ElementTree.Element`
            The user attributes element.

        """
        element = ET.Element("UserAttributes")
        for name, value in user_attributes:
            attribute_type = BTLxProcessing.USER_ATTRIBUTE_TYPES[type(value)]
            ET.SubElement(element, "UserAttribute", OrderedDict([("Name", name), ("Value", str(value)), ("Type", attribute_type)]))
        return element

    def _element_from_complex_param(self, param):
        serializer = self.SERIALIZERS.get(type(param).__name__, None)
        if not serializer:
            raise ValueError("No serializer found for type: {}".format(type(param)))
        return serializer(param)

    @classmethod
    def register_type_serializer(cls, type_, serializer):
        """Register a type and its serializer.

        Parameters
        ----------
        type_ : str
            The name of the type to be serialized, i.e. its ``__name__`` attribute.
        serializer : callable
            The serializer function. Takes an instance of the named type and returns an XML element which corresponds with it.

        """
        cls.SERIALIZERS[type_] = serializer


class BTLxGenericPart(object):
    """Base class for BTLx parts (both raw parts and fabricated parts).

    Contains common functionality for dimensions, transformations, and XML generation.

    Parameters
    ----------
    order_num : int
        The order number of the part.
    length : float
        The length of the part.
    width : float
        The width of the part.
    height : float
        The height of the part.
    name : str, optional
        The name of the part. Defaults to an empty string.
    scale_factor : float, optional
        The scale factor to apply to the part's dimensions. Defaults to 1.0.
    """

    def __init__(self, order_num, length, width, height, name="", scale_factor=1.0):
        self.order_num = order_num
        self.length = length * scale_factor
        self.width = width * scale_factor
        self.height = height * scale_factor
        self.name = name
        self._scale_factor = scale_factor

    @property
    def part_guid(self):
        raise NotImplementedError("Subclasses must implement part_guid property.")

    @property
    def frame(self):
        raise NotImplementedError("Subclasses must implement frame property.")

    def et_point_vals(self, point):
        """Returns the ET point values for a given point.

        Parameters
        ----------
        point : :class:`~compas.geometry.Point`
            The point to be converted.

        Returns
        -------
        dict
            The ET point values formatted for the ET element.
        """
        return {
            "X": "{:.{prec}f}".format(point.x, prec=BTLxWriter.POINT_PRECISION),
            "Y": "{:.{prec}f}".format(point.y, prec=BTLxWriter.POINT_PRECISION),
            "Z": "{:.{prec}f}".format(point.z, prec=BTLxWriter.POINT_PRECISION),
        }

    @property
    def et_grain_direction(self):
        """Create the grain direction XML element."""
        return ET.Element("GrainDirection", X="1", Y="0", Z="0", Align="no")

    @property
    def et_reference_side(self):
        """Create the reference side XML element."""
        return ET.Element("ReferenceSide", Side="1", Align="no")

    @property
    def et_transformations(self):
        transformations = ET.Element("Transformations")
        transformation = ET.SubElement(transformations, "Transformation", GUID="{" + self.part_guid + "}")
        position = ET.SubElement(transformation, "Position")
        position.append(ET.Element("ReferencePoint", self.et_point_vals(self.frame.point)))
        position.append(ET.Element("XVector", self.et_point_vals(self.frame.xaxis)))
        position.append(ET.Element("YVector", self.et_point_vals(self.frame.yaxis)))
        return transformations

    @property
    def base_attr(self):
        """Return the base attributes dictionary common to all parts."""
        return {
            "SingleMemberNumber": str(self.order_num),
            "AssemblyNumber": "",
            "OrderNumber": str(self.order_num),
            "Designation": "",
            "Annotation": str(self.name),
            "Storey": "",
            "Group": "",
            "Package": "",
            "Material": "",
            "TimberGrade": "",
            "QualityGrade": "",
            "Count": "1",
            "Length": "{:.{prec}f}".format(self.length, prec=BTLxWriter.POINT_PRECISION),
            "Height": "{:.{prec}f}".format(self.height, prec=BTLxWriter.POINT_PRECISION),
            "Width": "{:.{prec}f}".format(self.width, prec=BTLxWriter.POINT_PRECISION),
            "Weight": "0",
            "ProcessingQuality": "automatic",
            "StoreyType": "",
            "ElementNumber": str(self.part_guid)[:4],
            "Layer": "0",
            "ModuleNumber": "",
        }


class BTLxRawpart(BTLxGenericPart):
    """Class representing a BTLx Rawpart. This acts as a wrapper for raw material information.

    Parameters
    ----------
    stock : :class:`~compas_timber.planning.Stock`
        The stock object representing the raw material.
    order_number : int
        The order number for the rawpart.
    scale_factor : float, optional
        The scale factor to apply to dimensions. Defaults to 1.0.

    Attributes
    ----------
    stock : :class:`~compas_timber.planning.Stock`
        The stock object.
    attr : dict
        The attributes of the BTLx rawpart.
    length : float
        The length of the rawpart.
    width : float
        The width of the rawpart.
    height : float
        The height of the rawpart.
    frame : :class:`~compas.geometry.Frame`
        The frame of the BTLxRawpart.
    part_refs : list
        List of part references that are nested in this rawpart.
    """

    def __init__(self, stock, order_number, scale_factor=1.0):
        super(BTLxRawpart, self).__init__(
            order_number,
            stock.length,
            stock.width,
            stock.height,
            stock.name,
            scale_factor,
        )
        self.stock = stock
        self.part_refs = []
        self._part_guid = str(uuid.uuid4())  # Cache the GUID

    @property
    def part_guid(self):
        """Return the cached GUID for this rawpart."""
        return self._part_guid

    @property
    def frame(self):
        return Frame.worldXY().scaled(self._scale_factor)

    @property
    def attr(self):
        """Return the attributes dictionary for the rawpart XML element."""
        attr = self.base_attr.copy()
        attr.update(
            {
                "PlaningLength": "0",
                "StartOffset": "0",
                "EndOffset": "0",
                # "PartType": "beam",  # TODO: PartType attribute causes BTLx Viewer validation error despite being in schema. Enable when viewer supports it.
            }
        )
        return attr

    def add_part_ref(self, part_guid, position_frame):
        """Add a part reference to this rawpart.

        Parameters
        ----------
        part_guid : str
            The GUID of the part to reference.
        position_frame : :class:`~compas.geometry.Frame`
            The position frame of the part within the rawpart.
        """
        self.part_refs.append({"guid": part_guid, "frame": position_frame})

    @property
    def et_part_refs(self):
        """Create the part references XML element."""
        if not self.part_refs:
            return None

        part_refs_element = ET.Element("PartRefs")
        for part_ref in self.part_refs:
            part_ref_element = ET.SubElement(part_refs_element, "PartRef", GUID="{" + str(part_ref["guid"]) + "}")
            position = ET.SubElement(part_ref_element, "Position")
            frame = part_ref["frame"]
            position.append(ET.Element("ReferencePoint", self.et_point_vals(frame.point)))
            position.append(ET.Element("XVector", self.et_point_vals(frame.xaxis)))
            position.append(ET.Element("YVector", self.et_point_vals(frame.yaxis)))
        return part_refs_element


class BTLxPart(BTLxGenericPart):
    """Class representing a BTLx part. This acts as a wrapper for an Element object.

    Parameters
    ----------
    element : :class:`~compas_timber.elements.TimberElement`
        The element object.
    order_num : int
        The order number of the part.
    scale_factor : float, optional
        The scale factor to apply to the part's dimensions. Used when the design unit is anything other than mm. Defaults to 1.0.

    Attributes
    ----------
    attr : dict
        The attributes of the BTLx part.
    element : :class:`~compas_model.elements.Element`
        The element object.
    length : float
        The length of the element.
    width : float
        The width of the element.
    height : float
        The height of the element.
    frame : :class:`~compas.geometry.Frame`
        The frame of the BTLxPart at the corner of the blank box that puts the blank geometry in positive coordinates.
    processings : list
        A list of the processings applied to the element.

    """

    def __init__(self, element, order_num, scale_factor=1.0):
        super(BTLxPart, self).__init__(order_num, element.blank_length, element.width, element.height, element.name, scale_factor)
        self.element = element
        self.processings = []
        self._shape_strings = None

    @property
    def part_guid(self):
        """Return the GUID of the element."""
        return str(self.element.guid)

    @property
    def frame(self):
        return self.element.ref_frame.scaled(self._scale_factor)

    @property
    def attr(self):
        """Return the attributes dictionary for the part XML element."""
        attr = self.base_attr.copy()
        if self.element.is_beam:
            attr["Designation"] = "Beam"
        elif self.element.is_plate:
            attr["Designation"] = "Plate"
        return attr

    def ref_side_from_face(self, element_face):
        """Finds the one-based index of the reference side with normal that matches the normal of the given element face.

        This essentially translates between the element face reference system to the BTLx side reference system.

        Parameters
        ----------
        element_face : :class:`~compas.geometry.Frame`
            The frame of an element face from element.faces.

        Returns
        -------
        key : str
            The key(index 1-6) of the reference surface.

        """
        for index, ref_side in enumerate(self.element.ref_sides):
            angle = angle_vectors(ref_side.normal, element_face.normal, deg=True)
            if TOL.is_zero(angle):
                return index + 1  # in BTLx face indices are one-based
        raise ValueError("Given element face does not match any of the reference surfaces.")

    @property
    def et_shape(self):
        shape = ET.Element("Shape")
        indexed_face_set = ET.SubElement(shape, "IndexedFaceSet", convex="false", coordIndex=self.shape_strings[0])
        indexed_face_set.append(ET.Element("Coordinate", {"point": self.shape_strings[1]}))
        return shape

    @property
    def shape_strings(self):
        """Generates the shape strings for the BTLxPart. Only works in environments where the element.geometry Brep is available.

        returns
        -------
        list
            A list of two strings, the first string is the brep indices string, the second string is the brep vertices string.
        """

        if not self._shape_strings:
            brep_vertex_points = []
            brep_indices = []
            scaled_geometry = self.element.geometry.scaled(self._scale_factor)
            for face in scaled_geometry.faces:
                pts = []
                # not `face.surface.frame_at()`: a planar face's surface is a Plane, which has none.
                frame = face.frame_at()
                edges = face.boundary.edges[1:]
                pts = [face.boundary.edges[0].start_vertex.point, face.boundary.edges[0].end_vertex.point]
                overflow = len(edges)
                while edges and overflow > 0:
                    for i, edge in enumerate(edges):
                        if (not edge.is_line) or ((edge.start_vertex.point in pts) and (edge.end_vertex.point in pts)):  # edge endpoints already in pts
                            edges.pop(i)
                        elif TOL.is_allclose(edge.start_vertex.point, pts[-1]) and (edge.end_vertex.point not in pts):  # edge.start_vertex is the last point in pts
                            pts.append(edges.pop(i).end_vertex.point)
                        elif TOL.is_allclose(edge.end_vertex.point, pts[-1]) and (edge.start_vertex.point not in pts):  # edge.end_vertex is the last point in pts
                            pts.append(edges.pop(i).start_vertex.point)
                    overflow -= 1
                pts = correct_polyline_direction(pts, frame.normal)

                if len(pts) != len(face.edges):
                    print("edge count doesnt match point count, BTLxPart shape will be incorrect")

                if len(pts) > 2:
                    for pt in pts:
                        if pt in brep_vertex_points:
                            brep_indices.append(brep_vertex_points.index(pt))
                        else:
                            brep_indices.append(len(brep_vertex_points))
                            brep_vertex_points.append(pt)
                    brep_indices.append(-1)

            brep_indices_string = ""
            for index in brep_indices:
                brep_indices_string += str(index) + " "

            brep_vertices_string = ""
            for point in brep_vertex_points:
                xform = Transformation.from_frame_to_frame(self.frame, Frame((0, 0, 0), (1, 0, 0), (0, 1, 0)))
                point.transform(xform)
                brep_vertices_string += "{:.{prec}f} {:.{prec}f} {:.{prec}f} ".format(point.x, point.y, point.z, prec=3)
                brep_vertices_string = brep_vertices_string.replace("-", "")

            self._shape_strings = [brep_indices_string, brep_vertices_string]
        return self._shape_strings


def contour_to_xml(contour):
    """Converts a contour to an XML element.

    Parameters
    ----------
    contour : :class:`Contour`
        The contour to be converted.

    Returns
    -------
    :class:`~xml.etree.ElementTree.Element`
        The element which represents the contour.

    """

    root = ET.Element("Contour")
    if contour.depth:
        root.set("Depth", "{:.{prec}f}".format(contour.depth, prec=BTLxWriter.POINT_PRECISION))
    if contour.depth_bounded:
        root.set("DepthBounded", "yes" if contour.depth_bounded else "no")

    start = contour.polyline[0]
    start_point = ET.SubElement(root, "StartPoint")
    start_point.set("X", "{:.{prec}f}".format(start.x, prec=BTLxWriter.POINT_PRECISION))
    start_point.set("Y", "{:.{prec}f}".format(start.y, prec=BTLxWriter.POINT_PRECISION))
    start_point.set("Z", "{:.{prec}f}".format(start.z, prec=BTLxWriter.POINT_PRECISION))

    if len(contour.inclination) == 1:  # single Inclination for all segments
        root.set("Inclination", "{:.{prec}f}".format(contour.inclination[0], prec=BTLxWriter.ANGLE_PRECISION))
        for point in contour.polyline[1:]:
            line = ET.SubElement(root, "Line")
            end_point = ET.SubElement(line, "EndPoint")
            end_point.set("X", "{:.{prec}f}".format(point[0], prec=BTLxWriter.POINT_PRECISION))
            end_point.set("Y", "{:.{prec}f}".format(point[1], prec=BTLxWriter.POINT_PRECISION))
            end_point.set("Z", "{:.{prec}f}".format(point[2], prec=BTLxWriter.POINT_PRECISION))

    else:  # one Inclination value per segment
        for point, inc in zip(contour.polyline[1:], contour.inclination):
            line = ET.SubElement(root, "Line", {"Inclination": "{:.{prec}f}".format(inc, prec=BTLxWriter.ANGLE_PRECISION)})
            end_point = ET.SubElement(line, "EndPoint")
            end_point.set("X", "{:.{prec}f}".format(point[0], prec=BTLxWriter.POINT_PRECISION))
            end_point.set("Y", "{:.{prec}f}".format(point[1], prec=BTLxWriter.POINT_PRECISION))
            end_point.set("Z", "{:.{prec}f}".format(point[2], prec=BTLxWriter.POINT_PRECISION))

    return root


def dual_contour_to_xml(contour):
    """Converts a contour to an XML element.

    Parameters
    ----------
    contour : :class:`DualContour`
        The DualContour to be converted.

    Returns
    -------
    :class:`~xml.etree.ElementTree.Element`
        The element which represents the contour.

    """
    root = ET.Element("DualContour")
    principal_contour = ET.SubElement(root, "PrincipalContour")
    associated_contour = ET.SubElement(root, "AssociatedContour")
    for polyline, et_contour in zip([contour.principal_contour, contour.associated_contour], [principal_contour, associated_contour]):
        start = polyline[0]
        start_point = ET.SubElement(et_contour, "StartPoint")
        start_point.set("X", "{:.{prec}f}".format(start.x, prec=BTLxWriter.POINT_PRECISION))
        start_point.set("Y", "{:.{prec}f}".format(start.y, prec=BTLxWriter.POINT_PRECISION))
        start_point.set("Z", "{:.{prec}f}".format(start.z, prec=BTLxWriter.POINT_PRECISION))

        for point in polyline[1:]:
            line = ET.SubElement(et_contour, "Line")
            end_point = ET.SubElement(line, "EndPoint")
            end_point.set("X", "{:.{prec}f}".format(point[0], prec=BTLxWriter.POINT_PRECISION))
            end_point.set("Y", "{:.{prec}f}".format(point[1], prec=BTLxWriter.POINT_PRECISION))
            end_point.set("Z", "{:.{prec}f}".format(point[2], prec=BTLxWriter.POINT_PRECISION))
    return root


@dataclass
class AttributeSpec(object):
    """Specifies the mapping between a BTLx XML attribute name and a Python attribute.

    Parameters
    ----------
    python_name : str
        The name of the Python attribute on the processing class.
    type : type
        The type used for deserialization (e.g. ``float``, ``bool``, ``str``).
        Defaults to ``str``.

    Examples
    --------
    >>> spec = AttributeSpec("start_x", float)
    >>> spec.python_name
    'start_x'
    >>> spec.type
    <class 'float'>

    """

    python_name: str
    type: type = str  # type: ignore


class BTLxProcessing(Data, ABC):
    """Abstract base class for BTLx Processing.

    Attributes
    ----------
    ref_side_index : int or None
        The reference side, zero-based, index of the element to be cut. 0-5 correspond to RS1-RS6.
        Falls back to 0 (RS1) when not given. None only for processings without a reference side
        (e.g. :class:`~compas_timber.fabrication.Chamfer`), which are written without a ``ReferencePlaneID``.
    priority : int
        The priority of the process.
    process_id : int or None
        The process ID, unique within the part as BTLx requires. Default is None: the
        :class:`~compas_timber.fabrication.BTLxWriter` then gives the processing the smallest number from 1 up that no
        other processing of the part uses. A given ID is written as it is.
    tool_id : int, optional
        The tool ID for the processing. Only used by specific processing types.
    counter_sink : bool, optional
        If True, the processing creates a counter sink. Only used by specific processing types.
    tool_position : :class:`~compas_timber.fabrication.AlignmentType`
        The position of the tool relative to the beam. Can be 'left', 'center', or 'right'. Only used by specific processing types.
    PROCESSING_NAME : str
        The BTLx element the processing is written as. The :class:`~compas_timber.btlx.BTLxReader` reads it back as the
        class which declares it, so a subclass which only inherits it is read back as its parent.
    ATTRIBUTE_MAP : dict
        Mapping of BTLx XML attribute names to Python attribute names.
    HEADER_ATTRIBUTE_MAP : dict
        Mapping of BTLx XML header attribute names (in XML attributes) to Python parameter names with converters.
    HAS_REFERENCE_PLANE : bool
        Whether the processing is placed on a reference side (BTLx ``ProcessingType``) and is written with a ``ReferencePlaneID``.
        False for processings that extend ``ProcessingBaseType`` in the BTLx schema and are placed in the part's own
        coordinate system (e.g. :class:`~compas_timber.fabrication.Chamfer`): their ``ref_side_index`` is always None.
    is_joinery : bool
        If True, the process is a result of joinery process.
    params : :class:`~compas_timber.fabrication.BTLxProcessingParams`
        The BTLx processing parameters for serialization.
    user_attributes : list(tuple(str, str | int | float))
        The user attributes of the processing, written to BTLx as its ``UserAttributes``. See :meth:`add_user_attribute`.

    """

    # BTLx type of a user attribute's value, by its Python type
    USER_ATTRIBUTE_TYPES = {str: "string", int: "integer", float: "real"}

    # Header attributes mapping: BTLx XML attribute name -> (python_param_name, type_or_converter)
    HEADER_ATTRIBUTE_MAP = {
        "ReferencePlaneID": ("ref_side_index", lambda v: int(v) - 1),  # Convert to 0-based
        "Priority": ("priority", int),
        "ProcessID": ("process_id", int),
        "ToolID": ("tool_id", int),
        "CounterSink": ("counter_sink", bool),
        "ToolPosition": ("tool_position", str),
        "Name": ("name", str),
        "Process": ("process", bool),
    }

    HAS_REFERENCE_PLANE = True

    @property
    def __data__(self):
        data = {"ref_side_index": self.ref_side_index, "priority": self.priority, "process_id": self.process_id, "is_joinery": self.is_joinery}
        if self._user_attributes:
            data["user_attributes"] = list(self._user_attributes)
        return data

    def __init__(
        self,
        ref_side_index=None,
        priority=0,
        process_id=None,
        tool_id=None,
        counter_sink=None,
        tool_position=None,
        name=None,
        process=None,
        is_joinery=True,
        user_attributes=None,
    ):
        super(BTLxProcessing, self).__init__()
        self._user_attributes = []
        for attribute_name, value in user_attributes or []:
            self.add_user_attribute(attribute_name, value)
        self._priority = priority
        self._is_joinery = is_joinery
        self._name = name
        self._process = process
        # Optional header attributes - set by subclasses if needed
        self._tool_id = tool_id
        self._counter_sink = counter_sink
        self._tool_position = tool_position
        # validated by their setters
        self.process_id = process_id
        self.ref_side_index = ref_side_index

    def __init_subclass__(cls, **kwargs):
        super(BTLxProcessing, cls).__init_subclass__(**kwargs)
        attribute_map = cls.__dict__.get("ATTRIBUTE_MAP", None)
        if attribute_map is not None:
            invalid = [key for key, spec in attribute_map.items() if not isinstance(spec, AttributeSpec)]
            if invalid:
                raise TypeError("ATTRIBUTE_MAP in '{}' has non-AttributeSpec values for keys: {}".format(cls.__name__, invalid))
            missing = [spec.python_name for spec in attribute_map.values() if not hasattr(cls, spec.python_name)]
            if missing:
                raise AttributeError("ATTRIBUTE_MAP in '{}' references attributes not found on the class: {}".format(cls.__name__, missing))

    @property
    def ref_side_index(self):
        return self._ref_side_index

    @ref_side_index.setter
    def ref_side_index(self, value):
        # TODO: remove the RS1 fallback and require an explicit reference side, as ReferencePlaneID is essential in BTLx.
        # None would then only mean "no reference side" and processings like Chamfer would not need to override this.
        # Breaking change (direct constructors, serialized data without a side): deprecate first.
        if value is None:
            value = 0  # fallback: RS1
        value_ = int(value)
        if value_ < 0 or value_ > 5:
            raise ValueError("Reference side index must be between 0 and 5, inclusive.")
        self._ref_side_index = value_

    @property
    def is_joinery(self):
        return self._is_joinery

    @property
    def priority(self):
        return self._priority

    @property
    def process_id(self):
        return self._process_id

    @process_id.setter
    def process_id(self, process_id):
        if process_id is not None:
            if not isinstance(process_id, int):
                raise ValueError("ProcessID must be an integer value. Got: {}".format(process_id))
            if process_id < 0:
                raise ValueError("ProcessID must be 0 or greater. Got: {}".format(process_id))
        self._process_id = process_id

    @property
    def name(self):
        return self._name

    @name.setter
    def name(self, name):
        # compas.data.Data serializes the name (``_name``) and sets it after deserialization
        self._name = name

    @property
    def process(self):
        return self._process

    @property
    def tool_id(self):
        return self._tool_id

    @property
    def counter_sink(self):
        return self._counter_sink

    @property
    def tool_position(self):
        return self._tool_position

    @property
    @abstractmethod
    def PROCESSING_NAME(self):
        """The name of the processing for BTLx serialization."""
        pass

    @property
    @abstractmethod
    def ATTRIBUTE_MAP(self):
        """Mapping of BTLx XML attribute names to Python attribute names."""
        pass

    @property
    def params(self):
        return BTLxProcessingParams(self)

    @property
    def user_attributes(self) -> list[tuple[str, str | int | float]]:
        """The user attributes of this processing, as ``(name, value)`` pairs, in the order they were added with
        :meth:`add_user_attribute` and are written to BTLx.

        User attributes are information only: they are never used as the parameters of the processing.
        The :class:`~compas_timber.btlx.BTLxReader` reads them back and adds them to the processing it reads.

        """
        return list(self._user_attributes)

    def add_user_attribute(self, name: str, value: str | int | float) -> None:
        """Add a user attribute, written to BTLx in the processing's ``UserAttributes``.

        Parameters
        ----------
        name : str
            The name of the attribute.
        value : str or int or float
            The value of the attribute. Its type gives the BTLx type of the attribute: string, integer or real.
            It is written as it is: a length is not scaled to the units of the BTLx file.

        Raises
        ------
        ValueError
            If the value is neither a str, an int nor a float.

        Examples
        --------
        >>> from compas_timber.fabrication import JackRafterCut
        >>> cut = JackRafterCut(start_x=100.0)
        >>> cut.add_user_attribute("Count", 2)
        >>> cut.add_user_attribute("Ratio", 0.5)
        >>> cut.user_attributes
        [('Count', 2), ('Ratio', 0.5)]

        """
        if type(value) not in self.USER_ATTRIBUTE_TYPES:
            raise ValueError("The value of a user attribute must be a str, an int or a float. Got: {}".format(type(value)))
        self._user_attributes.append((name, value))

    def add_user_attributes(self, user_attributes: list[tuple[str, str | int | float]]) -> None:
        """Add user attributes, written to BTLx in the processing's ``UserAttributes``.

        Parameters
        ----------
        user_attributes : list(tuple(str, str | int | float))
            The attributes, as ``(name, value)`` pairs, e.g. the :attr:`user_attributes` of another processing.
            See :meth:`add_user_attribute`.

        Raises
        ------
        ValueError
            If a value is neither a str, an int nor a float.

        Examples
        --------
        >>> from compas_timber.fabrication import JackRafterCut
        >>> cut = JackRafterCut(start_x=100.0)
        >>> cut.add_user_attributes([("Count", 2), ("Ratio", 0.5)])
        >>> cut.user_attributes
        [('Count', 2), ('Ratio', 0.5)]

        """
        for name, value in user_attributes:
            self.add_user_attribute(name, value)

    def scaled(self, factor):
        """Returns a new instance of the processing with the parameters scaled by a given factor.

        Parameters
        ----------
        factor : float
            The scaling factor.

        Returns
        -------
        :class:`~compas_timber.fabrication.BTLxProcessing`
            A new instance of the processing with the parameters scaled by the given factor.

        """
        # type: (float) -> BTLxProcessing
        new_instance = self.copy()
        new_instance.scale(factor)
        return new_instance


class ProcessingGroup(BTLxProcessing):
    """Represents a group of processings, which are made together as one processing of an element.

    In BTLx (2.2.0 and later) a ``ProcessingGroup`` carries the header of a processing (e.g. its ``Name``) and wraps
    its subprocessings, which are standard processings, in a ``<Processings>`` element. A reader which does not know
    the group's meaning still makes its subprocessings.

    The geometry of the group is the result of its subprocessings, applied in their order.

    Parameters
    ----------
    name : str, optional
        The name of the group, its ``Name`` in BTLx: the only thing which tells what the group is, since its element
        is always a ``ProcessingGroup``. Defaults to the class's ``GROUP_NAME``; a plain group must be given one.
    subprocessings : list(:class:`~compas_timber.fabrication.BTLxProcessing`), optional
        The processings in this group. Their parameters refer to the element, not to the group.
        The BTLx schema requires at least one when the group is written.

    Attributes
    ----------
    GROUP_NAME : str
        The name of the groups of a subclass, e.g. "Taper". None for a plain group.

    Notes
    -----
    A group is read back from BTLx by the :class:`~compas_timber.btlx.BTLxReader` as a ``ProcessingGroup`` with its name,
    its subprocessings and its user attributes, whichever class wrote it.

    **Subclassing.** A named kind of group (e.g. :class:`~compas_timber.fabrication.Taper`):

    * set ``GROUP_NAME``;
    * add an alternative constructor which makes its subprocessings from its arguments and the element, as other
      processings make their parameters (e.g. :meth:`~compas_timber.fabrication.JackRafterCut.from_plane_and_beam`);
    * optionally add its arguments as user attributes, to show them in BTLx as information.

    It stores only its subprocessings, and is read back from BTLx as a plain ``ProcessingGroup`` of them.
    See :class:`~compas_timber.fabrication.Taper` for an example.

    Examples
    --------
    >>> from compas_timber.fabrication import JackRafterCut
    >>> from compas_timber.fabrication import OrientationType
    >>> from compas_timber.fabrication import ProcessingGroup
    >>> cuts = [JackRafterCut(OrientationType.START, start_x=100.0, ref_side_index=index) for index in range(2)]
    >>> group = ProcessingGroup(name="Notch", subprocessings=cuts)
    >>> group.add_user_attribute("Note", "check on site")
    >>> group.name, len(group.subprocessings), group.user_attributes
    ('Notch', 2, [('Note', 'check on site')])

    """

    PROCESSING_NAME = "ProcessingGroup"  # type: ignore
    ATTRIBUTE_MAP = {}
    GROUP_NAME = None

    @property
    def __data__(self) -> dict:
        data = super(ProcessingGroup, self).__data__
        data["name"] = self.name
        data["subprocessings"] = self.subprocessings
        return data

    def __init__(self, name: str | None = None, subprocessings: list[BTLxProcessing] | None = None, **kwargs) -> None:
        name = name or self.GROUP_NAME
        if not name:
            raise ValueError("A {} needs a name: give one, or set GROUP_NAME on its class.".format(type(self).__name__))
        super(ProcessingGroup, self).__init__(name=name, **kwargs)
        self.subprocessings = list(subprocessings or [])

    ########################################################################
    # Methods
    ########################################################################

    def apply(self, geometry: Brep, element: TimberElement) -> Brep:
        """Apply the subprocessings of this group, in their order, to the element's geometry.

        Parameters
        ----------
        geometry : :class:`~compas.geometry.Brep`
            The element's geometry.
        element : :class:`~compas_timber.elements.TimberElement`
            The element this group belongs to.

        Raises
        ------
        :class:`~compas_timber.errors.FeatureApplicationError`
            If one of the subprocessings cannot be applied. It names the subprocessing which failed. Then none of the
            group is applied: a group is made as a whole, and the given geometry is left as it was.

        Returns
        -------
        :class:`~compas.geometry.Brep`
            The resulting geometry.

        """
        # on a copy: some processings change the geometry they are given (e.g. a DoubleCut trims it in place), so a
        # failing subprocessing would otherwise leave some of those before it applied, depending on their type
        result = geometry.copy()
        for index, subprocessing in enumerate(self.subprocessings):
            try:
                result = subprocessing.apply(result, element)
            except FeatureApplicationError as ex:
                message = "Failed to apply subprocessing {} ({}) of the {}: {}".format(index, subprocessing.PROCESSING_NAME, self.name, ex.message)
                raise FeatureApplicationError(ex.feature_geometry, ex.element_geometry, message) from ex
        return result

    def add_subprocessing(self, subprocessing: BTLxProcessing) -> None:
        """Add a subprocessing to the end of this group.

        Parameters
        ----------
        subprocessing : :class:`~compas_timber.fabrication.BTLxProcessing`
            The processing to add. Its parameters refer to the element, not to the group.

        Examples
        --------
        >>> from compas_timber.fabrication import JackRafterCut
        >>> from compas_timber.fabrication import ProcessingGroup
        >>> group = ProcessingGroup(name="Trim")
        >>> group.add_subprocessing(JackRafterCut(start_x=100.0))
        >>> len(group.subprocessings)
        1

        """
        self.subprocessings.append(subprocessing)

    def scale(self, factor: float) -> None:
        """Scale the subprocessings of this group by a given factor.

        Parameters
        ----------
        factor : float
            The scaling factor.

        """
        for subprocessing in self.subprocessings:
            subprocessing.scale(factor)


class BTLxProcessingParams(object):
    """Base class for BTLx processing parameters. This creates the dictionary of key-value pairs for the processing as expected by the BTLx file format.

    Parameters
    ----------
    instance : :class:`BTLxProcessing`
        The instance of the processing to create parameters for.

    Attributes
    ----------
    header_attributes : OrderedDict
        The header attributes for BTLx serialization.
    attribute_map : dict
        Mapping of BTLx XML child element tag names (keys) to Python instance attribute names (values).
        Delegates to the processing instance's ATTRIBUTE_MAP class attribute.

    """

    def __init__(self, instance):
        self._instance = instance

    @property
    def header_attributes(self):
        result = OrderedDict()
        result["Name"] = self._instance.name or self._instance.PROCESSING_NAME
        result["Process"] = "yes"
        result["Priority"] = str(self._instance.priority)
        if self._instance.process_id is not None:  # else the BTLxWriter gives it one, unique in the part
            result["ProcessID"] = str(self._instance.process_id)
        if self._instance.ref_side_index is not None:
            result["ReferencePlaneID"] = str(self._instance.ref_side_index + 1)

        # Add optional header attributes if set
        if self._instance.tool_id is not None:
            result["ToolID"] = str(self._instance.tool_id)
        if self._instance.counter_sink is not None:
            result["CounterSink"] = "yes" if self._instance.counter_sink else "no"
        if self._instance.tool_position is not None:
            result["ToolPosition"] = str(self._instance.tool_position)

        return result

    @property
    def attribute_map(self):
        return self._instance.ATTRIBUTE_MAP

    def as_dict(self):
        """Returns the processing parameters as a dictionary for BTLx serialization.

        Uses ATTRIBUTE_MAP to convert Python attributes to BTLx XML format.
        Can be overridden in subclasses for custom serialization logic.

        Returns
        -------
        OrderedDict
            The processing parameters as a dictionary.
        """
        result = OrderedDict()
        for btlx_name, attr_spec in self.attribute_map.items():
            value = getattr(self._instance, attr_spec.python_name)
            result[btlx_name] = self._format_value(value)
        return result

    @staticmethod
    def _format_value(value):
        """Formats a value for BTLx serialization.

        Parameters
        ----------
        value : object
            The value to format.

        Returns
        -------
        str or dict
            The formatted value as a string, or a dictionary with formatted values.
        """
        # Check if the value is a registered complex type (e.g., Contour, DualContour)
        if type(value).__name__ in BTLxWriter.SERIALIZERS:
            return value  # Pass through unchanged for complex serialization
        elif isinstance(value, bool):
            return "yes" if value else "no"
        elif isinstance(value, (int, float)):
            return "{:.{prec}f}".format(value, prec=3)
        elif isinstance(value, str):
            return value
        elif isinstance(value, MachiningLimits):
            return {key: "yes" if val else "no" for key, val in value.as_dict().items()}
        else:
            raise ValueError("Unsupported value type for BTLx serialization: {}".format(type(value)))


class OrientationType(object):
    """Enum for the orientation of the cut.

    Attributes
    ----------
    START : literal("start")
        The start of the element is cut away.
    END : literal("end")
        The end of the element is cut away.
    """

    START = "start"
    END = "end"


class StepShapeType(object):
    """Enum for the step shape of the cut.

    Attributes
    ----------
    STEP : literal("step")
        A step shape.
    HEEL : literal("heel")
        A heel shape.
    TAPERED_HEEL : literal("taperedheel")
        A tapered heel shape.
    DOUBLE : literal("double")
        A double shape.
    """

    STEP = "step"
    HEEL = "heel"
    TAPERED_HEEL = "taperedheel"
    DOUBLE = "double"


class TenonShapeType(object):
    """Enum for the tenon shape of the cut.

    Attributes
    ----------
    AUTOMATIC : literal("automatic")
        Automatic tenon shape.
    SQUARE : literal("square")
        Square tenon shape.
    ROUND : literal("round")
        Round tenon shape.
    ROUNDED : literal("rounded")
        Rounded tenon shape.
    RADIUS : literal("radius")
        Radius tenon shape.
    """

    AUTOMATIC = "automatic"
    SQUARE = "square"
    ROUND = "round"
    ROUNDED = "rounded"
    RADIUS = "radius"


class LimitationTopType(object):
    """Enum for the top limitation of the cut.

    Attributes
    ----------
    LIMITED : literal("limited")
        Limitation to the cut.
    UNLIMITED : literal("unlimited")
        No limit to the cut.
    POCKET : literal("pocket")
        Pocket like limitation to the cut.
    """

    LIMITED = "limited"
    UNLIMITED = "unlimited"
    POCKET = "pocket"


class MachiningLimits(object):
    """Configuration class for the machining limits of the cut.

    Attributes
    ----------
    EXPECTED_KEYS : set
        The expected keys for the limits dictionary.
    face_limited_start : bool
        Limit the start face.
    face_limited_end : bool
        Limit the end face.
    face_limited_front : bool
        Limit the front face.
    face_limited_back : bool
        Limit the back face.
    face_limited_top : bool
        Limit the top face.
    face_limited_bottom : bool
        Limit the bottom face.

    """

    EXPECTED_KEYS = [
        "FaceLimitedStart",
        "FaceLimitedEnd",
        "FaceLimitedFront",
        "FaceLimitedBack",
        "FaceLimitedTop",
        "FaceLimitedBottom",
    ]

    def __init__(
        self,
        face_limited_start: bool = True,
        face_limited_end: bool = True,
        face_limited_front: bool = True,
        face_limited_back: bool = True,
        face_limited_top: bool = True,
        face_limited_bottom: bool = True,
    ):
        self.face_limited_start = face_limited_start
        self.face_limited_end = face_limited_end
        self.face_limited_front = face_limited_front
        self.face_limited_back = face_limited_back
        self.face_limited_top = face_limited_top
        self.face_limited_bottom = face_limited_bottom

    @property
    def limits(self):
        return self.as_dict()

    @classmethod
    def from_dict(cls, dictionary):
        machining_limits = cls()
        for key, value in dictionary.items():
            if key not in cls.EXPECTED_KEYS:
                raise ValueError("The key must be one of the following: ", [limit for limit in cls.EXPECTED_KEYS])

            # Convert string values to boolean
            if isinstance(value, str):
                if value.lower() == "yes":
                    value = True
                elif value.lower() == "no":
                    value = False
                else:
                    raise ValueError("String values must be 'yes' or 'no', got: {}".format(value))
            elif not isinstance(value, bool):
                raise ValueError("The values must be a boolean or 'yes'/'no' string.")

            if key == "FaceLimitedStart":
                machining_limits.face_limited_start = value
            elif key == "FaceLimitedEnd":
                machining_limits.face_limited_end = value
            elif key == "FaceLimitedFront":
                machining_limits.face_limited_front = value
            elif key == "FaceLimitedBack":
                machining_limits.face_limited_back = value
            elif key == "FaceLimitedTop":
                machining_limits.face_limited_top = value
            elif key == "FaceLimitedBottom":
                machining_limits.face_limited_bottom = value
        return machining_limits

    def as_dict(self):
        """Dynamically generate the limits dictionary with boolean values from instance attributes."""
        return {
            "FaceLimitedStart": self.face_limited_start,
            "FaceLimitedEnd": self.face_limited_end,
            "FaceLimitedFront": self.face_limited_front,
            "FaceLimitedBack": self.face_limited_back,
            "FaceLimitedTop": self.face_limited_top,
            "FaceLimitedBottom": self.face_limited_bottom,
        }


class EdgePositionType(object):
    """Enum for the edge position of the cut.

    Attributes
    ----------
    REFEDGE : literal("refedge")
        Reference edge.
    OPPEDGE : literal("oppedge")
        Opposite edge.
    """

    REFEDGE = "refedge"
    OPPEDGE = "oppedge"


class AlignmentType(object):
    """Enum for the alignment of the cut.
    Attributes
    ----------
    TOP : literal("top")
        Top alignment.
    BOTTOM : literal("bottom")
        Bottom alignment.
    LEFT : literal("left")
        Left alignment.
    RIGHT : literal("right")
        Right alignment.
    CENTER : literal("center")
        Center alignment.
    """

    TOP = "top"
    BOTTOM = "bottom"
    LEFT = "left"
    RIGHT = "right"
    CENTER = "center"


class ChamferExitType(object):
    """Enum for the shape of a chamfer's exit at a limited end.

    Attributes
    ----------
    ORTHOGONAL : literal("orthogonal")
        The chamfer ends with a face perpendicular to the element's length axis.
    ANGULAR : literal("angular")
        The chamfer runs out along a 45 degree slope.
    ROUND : literal("round")
        The chamfer runs out along an arc.
    """

    ORTHOGONAL = "orthogonal"
    ANGULAR = "angular"
    ROUND = "round"


class ChamferExitType(object):
    """Enum for the shape of a chamfer's exit at a limited end.

    Attributes
    ----------
    ORTHOGONAL : literal("orthogonal")
        The chamfer ends with a face perpendicular to the element's length axis.
    ANGULAR : literal("angular")
        The chamfer runs out along a 45 degree slope.
    ROUND : literal("round")
        The chamfer runs out along an arc.
    """

    ORTHOGONAL = "orthogonal"
    ANGULAR = "angular"
    ROUND = "round"


class Contour(Data):
    """Represens the generic contour for specific free contour processings.

    TODO: add point attributes for other types like NailContour

    Parameters
    ----------
    polyline : :class:`compas.geometry.Polyline`
        The polyline of the contour.
    depth : float
        The depth of the contour.
    depth_bounded : bool
        If True, the depth is bounded.
    inclination : list[float]
        The inclination of the contour.
    """

    def __init__(self, polyline, depth, depth_bounded=True, inclination=None):
        super(Contour, self).__init__()
        self.polyline = polyline
        self.depth = depth
        self.depth_bounded = depth_bounded
        self.inclination = inclination or [0]

    @property
    def __data__(self):
        return {"polyline": self.polyline, "depth": self.depth, "depth_bounded": self.depth_bounded, "inclination": self.inclination}

    def scale(self, factor):
        """Scale the contour by a given factor.

        Parameters
        ----------
        factor : float
            The scaling factor.

        """
        self.polyline.scale(factor)
        if self.depth is not None:
            self.depth *= factor

    def scaled(self, factor):
        """Returns a new instance of the contour with the parameters scaled by a given factor.

        Parameters
        ----------
        factor : float
            The scaling factor.

        Returns
        -------
        :class:`~compas_timber.fabrication.Contour`
            A new instance of the contour with the parameters scaled by the given factor.

        """
        # type: (float) -> Contour
        new_instance = self.copy()
        new_instance.scale(factor)
        return new_instance

    def to_brep(self):
        """Convert the contour to a COMPAS Brep object.
        Returns
        -------
        :class:`~compas.geometry.Brep`
            The brep representation of the contour.
        """
        pline_a = self.polyline.copy()
        pline_b = pline_a.translated([0, 0, -self.depth])
        if any([i != 0 for i in self.inclination]):
            if len(self.inclination) == 1:
                inclinations = [self.inclination[0] for _ in range(len(pline_a) - 1)]
            else:
                inclinations = [i for i in self.inclination]
            for i, (seg, inclination) in enumerate(zip(pline_a.lines, inclinations)):
                plane = Plane.from_points([seg.start, seg.end, seg.start + [0, 0, -1]])
                plane.rotate(math.radians(inclination), seg.direction, seg.start)
                move_polyline_segment_to_plane(pline_b, i, plane)
        pline_a.translate([0, 0, 0.001])
        pline_b.translate([0, 0, -0.001])

        return brep_from_outlines(pline_a, pline_b)


BTLxWriter.register_type_serializer(Contour.__name__, contour_to_xml)


class DualContour(Data):
    """Represens the generic contour for specific free contour processings.

    TODO: add point attributes for other types like NailContour

    Parameters
    ----------
    principal_contour : :class:`compas.geometry.Polyline`
        The principal contour of the dual contour.
    associated_contour : :class:`compas.geometry.Polyline`
        The associated contour of the dual contour. Must have same number of segments as `principal_contour`.
    depth_bounded : bool
        If True, the depth is bounded.
    """

    def __init__(self, principal_contour, associated_contour, depth_bounded=None):
        super(DualContour, self).__init__()
        self.principal_contour = principal_contour
        self.associated_contour = associated_contour
        self.depth_bounded = depth_bounded

    @property
    def __data__(self):
        return {"principal_contour": self.principal_contour, "associated_contour": self.associated_contour, "depth_bounded": self.depth_bounded}

    def scale(self, factor):
        """Scale the dual contour by a given factor.

        Parameters
        ----------
        factor : float
            The scaling factor.

        """
        self.principal_contour.scaled(factor)
        self.associated_contour.scaled(factor)
        if self.depth_bounded is not None:
            self.depth_bounded *= factor

    def scaled(self, factor):
        """Returns a new instance of the dual contour with the parameters scaled by a given factor.

        Parameters
        ----------
        factor : float
            The scaling factor.

        Returns
        -------
        :class:`~compas_timber.fabrication.DualContour`
            A new instance of the dual contour with the parameters scaled by the given factor.

        """
        # type: (float) -> DualContour
        new_instance = self.copy()
        new_instance.scale(factor)
        return new_instance

    def to_brep(self):
        pline_a = self.principal_contour.translated([0, 0, 0.001])
        pline_b = self.associated_contour.translated([0, 0, -0.001])

        return brep_from_outlines(pline_a, pline_b)


BTLxWriter.register_type_serializer(DualContour.__name__, dual_contour_to_xml)


class BTLxFromGeometryDefinition(Data):
    """Container linking a BTLx Process Type and generator function to an input geometry.
    This allows delaying the actual applying of features to a downstream component.

    Parameters
    ----------
    processing : class
        The BTLx Processing class.
    geometries : list of :class:`~compas.geometry.Geometry`
        The geometries to be used as input for the processing.
    elements : list of :class:`~compas_timber.elements.Element`
        The elements to be used as input for the processing.

    Attributes
    ----------
    processing : class
        The BTLx Processing class.
    geometries : list of :class:`~compas.geometry.Geometry`
        The geometries to be used as input for the processing.
    elements : list of :class:`~compas_timber.elements.Element`
        The elements to be used as input for the processing.
    """

    def __init__(self, processing, geometries, elements=None, **kwargs):
        super(BTLxFromGeometryDefinition, self).__init__()
        self.processing = processing
        self.geometries = geometries if isinstance(geometries, list) else [geometries]
        if elements:
            self.elements = elements if isinstance(elements, list) else [elements]
        else:
            self.elements = []
        self.kwargs = kwargs or {}

    @property
    def __data__(self):
        return {"processing": self.processing, "geometries": self.geometries, "elements": self.elements, "kwargs": self.kwargs}

    @classmethod
    def __from_data__(cls, data):
        return cls(data["processing"], data["geometries"], data["elements"], **data["kwargs"])

    def __repr__(self):
        return "{}({}, {})".format(BTLxFromGeometryDefinition.__name__, self.processing, self.geometries)

    def ToString(self):
        return repr(self)

    def transform(self, transformation):
        for geo in self.geometries:
            geo.transform(transformation)

    def transformed(self, transformation):
        copy = self.copy()
        copy.transform(transformation)
        return copy

    def feature_from_element(self, element):
        try:
            return self.processing.from_shapes_and_element(*self.geometries, element=element, **self.kwargs)
        except Exception as ex:
            raise FeatureApplicationError(self.geometries, element.blank, str(ex))
