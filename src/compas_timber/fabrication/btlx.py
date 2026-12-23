import math
import os
import uuid
import warnings
import xml.dom.minidom as MD
import xml.etree.ElementTree as ET
from abc import ABC
from abc import abstractmethod
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from datetime import datetime
from itertools import chain
from itertools import count
from typing import Iterator
from typing import Optional
from typing import Union
from warnings import warn

import compas
from compas.data import Data
from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Polygon
from compas.geometry import Polyhedron
from compas.geometry import Polyline
from compas.geometry import Transformation
from compas.geometry import Vector
from compas.geometry import angle_vectors
from compas.plugins import PluginNotInstalledError
from compas.tolerance import TOL
from compas_brep import Brep
from compas_brep.curves import NurbsCurve
from compas_brep.errors import BrepError

import compas_timber
from compas_timber.errors import BTLxProcessingError
from compas_timber.errors import FeatureApplicationError
from compas_timber.geometry import brep_difference
from compas_timber.geometry import brep_from_extruded_face
from compas_timber.geometry import brep_from_outlines
from compas_timber.geometry import oriented_polyhedron
from compas_timber.geometry import rounded_brep_from_outlines
from compas_timber.utils import correct_polyline_direction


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
    version : str, optional
        The BTLx version to declare in the file, e.g. "2.2.0". Defaults to :attr:`BTLX_VERSION`. Consumers
        may accept a processing only if the declared version covers it, so it should name a version of the
        specification which covers everything written. NURBS contour segments are defined from 2.0.0 on.
    tessellate : bool, optional
        If True, any type which registered a tessellated serializer is written through that instead, for
        consumers which do not support it. :class:`~compas_timber.fabrication.NurbsContour` registers one
        and is written as straight ``Line`` segments. The model itself is left alone. Defaults to False.


    """

    SERIALIZERS = {}
    TESSELLATED_SERIALIZERS = {}

    POINT_PRECISION = 3
    ANGLE_PRECISION = 3
    # knots and weights are parametric, not millimeters, so POINT_PRECISION would distort the curve
    NURBS_PARAM_PRECISION = 12
    BTLX_VERSION = "2.3.0"

    def __init__(self, project_name=None, company_name=None, file_name=None, comment=None, version=None, tessellate=False):
        self.company_name = company_name
        self.file_name = file_name
        self.comment = comment
        self.version = version or self.BTLX_VERSION
        self.tessellate = tessellate
        self._project_name = project_name or "COMPAS Timber Project"
        self._tolerance = TOL
        self._errors = []

    @property
    def FILE_ATTRIBUTES(self):
        """The attributes of the root ``BTLx`` element, built from :attr:`version`."""
        return OrderedDict(
            [
                ("xmlns", "https://www.design2machine.com"),
                ("Version", self.version),
                ("Language", "en"),
                ("xmlns:xsi", "http://www.w3.org/2001/XMLSchema-instance"),
                (
                    "xsi:schemaLocation",
                    "https://www.design2machine.com https://www.design2machine.com/btlx/btlx_{}.xsd".format(self.version.replace(".", "_")),
                ),
            ]
        )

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
            process_ids = count(1)
            for feature in element.features:
                try:
                    # BTLx always uses mm
                    processing = feature.scaled(1000.0) if self._tolerance.unit == "M" else feature
                    processing_element = self._create_processing(processing)
                except ValueError as ex:
                    self._errors.append(BTLxProcessingError("Failed to create processing: {}".format(ex), part, feature))
                else:
                    self._assign_process_ids(processing_element, process_ids)
                    processings_element.append(processing_element)
            part_element.append(processings_element)
        if element._geometry:
            part_element.append(part.et_shape)
        return part_element

    @classmethod
    def _assign_process_ids(cls, processing_element: ET.Element, process_ids: Iterator[int]) -> None:
        # ProcessID must be unique within a part, and non-zero. A processing knows nothing about its
        # siblings, so they are numbered here, where the whole part is known.
        if processing_element.get("ProcessID") is not None:
            processing_element.set("ProcessID", str(next(process_ids)))
        for child in processing_element:
            cls._assign_process_ids(child, process_ids)

    def _create_processing(self, processing):
        """Creates a processing element. This method creates the subprocess elements and appends them to the processing element.

        Parameters
        ----------
        processing : :class:`~compas_timber.fabrication.btlx.BTLxProcessing`
            The processing object, with its parameters in mm.

        Returns
        -------
        :class:`~xml.etree.ElementTree.Element`
            The processing element.

        """
        processing_params = processing.params
        params_dict = processing_params.as_dict()

        # the tag is the type of the processing, while its Name attribute may carry a label of its own
        processing_element = ET.Element(
            processing.PROCESSING_NAME,
            processing_params.header_attributes,
        )

        for key, value in params_dict.items():
            if isinstance(value, list):
                # repeated element:
                # <Element /><Element />
                processing_element.extend(self._element_from_complex_param(item) for item in value)
                continue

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

        if processing.subprocessings:  # TODO: expose this in Params as well so this logic only interacts with it
            parent = processing_element
            if processing.WRAPS_SUBPROCESSINGS:
                parent = ET.Element("Processings")
                processing_element.insert(0, parent)
            for subprocessing in processing.subprocessings:
                parent.append(self._create_processing(subprocessing))
        return processing_element

    def _element_from_complex_param(self, param):
        type_name = type(param).__name__
        serializer = self.TESSELLATED_SERIALIZERS.get(type_name) if self.tessellate else None
        serializer = serializer or self.SERIALIZERS.get(type_name)
        if not serializer:
            raise ValueError("No serializer found for type: {}".format(type(param)))
        return serializer(param)

    @classmethod
    def register_type_serializer(cls, type_, serializer, tessellated=None):
        """Register a type and its serializer.

        Parameters
        ----------
        type_ : str
            The name of the type to be serialized, i.e. its ``__name__`` attribute.
        serializer : callable
            The serializer function. Takes an instance of the named type and returns an XML element which corresponds with it.
        tessellated : callable, optional
            The serializer to use instead when the writer was asked to tessellate, for a type which not
            every BTLx consumer supports. If none is given, the type is written the same way either way.

        """
        cls.SERIALIZERS[type_] = serializer
        if tessellated:
            cls.TESSELLATED_SERIALIZERS[type_] = tessellated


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

    SHAPE_CELL = 1.0  # the size of the grid cells the shape's points are sorted into: more than their tolerance

    @classmethod
    def _cell(cls, point):
        return tuple(int(math.floor(value / cls.SHAPE_CELL)) for value in point)

    @classmethod
    def _find_point(cls, point, points, cells):
        """The index of the first of `points` equal to `point` (within the tolerance, as `points.index(point)`), or
        None; looking only at those in the cells around it, as the shape of a part with many vertices took minutes
        with `in` and `index`, which compare it with all of them."""
        x, y, z = cls._cell(point)
        found = None
        for i in (x - 1, x, x + 1):
            for j in (y - 1, y, y + 1):
                for k in (z - 1, z, z + 1):
                    for index in cells.get((i, j, k), ()):
                        if (found is None or index < found) and points[index] == point:
                            found = index
        return found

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
            brep_vertex_cells = {}  # the indices of the points, by the cell of a coarse grid they lie in
            brep_indices = []
            scaled_geometry = self.element.geometry.scaled(self._scale_factor)
            for face in scaled_geometry.faces:
                pts = []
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

                if len(pts) != len(face.edges):
                    print("edge count doesnt match point count, BTLxPart shape will be incorrect")

                if len(pts) > 2:
                    # only now: a face with fewer corners, such as a sliver without area which a boolean operation can
                    # leave between faces lying on one another, has no frame.
                    # not `face.surface.frame_at()`: a planar face's surface is a Plane, which has none.
                    try:
                        frame = face.frame_at()
                    except ValueError:  # a sliver whose corners, but for fewer than three, coincide: left out as well
                        continue
                    pts = correct_polyline_direction(pts, frame.normal)
                    for pt in pts:
                        index = self._find_point(pt, brep_vertex_points, brep_vertex_cells)
                        if index is None:
                            index = len(brep_vertex_points)
                            brep_vertex_points.append(pt)
                            brep_vertex_cells.setdefault(self._cell(pt), []).append(index)
                        brep_indices.append(index)
                    brep_indices.append(-1)

            brep_indices_string = "".join(str(index) + " " for index in brep_indices)

            xform = Transformation.from_frame_to_frame(self.frame, Frame((0, 0, 0), (1, 0, 0), (0, 1, 0)))
            strings = []
            for point in brep_vertex_points:
                point.transform(xform)
                strings.append("{:.{prec}f} {:.{prec}f} {:.{prec}f} ".format(point.x, point.y, point.z, prec=3))
            brep_vertices_string = "".join(strings).replace("-", "")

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
    default : object, optional
        The default value. Only used by :class:`ParametricProcessing`.
    limits : tuple(float, float), optional
        The inclusive (min, max) range of the value. Only used by :class:`ParametricProcessing`.
    choices : tuple, optional
        The allowed values. Only used by :class:`ParametricProcessing`.
    scales : bool, optional
        True if the value is a length, which changes with the model's units. Only used by :class:`ParametricProcessing`.
    multiple : bool, optional
        True if the element can repeat. The python attribute is then a list.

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
    default: object = None
    limits: tuple = None  # type: ignore
    choices: tuple = None  # type: ignore
    scales: bool = False
    multiple: bool = False


class BTLxProcessing(Data, ABC):
    """Abstract base class for BTLx Processing.

    Attributes
    ----------
    ref_side_index : int
        The reference side, zero-based, index of the element to be cut. 0-5 correspond to RS1-RS6. Defaults to 0 (RS1).
    priority : int
        The priority of the process.
    process_id : int
        The process ID.
    tool_id : int, optional
        The tool ID for the processing. Only used by specific processing types.
    counter_sink : bool, optional
        If True, the processing creates a counter sink. Only used by specific processing types.
    tool_position : :class:`~compas_timber.fabrication.AlignmentType`
        The position of the tool relative to the beam. Can be 'left', 'center', or 'right'. Only used by specific processing types.
    name : str, optional
        A label of the processing, e.g. the face of a joint it makes, written as its ``Name`` in BTLx. If None,
        ``PROCESSING_NAME`` is written instead.
    PROCESSING_NAME : str
        The name of the process.
    ATTRIBUTE_MAP : dict
        Mapping of BTLx XML attribute names to Python attribute names.
    HEADER_ATTRIBUTE_MAP : dict
        Mapping of BTLx XML header attribute names (in XML attributes) to Python parameter names with converters.
    is_joinery : bool
        If True, the process is a result of joinery process.
    params : :class:`~compas_timber.fabrication.BTLxProcessingParams`
        The BTLx processing parameters for serialization.

    """

    HAS_REFERENCE_PLANE = True  # False for the processings which the BTLx schema derives from ProcessingBaseType
    WRAPS_SUBPROCESSINGS = False  # True if the BTLx schema nests the subprocessings in a <Processings> element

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

    @property
    def __data__(self):
        data = {"ref_side_index": self.ref_side_index, "priority": self.priority, "process_id": self.process_id, "is_joinery": self.is_joinery}
        if self._name is not None:
            data["name"] = self._name
        return data

    def __init__(self, ref_side_index=None, priority=0, process_id=0, tool_id=None, counter_sink=None, tool_position=None, name=None, process=None, is_joinery=True):
        super(BTLxProcessing, self).__init__()
        self._ref_side_index = None
        self._priority = priority
        self._process_id = process_id
        self.ref_side_index = ref_side_index or 0
        self.subprocessings = None
        self._is_joinery = is_joinery
        self._name = name
        self._process = process
        # Optional header attributes - set by subclasses if needed
        self._tool_id = tool_id
        self._counter_sink = counter_sink
        self._tool_position = tool_position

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

    @property
    def name(self):
        return self._name

    @name.setter
    def name(self, value):
        # a label of this processing, such as the face of a joint it makes. It is written as the Name attribute of the
        # processing in BTLx, which is otherwise the processing's type
        self._name = value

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

    def add_subprocessing(self, subprocessing):
        """Add a nested subprocessing."""
        if not self.subprocessings:
            self.subprocessings = []
        self.subprocessings.append(subprocessing)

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
        if self.subprocessings:
            new_instance.subprocessings = [subprocessing.scaled(factor) for subprocessing in self.subprocessings]
        return new_instance


def _spec_property(spec):
    """Creates the validated property of an :class:`AttributeSpec`."""
    attr_name = "_" + spec.python_name

    def getter(self):
        return getattr(self, attr_name)

    def setter(self, value):
        if value is not None:
            if spec.limits and not spec.limits[0] <= value <= spec.limits[1]:
                raise ValueError("{} must be between {} and {}. Got: {}".format(spec.python_name, spec.limits[0], spec.limits[1], value))
            if spec.choices and value not in spec.choices:
                raise ValueError("{} must be one of {}. Got: {}".format(spec.python_name, spec.choices, value))
            if spec.type is bool and not isinstance(value, bool):
                raise ValueError("{} must be a boolean. Got: {}".format(spec.python_name, value))
        setattr(self, attr_name, value)

    return property(getter, setter)


class ParametricProcessing(BTLxProcessing):
    """Base class for processings which are fully described by the entries of their ``ATTRIBUTE_MAP``.

    Each :class:`AttributeSpec` provides a validated property, a keyword argument of ``__init__``, an entry of ``__data__``
    and, if it is a length, scaling. A property defined explicitly on the subclass takes precedence over the generated one.

    The entries of ``ATTRIBUTE_MAP`` must follow the order of the elements in the BTLx schema, which is an `xs:sequence`.

    """

    def __init_subclass__(cls, **kwargs):
        for spec in cls.__dict__.get("ATTRIBUTE_MAP", {}).values():
            if spec.python_name not in cls.__dict__:
                setattr(cls, spec.python_name, _spec_property(spec))
        super(ParametricProcessing, cls).__init_subclass__(**kwargs)

    def __init__(self, **kwargs):
        values = {spec.python_name: kwargs.pop(spec.python_name, spec.default) for spec in self.ATTRIBUTE_MAP.values()}
        subprocessings = kwargs.pop("subprocessings", None)
        super(ParametricProcessing, self).__init__(**kwargs)
        self.subprocessings = subprocessings
        for name, value in values.items():
            setattr(self, name, value)

    @property
    def __data__(self):
        data = super(ParametricProcessing, self).__data__
        for spec in self.ATTRIBUTE_MAP.values():
            data[spec.python_name] = getattr(self, spec.python_name)
        for name in ("tool_id", "counter_sink", "tool_position"):
            if getattr(self, name) is not None:
                data[name] = getattr(self, name)
        if self.subprocessings:
            data["subprocessings"] = self.subprocessings
        return data

    def scale(self, factor):
        """Scale the length parameters of this processing.

        Parameters
        ----------
        factor : float
            The scaling factor.

        """
        for spec in self.ATTRIBUTE_MAP.values():
            value = getattr(self, spec.python_name)
            if spec.scales and value is not None:
                setattr(self, spec.python_name, value * factor)
        for subprocessing in self.subprocessings or []:
            subprocessing.scale(factor)

    def volumes_from_params_and_element(self, element):
        """The volumes this processing removes from the element.

        Processings which leave the element's volume as it is (e.g. marking, or nailing) have no volumes.

        Parameters
        ----------
        element : :class:`~compas_timber.base.TimberElement`
            The element this processing is applied to.

        Returns
        -------
        list(:class:`~compas.geometry.Polyhedron` or :class:`~compas_brep.Brep`)
            The volumes, in model coordinates.

        """
        return []

    def apply(self, geometry, element):
        """Subtract the volumes of this processing from the element's geometry.

        Parameters
        ----------
        geometry : :class:`~compas_brep.Brep`
            The element's geometry, in the element's local coordinates.
        element : :class:`~compas_timber.base.TimberElement`
            The element this processing is applied to.

        Raises
        ------
        :class:`~compas_timber.errors.FeatureApplicationError`
            If a volume cannot be generated or subtracted.

        Returns
        -------
        :class:`~compas_brep.Brep`
            The resulting geometry.

        """
        try:
            volumes = self.volumes_from_params_and_element(element)
        except Exception as ex:
            raise FeatureApplicationError(None, geometry, "Failed to generate the {} volume: {}".format(self.PROCESSING_NAME, ex))

        for volume in volumes:
            if isinstance(volume, Polyhedron):
                volume = Brep.from_mesh(oriented_polyhedron(volume).to_mesh())
            local_volume = volume.transformed(element.transformation_to_local())
            try:
                pieces = brep_difference(geometry, local_volume)
                # a removal can split the element, which is one solid, so its largest piece is what remains of it. Where
                # there is one piece its volume is not asked for: in Rhino that took longer than the boolean itself
                geometry = pieces[0] if len(pieces) == 1 else max(pieces, key=lambda piece: piece.volume)
            except Exception as ex:
                raise FeatureApplicationError(volume, geometry.transformed(element.modeltransformation), "Failed to subtract the {} volume: {}".format(self.PROCESSING_NAME, ex))

        for subprocessing in self.subprocessings or []:
            geometry = subprocessing.apply(geometry, element)
        return geometry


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
        result["ProcessID"] = str(self._instance.process_id)
        if self._instance.HAS_REFERENCE_PLANE:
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
            if value is None:  # optional in the schema, and without a default value
                continue
            result[btlx_name] = str(int(value)) if attr_spec.type is int else self._format_value(value)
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
        elif isinstance(value, list):
            return [BTLxProcessingParams._format_value(item) for item in value]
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


def _inclined_bottom_polyline(polyline, depth, inclinations):
    """Returns the outline of a contour at its depth, with the wall of each segment tilted by its inclination.

    The wall of a segment is the vertical plane through it, rotated about the segment by its inclination. Each
    corner of the outline at the depth is where the walls of the two segments meeting there cross, which also holds
    for nearly collinear neighbours, such as the segments of a tessellated curve.

    Where walls lean towards the inside of a convex corner, a segment shorter than the distance the walls move would
    turn over at the depth. Such a segment shrinks to a point instead, where the walls of its remaining neighbours
    cross, as an offset curve does. Segments are removed one at a time, the shortest first, as a turned over neighbour
    can make a longer segment look turned over too. The result then holds a repeated point for each removed segment.

    Parameters
    ----------
    polyline : :class:`compas.geometry.Polyline`
        The contour, in the XY plane of the reference side.
    depth : float
        The depth of the contour, along -Z.
    inclinations : list[float]
        The inclination of each segment, in degrees.

    Returns
    -------
    :class:`compas.geometry.Polyline`
        The outline at the depth, with as many points as `polyline`.

    Raises
    ------
    ValueError
        If the walls of a closed contour meet before the depth, so that it has no outline there.

    """
    lines = polyline.lines
    offsets = []  # per segment, from its points down its wall to the depth
    for line, inclination in zip(lines, inclinations):
        wall = Plane.from_points([line.start, line.end, line.start + [0, 0, -1]])
        wall.rotate(math.radians(inclination), line.direction, line.start)
        down = wall.normal.cross(line.direction)
        if down.z > 0:
            down = -down
        offsets.append(down * (depth / -down.z))

    def at_depth(point, segment_before, segment_after):
        segments = [s for s in (segment_before, segment_after) if s is not None]
        if len(segments) == 1:
            return point + offsets[segments[0]]
        a, b = segments
        start_a, start_b = lines[a].start + offsets[a], lines[b].start + offsets[b]
        dir_a, dir_b = lines[a].direction, lines[b].direction
        cross = dir_a.x * dir_b.y - dir_a.y * dir_b.x
        if abs(cross) < 1e-9:  # in line: both walls reach the same point
            return Point(*((point + offsets[a] + point + offsets[b]) * 0.5))
        delta = start_b - start_a
        t = (delta.x * dir_b.y - delta.y * dir_b.x) / cross
        return start_a + dir_a * t

    points = list(polyline.points)
    count = len(lines)
    closed = polyline.is_closed
    vanished = set()

    def remaining(segment, step):
        """The first segment from `segment` on in the direction `step` which has not vanished, or None."""
        for _ in range(count):
            if not closed and not 0 <= segment < count:
                return None
            segment %= count
            if segment not in vanished:
                return segment
            segment += step
        return None

    while True:
        # a point lies between the segment before it and the one after it
        result = [Point(*at_depth(point, remaining(index - 1, -1), remaining(index, 1))) for index, point in enumerate(points)]
        if closed:
            result[-1] = result[0]
        turned = [k for k in range(count) if k not in vanished and (result[k + 1] - result[k]).dot(lines[k].direction) < -1e-9]
        if not turned:
            return Polyline(result)
        if closed and count - len(vanished) <= 3:
            # what is left would have no area: the walls meet before the depth
            raise ValueError("The inclined walls of the contour meet before its depth of {}.".format(depth))
        if len(vanished) + 2 >= count:
            return Polyline(result)
        vanished.add(min(turned, key=lambda k: lines[k].length))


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
            pline_b = _inclined_bottom_polyline(pline_a, self.depth, inclinations)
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
    rounded : bool, optional
        If True, the runs of short pieces in the contours stand for arcs, and the geometry has one curved face for each
        where the Brep backend can make it. It makes no difference to the BTLx output. Defaults to False.
    """

    def __init__(self, principal_contour, associated_contour, depth_bounded=None, rounded=False):
        super(DualContour, self).__init__()
        self.principal_contour = principal_contour
        self.associated_contour = associated_contour
        self.depth_bounded = depth_bounded
        self.rounded = rounded

    @property
    def __data__(self):
        return {
            "principal_contour": self.principal_contour,
            "associated_contour": self.associated_contour,
            "depth_bounded": self.depth_bounded,
            "rounded": self.rounded,
        }

    def scale(self, factor):
        """Scale the dual contour by a given factor.

        Parameters
        ----------
        factor : float
            The scaling factor.

        """
        self.principal_contour.scale(factor)
        self.associated_contour.scale(factor)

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
        """Convert the dual contour to a COMPAS Brep object.

        The contours are moved a little apart, so that the solid reaches past the faces they lie on. Each point is moved
        along the line to its counterpart on the other contour, so that the sides stay planar where the contours are not
        parallel, as when the associated contour lies on a tilted plane.

        Returns
        -------
        :class:`~compas.geometry.Brep`
            The brep representation of the dual contour.

        """
        principal, associated = self.principal_contour.points, self.associated_contour.points
        normals = [Polygon(points[:-1]).normal for points in (principal, associated)]
        pline_a, pline_b = [], []
        for a, b in zip(principal, associated):
            along = Vector.from_start_end(b, a)  # from the associated contour to the principal one
            moved = []
            for point, normal, sign in ((a, normals[0], 1.0), (b, normals[1], -1.0)):
                reach = abs(along.dot(normal))
                if reach < 1e-9:  # the line lies in the contour's plane: move square to it
                    moved.append(point + normal * (0.001 * sign if normal.z >= 0 else -0.001 * sign))
                else:
                    moved.append(point + along * (0.001 * sign / reach))
            pline_a.append(moved[0])
            pline_b.append(moved[1])
        make_brep = rounded_brep_from_outlines if self.rounded else brep_from_outlines
        return make_brep(Polyline(pline_a), Polyline(pline_b))


