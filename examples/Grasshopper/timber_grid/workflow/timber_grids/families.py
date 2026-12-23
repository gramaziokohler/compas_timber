"""Joint families: the joints of one topology, named as COMPAS Timber names them (`JointTopology`): "X" where two
members cross, "T" where one ends against another which runs on, "L" where both end at a corner. A family shares one
joint type, as the joint explorer names it, and one design; single joints can still differ (designs.json's `joints`).

The joint type of each family is picked in the joint explorer from `CHOICES`: a rotational joint, whose male part
swings in about an axis, or a conventional lap, which slides in along its lap's normal.

"""

from . import vectors

TOPOLOGIES = ("X", "T", "L")
CHOICES = {
    "X": ["X-Rotational Lap", "X-Lap"],
    "T": ["T-Rotational Tenon Mortise", "T-Lap"],
    "L": ["L-Lap"],
}
ROTATIONAL = ("X-Rotational Lap", "T-Rotational Tenon Mortise")  # swung in about an axis; the others slide in
# the parameters the structure sets for each joint, which a design leaves alone
LOCKED = {
    "X-Rotational Lap": ["flip_lap_side", "flip_axis"],
    "X-Lap": ["flip_lap_side"],
    "T-Rotational Tenon Mortise": [],
    "T-Lap": ["flip_lap_side"],
    "L-Lap": ["flip_lap_side"],
}


def joint_type(designs, topology):
    """The joint type of a topology's family: the one designs.json's data picked, if it is one of `CHOICES`, else
    the first of them."""
    chosen = ((designs or {}).get("families") or {}).get(topology, {}).get("joint")
    return chosen if chosen in CHOICES[topology] else CHOICES[topology][0]


def joint_types(designs):
    """The joint type of each topology's family, by topology."""
    return dict((topology, joint_type(designs, topology)) for topology in TOPOLOGIES)


def rotational(name):
    """Whether a joint type swings its male part in about an axis (else it slides in)."""
    return name in ROTATIONAL


def beam_settings(male, female, lap_normal):
    """The joint explorer's beam settings for a joint: main is the male beam, cross the female one; widths along the
    other beam, heights along the lap face's normal, and the offset of the male beam's centerline from the female
    one's, towards the lap face."""
    male_direction = vectors.unit(vectors.sub(male["end"], male["start"]))
    female_direction = vectors.unit(vectors.sub(female["end"], female["start"]))
    return {
        "main_width": round(vectors.extent(male, female_direction), 6),
        "main_height": round(vectors.extent(male, lap_normal), 6),
        "cross_width": round(vectors.extent(female, male_direction), 6),
        "cross_height": round(vectors.extent(female, lap_normal), 6),
        "angle": 90.0,
        "offset": round(vectors.dot(lap_normal, vectors.sub(male["start"], female["start"])), 6) + 0.0,
    }


def assign(members, joints, types=None, free=False):
    """Sets the `family` of each joint, its topology, and returns the families.

    Parameters
    ----------
    members : dict
        The members by tag.
    joints : list(dict)
        The joints, with `topology`, `female`, `male` and `lap_normal`.
    types : dict, optional
        The joint type of each topology (see `joint_types`); the first of `CHOICES` for those left out.
    free : bool, optional
        Nothing is set by the structure: the designer sets the sides too.

    Returns
    -------
    list(dict)
        The families, in the order their first joints come: `name` (the topology), `joint` (the joint type, as the
        explorer names it), `choices` (the joint types it can take), `topology`, `beams` (those of its first joint),
        `locked` (the parameters the structure sets) and `locked_by` (those of each choice), and `joints`, their ids.

    """
    families, by_name = [], {}
    for joint in joints:
        topology = joint["topology"]
        family = by_name.get(topology)
        if family is None:
            chosen = (types or {}).get(topology) or CHOICES[topology][0]
            normal = joint.get("lap_normal") or joint["normal"]
            family = {
                "name": topology,
                "joint": chosen,
                "choices": list(CHOICES[topology]),
                "topology": topology,
                "beams": beam_settings(members[joint["male"]], members[joint["female"]], normal),
                "locked": [] if free else list(LOCKED[chosen]),
                "locked_by": dict((name, [] if free else list(LOCKED[name])) for name in CHOICES[topology]),
                "joints": [],
            }
            by_name[topology] = family
            families.append(family)
        family["joints"].append(joint["id"])
        joint["family"] = family["name"]
    return families
