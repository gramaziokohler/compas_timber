from compas.plugins import plugin


@plugin(category="solvers", requires=["Rhino"])
def find_neighboring_elements(elements, inflate_by=0.0):
    """Uses the Rhino.Geometry.RTree implementation of RTree to find neighboring beams.

    Parameters
    ----------
    elements : list(:class:`~compas_timber.elements.Beam`)
        The collection of beams to check.
    inflate_by : float
        If set, inflate bounding boxes by this amount in all directions prior to adding to the RTree.

    Returns
    -------
    list(set(:class:`compas_timber.elements.Beam`))
        List containing sets of neighboring beam pairs.

    """
    import Rhino

    neighbors = []

    def found_handler(sender, e_args):
        """Called for each found item"""
        searched_id = e_args.Tag
        found_id = e_args.Id

        # every overlap is found twice, as (a, b) and (b, a), and each box also finds itself.
        # keeping only found_id > searched_id yields each pair exactly once.
        if found_id > searched_id:
            neighbors.append({elements[searched_id], elements[found_id]})

    rtree = Rhino.Geometry.RTree()
    bboxes = []
    # grow each box by half of `inflate_by` on every side, so boxes up to `inflate_by` apart overlap.
    # this matches `compute_aabb(inflate_by)`, but reuses the element's cached `aabb`.
    offset = inflate_by * 0.5
    for index, element in enumerate(elements):
        aabb = element.aabb
        bb = Rhino.Geometry.BoundingBox(aabb.xmin - offset, aabb.ymin - offset, aabb.zmin - offset, aabb.xmax + offset, aabb.ymax + offset, aabb.zmax + offset)
        bboxes.append(bb)
        rtree.Insert(bb, index)

    for index, bb in enumerate(bboxes):
        rtree.Search(bb, found_handler, index)

    return neighbors


__all__ = [
    "find_neighboring_elements",
]