BTLxWriter.register_type_serializer(DualContour.__name__, dual_contour_to_xml)


# BTLx stores the knot vector in the "reduced" form also used by Rhino/OpenNURBS: the first and the last
# knot of the standard vector are omitted, so that ``len(knots) == count + degree - 1``. That is what the
# worked example in the BTLx 2.3.0 specification shows (10 control points, degree 3, 12 knots). The
# annotation in the official XSD instead claims ``count + degree``, which matches no established
# convention and is taken to be a mistake in the documentation.


def knotvector_to_btlx(knotvector: list[float]) -> list[float]:
    """Converts a standard knot vector to the reduced form used by BTLx.

    Parameters
    ----------
    knotvector
        The full knot vector, of length ``count + degree + 1``.

    Returns
    -------
    list[float]
        The knot vector without its first and last value, of length ``count + degree - 1``.

    """
    if len(knotvector) < 3:
        raise ValueError("A knot vector must have at least three values, got: {}".format(len(knotvector)))
    return list(knotvector[1:-1])


def knotvector_from_btlx(knots: list[float]) -> list[float]:
    """Converts a BTLx knot vector to the standard form.

    Parameters
    ----------
    knots
        The knot vector as found in a BTLx file, of length ``count + degree - 1``.

    Returns
    -------
    list[float]
        The full knot vector, of length ``count + degree + 1``.

    """
    knots = list(knots)
    if not knots:
        raise ValueError("A BTLx knot vector must have at least one value.")
    return [knots[0]] + knots + [knots[-1]]


