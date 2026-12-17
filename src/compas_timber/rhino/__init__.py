def find_neighboring_elements(elements, inflate_by=0.0):
    """Deprecated alias of :func:`compas_timber.connections.find_neighboring_elements`, kept for backwards compatibility."""
    # imported here so that loading the `compas_timber.rhino.install` plugin stays lightweight
    from compas_timber.connections import find_neighboring_elements

    return find_neighboring_elements(elements, inflate_by)


__all__ = [
    "find_neighboring_elements",
]
