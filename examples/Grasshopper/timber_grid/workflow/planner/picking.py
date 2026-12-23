"""What of a joint is under the mouse: a face, an edge, or a place on the beam."""

import numpy as np

NEAR = 9.0  # how close to an edge the mouse has to be [pixels]


def ray(matrix, x, y, width, height):
    """The line of sight through a pixel: (a point near the eye, the direction away from it)."""
    back = np.linalg.inv(matrix)
    spots = back.dot(np.array([[2.0 * x / width - 1.0, 1.0 - 2.0 * y / height, z, 1.0] for z in (-1.0, 1.0)]).T).T
    near, far = spots[:, :3] / spots[:, 3:]
    return near, (far - near) / np.linalg.norm(far - near)


def on_screen(matrix, points, width, height):
    """Points in pixels, and how far away they are."""
    seen = np.column_stack([points, np.ones(len(points))]).dot(matrix.T)
    return np.column_stack([(seen[:, 0] / seen[:, 3] + 1.0) * width / 2.0, (1.0 - seen[:, 1] / seen[:, 3]) * height / 2.0]), seen[:, 3]


class Target(object):
    """The faces of a joint, to be looked at along a line of sight, with the rest of the beam in front of them."""

    def __init__(self, faces, others=()):
        corners, owners = [], []
        for index, face in list(enumerate(faces)) + [(-1, face) for face in others]:
            points, _, triangles = face.mesh
            corners.append(points[triangles])
            owners.append(np.full(len(triangles), index))
        self.corners, self.owners = np.concatenate(corners), np.concatenate(owners)

    def hit(self, start, way):
        """(the face seen, -1 for another part of the beam, None for nothing; how far away)."""
        a = self.corners[:, 0]
        p, q = self.corners[:, 1] - a, self.corners[:, 2] - a
        side = np.cross(way, q)
        size = np.einsum("ij,ij->i", p, side)
        with np.errstate(divide="ignore", invalid="ignore"):
            to = start - a
            u = np.einsum("ij,ij->i", to, side) / size
            other = np.cross(to, p)
            v = other.dot(way) / size
            far = np.einsum("ij,ij->i", q, other) / size
            seen = (np.abs(size) > 1e-12) & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1.0 + 1e-6) & (far > 0.0)
        if not seen.any():
            return None, np.inf
        far = np.where(seen, far, np.inf)
        least = far.min()
        # two faces in one place: the joint's own comes first
        at = max(np.nonzero(far < least + 0.02)[0], key=lambda index: self.owners[index])
        return int(self.owners[at]), float(least)


def edge_at(matrix, edges, x, y, width, height, start, far):
    """The edge (a list of points for each) next to a pixel that nothing is in front of; None if there is none."""
    best = None
    for index, points in enumerate(edges):
        flat, depth = on_screen(matrix, points, width, height)
        if (depth <= 0).any():
            continue
        a, way = flat[:-1], np.diff(flat, axis=0)
        part = np.clip(np.einsum("ij,ij->i", [x, y] - a, way) / np.maximum(np.einsum("ij,ij->i", way, way), 1e-9), 0.0, 1.0)
        away = np.linalg.norm(a + way * part[:, None] - [x, y], axis=1)
        at = int(away.argmin())
        spot = points[at] + (points[at + 1] - points[at]) * part[at]
        distance = float(np.linalg.norm(spot - start))
        if away[at] < NEAR and distance < far * 1.002 + 1.5 and (best is None or (away[at], distance) < best[0]):
            best = (away[at], distance), index
    return best[1] if best else None


def on_box(start, way, size):
    """Where a line of sight meets a box from the origin; None if it passes it."""
    with np.errstate(divide="ignore", invalid="ignore"):
        a, b = (0.0 - start) / way, (np.array(size, dtype=float) - start) / way
    low, high = np.nanmax(np.minimum(a, b)), np.nanmin(np.maximum(a, b))
    return start + way * low if high >= max(low, 0.0) else None