def nurbs_curve_from_btlx(points: list[Point], weights: list[float], knots: list[float], degree: int) -> NurbsCurve:
    """Creates a NURBS curve from the parameters as they appear in a BTLx ``NURBS`` element.

    Parameters
    ----------
    points
        The control points.
    weights
        The weight of each control point.
    knots
        The knot vector in BTLx form, see :func:`knotvector_from_btlx`.
    degree
        The degree of the curve.

    Returns
    -------
    NurbsCurve
        The resulting curve.

    """
    unique_knots, multiplicities = _compress_knotvector(knotvector_from_btlx(knots))
    return NurbsCurve.from_parameters(points, weights, unique_knots, multiplicities, degree)


def _compress_knotvector(knotvector: list[float]) -> tuple[list[float], list[int]]:
    unique_knots = []
    multiplicities = []
    for knot in knotvector:
        if unique_knots and TOL.is_close(knot, unique_knots[-1]):
            multiplicities[-1] += 1
        else:
            unique_knots.append(knot)
            multiplicities.append(1)
    return unique_knots, multiplicities


def _insert_knot(homogeneous_points: list[list[float]], knotvector: list[float], degree: int, u: float) -> tuple[list[list[float]], list[float]]:
    # Boehm's algorithm, on control points in homogeneous form ``[w * x, w * y, w * z, w]``
    span = None
    for index in range(len(knotvector) - 1):
        if knotvector[index] <= u < knotvector[index + 1]:
            span = index
            break
    if span is None:
        raise ValueError("Knot {} is outside of the knot vector.".format(u))

    new_points = []
    for index in range(len(homogeneous_points) + 1):
        if index <= span - degree:
            new_points.append(list(homogeneous_points[index]))
        elif index <= span:
            span_length = knotvector[index + degree] - knotvector[index]
            alpha = 0.0 if span_length == 0 else (u - knotvector[index]) / span_length
            previous = homogeneous_points[index - 1]
            current = homogeneous_points[index]
            new_points.append([alpha * c + (1.0 - alpha) * p for c, p in zip(current, previous)])
        else:
            new_points.append(list(homogeneous_points[index - 1]))

    return new_points, knotvector[: span + 1] + [u] + knotvector[span + 1 :]


