from compas_joining.errors import FastenerApplicationError
from compas_joining.errors import FeatureApplicationError
from compas_joining.errors import JoiningError


class BeamJoiningError(JoiningError):
    """Indicates that an error has occurred while trying to join two or more beams.

    This error should indicate that an error has occurred while calculating the features which
    should be applied by this joint.

    `debug_geometries` is always expected to be in the model's global coordinate system, e.g. the
    planes/boxes involved are typically taken directly from beam properties such as `ref_sides` or
    `blank`, which are already expressed in model space.

    Attributes
    ----------
    beams : list(:class:`~compas_timber.elements.Beam`)
        The beams that were supposed to be joined. Same as `elements`.
    debug_geometries : list(:class:`~compas.geometry.Geometry`)
        A list of geometries, in model space, that can be used to visualize the error.
    debug_info : str
        A string containing debug information about the error.
    joint : :class:`~compas_timber.connections.Joint`
        The joint that was supposed to join the beams.

    """

    def __init__(self, beams, joint, debug_info=None, debug_geometries=None):
        super(BeamJoiningError, self).__init__(beams, joint, debug_info=debug_info, debug_geometries=debug_geometries)

    @property
    def beams(self):
        return self.elements


class BTLxProcessingError(Exception):
    """Error which occurred while writing a Processing to a BTLx file.

    This error is not raised but rather collected by ``BTLxWriter`` and exposed via its ``errors`` property.

    TODO: some work here to figure out the different types of feature/processing related errors.
    TODO: this one is somewhat similar to FeatureApplicationError, but only relevant when processing is created from its proxy.
    TODO: also BTLxProcessingError is never throws but rather collected to form some sort of a report for the user.

    Parameters
    ----------
    message : str
        The error message.
    part : :class:`BTLxPart`
        The part that caused the error.
    failed_processing : :class:`BTLxProcessing`
        The processing that caused the error.

    Attributes
    ----------
    message : str
        The error message.
    part : :class:`BTLxPart`
        The part that caused the error.
    failed_processing : :class:`BTLxProcessing`
        The processing that caused the error.

    """

    def __init__(self, message, part, failed_processing):
        super(BTLxProcessingError, self).__init__(message)
        self.message = message
        self.part = part
        self.failed_processing = failed_processing


class BTLxParsingError(Exception):
    """Raised when a non-fatal error occurs while parsing a BTLx file.

    These errors are collected during parsing and do not abort the process.
    Inspect ``BTLxReader.errors`` after reading to retrieve them.

    Attributes
    ----------
    message : str
        The error message.
    part_id : str, optional
        The annotation or name of the BTLx Part in which the error occurred.
    processing_type : str, optional
        The processing type name (e.g. ``JackRafterCut``) that caused the error, if applicable.

    """

    def __init__(self, message, part_id=None, processing_type=None):
        super(BTLxParsingError, self).__init__(message)
        self.message = message
        self.part_id = part_id
        self.processing_type = processing_type

    def __str__(self):
        location = ""
        if self.part_id:
            location += " [Part: {}]".format(self.part_id)
        if self.processing_type:
            location += " [Processing: {}]".format(self.processing_type)
        return "BTLxParsingError{}: {}".format(location, self.message)


__all__ = [
    "BeamJoiningError",
    "BTLxProcessingError",
    "BTLxParsingError",
    "FastenerApplicationError",
    "FeatureApplicationError",
    "JoiningError",
]
