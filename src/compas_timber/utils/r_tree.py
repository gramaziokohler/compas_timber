from compas.plugins import plugin
from rtree.index import Index
from rtree.index import Property


@plugin(category="solvers", requires=["rtree"])
def find_neighboring_elements(elements, inflate_by=0.0):
    """Uses RTree implementation from the CPython `rtree` library: https://pypi.org/project/Rtree/.

    Returns a list of sets. Each set contains a pair of neighboring beams.
    The beams are returned as sets as the order within each pair of beams doesn't matter.
    That way there are no duplicates i.e. (beam_a, beam_b) == (beam_b, beam_a).

    Parameters
    ----------
    beams : list(:class:`~compas_timber.parts.Beam`)
        The collection of beams to check.
    inflate_by : float
        If set, inflate bounding boxes by this amount in all directions prior to adding to the RTree.

    Returns
    -------
    list(set(:class:`~compas_timber.parts.Beam`, :class:`~compas_timber.parts.Beam`))
        List containing sets of two neighboring beams each.

    """
    # insert and search three dimensional data (bounding boxes).
    p = Property(dimension=3)
    r_tree = Index(properties=p, interleaved=True)  # interleaved => x_min, y_min, z_min, x_max, y_max, z_max
    b_boxes = []
    # grow each box by half of `inflate_by` on every side, so boxes up to `inflate_by` apart overlap.
    # this matches `compute_aabb(inflate_by)`, but reuses the element's cached `aabb`.
    offset = inflate_by * 0.5
    for index, element in enumerate(elements):
        aabb = element.aabb
        bbox = (aabb.xmin - offset, aabb.ymin - offset, aabb.zmin - offset, aabb.xmax + offset, aabb.ymax + offset, aabb.zmax + offset)
        b_boxes.append(bbox)
        r_tree.insert(index, bbox)

    neighbors = []
    for index, bbox in enumerate(b_boxes):
        for found_index in r_tree.intersection(bbox):
            # every overlap is found twice, as (a, b) and (b, a), and each box also finds itself.
            # keeping only found_index > index yields each pair exactly once.
            if found_index > index:
                neighbors.append({elements[index], elements[found_index]})

    return neighbors