def _curve_from_homogeneous(homogeneous_points: list[list[float]], knotvector: list[float], degree: int) -> NurbsCurve:
    points = [Point(point[0] / point[3], point[1] / point[3], point[2] / point[3]) for point in homogeneous_points]
    weights = [point[3] for point in homogeneous_points]
    unique_knots, multiplicities = _compress_knotvector(knotvector)
    return NurbsCurve.from_parameters(points, weights, unique_knots, multiplicities, degree)


def split_nurbs_curve(curve: NurbsCurve, u: Optional[float] = None) -> tuple[NurbsCurve, NurbsCurve]:
    """Splits a NURBS curve in two at the parameter `u`.

    The knot `u` is inserted until its multiplicity equals the degree of the curve, at which point the
    curve passes through one of its control points and can be divided there. The two halves together
    describe exactly the same geometry as `curve`.

    Parameters
    ----------
    curve
        The curve to split.
    u
        The parameter to split at. Defaults to the middle of the curve's domain.

    Returns
    -------
    tuple[NurbsCurve, NurbsCurve]
        The two halves of the curve.

    """
    degree = curve.degree
    knotvector = list(curve.knotvector)
    domain_start, domain_end = curve.domain
    if u is None:
        u = 0.5 * (domain_start + domain_end)
    if not domain_start < u < domain_end:
        raise ValueError("Cannot split at {}, which is not inside the curve's domain {}.".format(u, curve.domain))

    homogeneous_points = [[point[0] * weight, point[1] * weight, point[2] * weight, weight] for point, weight in zip(curve.points, curve.weights)]

    multiplicity = sum(1 for knot in knotvector if TOL.is_close(knot, u))
    for _ in range(degree - multiplicity):
        homogeneous_points, knotvector = _insert_knot(homogeneous_points, knotvector, degree, u)

    # with u at multiplicity `degree` the curve interpolates the control point just before the knot run
    first = next(index for index, knot in enumerate(knotvector) if TOL.is_close(knot, u))
    left = _curve_from_homogeneous(homogeneous_points[:first], knotvector[:first] + [u] * (degree + 1), degree)
    right = _curve_from_homogeneous(homogeneous_points[first - 1 :], [u] * (degree + 1) + knotvector[first + degree :], degree)
    return left, right


class NurbsContour(Data):
    """Represents a contour which is composed of NURBS curves and/or straight lines.

    In BTLx a NURBS curve is not a processing of its own. It is one of the segment types a contour can be
    made of, next to ``Line`` and ``Arc`` (see ``NURBSCurveType`` and ``FreeContourType`` in BTLx 2.3.0).
    This class is therefore the NURBS counterpart of :class:`~compas_timber.fabrication.Contour` and is
    meant to be handed to a :class:`~compas_timber.fabrication.FreeContour` processing. It serializes to the
    same ``Contour`` element, but with ``NURBS`` children instead of, or next to, ``Line`` children.

    As required by the specification, consecutive segments must be connected, and each NURBS segment must be
    clamped, i.e. it must start at its first control point and end at its last one.

    Not every consumer implements NURBS segments. :meth:`to_contour` produces an equivalent contour of
    straight segments for those, which ``BTLxWriter(tessellate=True)`` applies on the way out.

    Parameters
    ----------
    segments : list[:class:`compas_brep.curves.NurbsCurve` or :class:`compas.geometry.Line`]
        The segments of the contour, in order.
    depth : float
        The depth of the contour.
    depth_bounded : bool, optional
        If True, the depth is bounded.
    inclination : list[float], optional
        Either a single value which applies to all segments, or one value per segment. Defaults to ``[0]``.
    tessellation_count : int, optional
        The number of straight sub-segments each NURBS segment is approximated with when generating the
        geometry of the contour. This affects only the resulting geometry, not the BTLx output.

    Attributes
    ----------
    start_point : :class:`compas.geometry.Point`
        The start point of the contour, i.e. the start of its first segment.
    is_closed : bool
        True if the last segment of the contour ends where its first segment starts.

    """

    def __init__(
        self,
        segments: list[Union[NurbsCurve, Line]],
        depth: float,
        depth_bounded: bool = True,
        inclination: Optional[list[float]] = None,
        tessellation_count: int = 64,
    ):
        super(NurbsContour, self).__init__()
        self.segments = segments
        self.depth = depth
        self.depth_bounded = depth_bounded
        self.inclination = inclination or [0]
        self.tessellation_count = tessellation_count

    @property
    def __data__(self):
        return {
            "segments": self.segments,
            "depth": self.depth,
            "depth_bounded": self.depth_bounded,
            "inclination": self.inclination,
            "tessellation_count": self.tessellation_count,
        }

    @property
    def segments(self) -> list[Union[NurbsCurve, Line]]:
        return self._segments

    @segments.setter
    def segments(self, value: list[Union[NurbsCurve, Line]]):
        segments = []
        for segment in value:
            if not isinstance(segment, (NurbsCurve, Line)):
                raise ValueError("Contour segments must be NurbsCurve or Line, got: {}".format(type(segment)))

            if isinstance(segment, Line):
                if TOL.is_allclose(segment.start, segment.end, atol=1e-6):
                    raise ValueError("A contour segment cannot start where it ends, its length would be zero.")
                segments.append(segment)
                continue

            self._verify_clamped(segment)
            if TOL.is_allclose(segment.points[0], segment.points[-1], atol=1e-6):
                # BTLx has no segment which starts where it ends; the specification spells this out for
                # circles ("A circle must be defined with 2 arcs a 180 degrees")
                segments.extend(split_nurbs_curve(segment))
            else:
                segments.append(segment)

        if not segments:
            raise ValueError("A NurbsContour must have at least one segment.")
        for index, (segment, next_segment) in enumerate(zip(segments[:-1], segments[1:])):
            end = self._segment_end_point(segment)
            start = self._segment_start_point(next_segment)
            if not TOL.is_allclose(end, start, atol=1e-6):
                raise ValueError("Segment {} ends at {} but segment {} starts at {}. Segments must be connected.".format(index, end, index + 1, start))
        self._segments = segments

    @property
    def start_point(self) -> Point:
        return self._segment_start_point(self.segments[0])

    @property
    def is_closed(self) -> bool:
        return TOL.is_allclose(self._segment_end_point(self.segments[-1]), self.start_point, atol=1e-6)

    @staticmethod
    def _verify_clamped(curve: NurbsCurve) -> None:
        # BTLx identifies the ends of a NURBS segment with its first and last control point, so an
        # unclamped curve cannot be attached to its neighbours in a way the specification defines
        start, end = curve.domain
        if not TOL.is_allclose(curve.point_at(start), curve.points[0], atol=1e-6) or not TOL.is_allclose(curve.point_at(end), curve.points[-1], atol=1e-6):
            raise ValueError("BTLx can only represent clamped NURBS curves, i.e. curves which start at their first and end at their last control point.")

    @staticmethod
    def _segment_start_point(segment: Union[NurbsCurve, Line]) -> Point:
        return Point(*segment.start) if isinstance(segment, Line) else Point(*segment.points[0])

    @staticmethod
    def _segment_end_point(segment: Union[NurbsCurve, Line]) -> Point:
        return Point(*segment.end) if isinstance(segment, Line) else Point(*segment.points[-1])

    def _segment_to_points(self, segment: Union[NurbsCurve, Line]) -> list[Point]:
        if isinstance(segment, Line):
            return [Point(*segment.start), Point(*segment.end)]
        return segment.to_polyline(self.tessellation_count).points

    def _inclination_per_subsegment(self) -> list[float]:
        # one value per straight sub-segment of to_polyline(); a single, global inclination is passed
        # through unchanged, as Contour expresses it the same way
        if len(self.inclination) == 1:
            return list(self.inclination)
        if len(self.inclination) != len(self.segments):
            raise ValueError("Expected either one inclination value or one per segment ({}), got: {}".format(len(self.segments), len(self.inclination)))
        expanded = []
        for segment, inclination in zip(self.segments, self.inclination):
            expanded.extend([inclination] * (len(self._segment_to_points(segment)) - 1))
        return expanded

    def to_polyline(self) -> Polyline:
        """Approximates the contour with a polyline.

        Returns
        -------
        :class:`compas.geometry.Polyline`
            The polyline which approximates this contour. NURBS segments are tessellated with
            ``tessellation_count`` straight sub-segments each.

        """
        points = []
        for segment in self.segments:
            segment_points = self._segment_to_points(segment)
            points.extend(segment_points[1:] if points else segment_points)
        return Polyline(points)

    def to_contour(self) -> Contour:
        """Converts this contour to an equivalent polyline based :class:`Contour`.

        The NURBS segments are tessellated into straight segments, so the result contains no NURBS at all
        and is written as a contour of ``Line`` elements. How closely it follows the curve is governed by
        ``tessellation_count``.

        Use this when the consumer does not support NURBS contour segments; ``BTLxWriter(tessellate=True)``
        calls it for every NURBS contour it writes. Lignocam's BtlViewer, for one, parses them but never
        assigns the segment an end point, so the contour collapses onto its start point instead of failing
        outright.

        Returns
        -------
        :class:`~compas_timber.fabrication.Contour`
            The tessellated contour.

        """
        return Contour(self.to_polyline(), self.depth, depth_bounded=self.depth_bounded, inclination=self._inclination_per_subsegment())

    def to_brep(self):
        """Convert the contour to a COMPAS Brep object.

        The NURBS segments are kept exact: the contour bounds a planar face, which is extruded straight down by the
        depth. Walls inclined by `inclination`, and backends which can't make a face from curves, fall back on the
        solid of the tessellated polyline, as :meth:`to_contour` gives it. Like that of a :class:`Contour`, the solid
        reaches a little above and below the contour, so that it cuts through the faces it ends at.

        Returns
        -------
        :class:`~compas.geometry.Brep`
            The brep representation of the contour.

        """
        if all(TOL.is_zero(angle) for angle in self.inclination):
            try:
                return self._extruded()
            except (NotImplementedError, TypeError, ValueError, RuntimeError, AttributeError, PluginNotInstalledError, BrepError):
                pass  # e.g. a backend which makes faces from polylines only, or a curve crossing itself
        return self.to_contour().to_brep()

    def _extruded(self):
        curves = [segment if isinstance(segment, NurbsCurve) else NurbsCurve.from_line(segment) for segment in self.segments]
        face = Brep.from_curves(curves)
        face.translate([0, 0, 0.001])
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="cap_ends parameter is not implemented")
            solid = brep_from_extruded_face(face, Vector(0, 0, -self.depth - 0.002))
        if not solid.is_solid:
            raise ValueError("The contour doesn't bound one face.")
        return solid

    def scale(self, factor: float) -> None:
        """Scale the contour by a given factor.

        Parameters
        ----------
        factor
            The scaling factor.

        """
        for segment in self.segments:
            segment.scale(factor)
        if self.depth is not None:
            self.depth *= factor

    def scaled(self, factor: float) -> "NurbsContour":
        """Returns a new instance of the contour with the parameters scaled by a given factor.

        Parameters
        ----------
        factor
            The scaling factor.

        Returns
        -------
        NurbsContour
            A new instance of the contour with the parameters scaled by the given factor.

        """
        new_instance = self.copy()
        new_instance.scale(factor)
        return new_instance


def _set_point_attributes(element: ET.Element, point: Point, weight: Optional[float] = None) -> None:
    element.set("X", "{:.{prec}f}".format(point[0], prec=BTLxWriter.POINT_PRECISION))
    element.set("Y", "{:.{prec}f}".format(point[1], prec=BTLxWriter.POINT_PRECISION))
    element.set("Z", "{:.{prec}f}".format(point[2], prec=BTLxWriter.POINT_PRECISION))
    if weight is not None:
        element.set("W", "{:.{prec}f}".format(weight, prec=BTLxWriter.NURBS_PARAM_PRECISION))


def nurbs_contour_to_xml(contour: NurbsContour) -> ET.Element:
    """Converts a NurbsContour to an XML element.

    The result is a ``Contour`` element, same as for :class:`~compas_timber.fabrication.Contour`, whose
    children are ``NURBS`` and ``Line`` elements.

    Parameters
    ----------
    contour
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
        root.set("DepthBounded", "yes")

    _set_point_attributes(ET.SubElement(root, "StartPoint"), contour.start_point)

    single_inclination = len(contour.inclination) == 1
    if single_inclination:
        root.set("Inclination", "{:.{prec}f}".format(contour.inclination[0], prec=BTLxWriter.ANGLE_PRECISION))
    elif len(contour.inclination) != len(contour.segments):
        raise ValueError("Expected either one inclination value or one per segment ({}), got: {}".format(len(contour.segments), len(contour.inclination)))

    for index, segment in enumerate(contour.segments):
        attributes = {}
        if not single_inclination:
            attributes["Inclination"] = "{:.{prec}f}".format(contour.inclination[index], prec=BTLxWriter.ANGLE_PRECISION)

        if isinstance(segment, Line):
            line = ET.SubElement(root, "Line", attributes)
            _set_point_attributes(ET.SubElement(line, "EndPoint"), segment.end)
        else:
            attributes["Degree"] = str(segment.degree)
            attributes["Count"] = str(len(segment.points))
            nurbs = ET.SubElement(root, "NURBS", attributes)
            control_points = ET.SubElement(nurbs, "ControlPoints")
            for point, weight in zip(segment.points, segment.weights):
                _set_point_attributes(ET.SubElement(control_points, "ControlPoint"), point, weight=weight)
            knots = ET.SubElement(nurbs, "Knots")
            knots.text = " ".join("{:.{prec}f}".format(knot, prec=BTLxWriter.NURBS_PARAM_PRECISION) for knot in knotvector_to_btlx(segment.knotvector))

    return root


def nurbs_contour_to_tessellated_xml(contour: NurbsContour) -> ET.Element:
    """Converts a NurbsContour to a ``Contour`` element made only of straight ``Line`` segments.

    This is what :class:`BTLxWriter` writes for a NurbsContour when it was constructed with
    ``tessellate=True``. See :meth:`NurbsContour.to_contour`.

    Parameters
    ----------
    contour
        The contour to be converted.

    Returns
    -------
    :class:`~xml.etree.ElementTree.Element`
        The element which represents the contour, with no ``NURBS`` children.

    """
    return contour_to_xml(contour.to_contour())


BTLxWriter.register_type_serializer(NurbsContour.__name__, nurbs_contour_to_xml, tessellated=nurbs_contour_to_tessellated_xml)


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
