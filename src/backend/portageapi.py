#!/usr/bin/python3

import portage
import portage._sets


def get_context():
    trees = portage.create_trees()
    root_config = trees[portage.root]
    portdb = root_config["porttree"].dbapi
    bintree = root_config["bintree"]
    bintree.populate(getbinpkgs=True)
    bindb = bintree.dbapi
    return root_config, portdb, bindb


def get_unavailable_world_atoms(root_config=None, portdb=None, bindb=None):
    if root_config is None or portdb is None or bindb is None:
        root_config, portdb, bindb = get_context()

    setconfig = portage._sets.load_default_config(
        root_config["vartree"].settings, root_config
    )
    world_atoms = setconfig.getSetAtoms("world")

    unavailable = []
    for atom in sorted(world_atoms, key=str):
        visible_ebuilds = portdb.xmatch("match-visible", atom)
        visible_binpkgs = bindb.match(atom)
        if not visible_ebuilds and not visible_binpkgs:
            unavailable.append(str(atom))

    return unavailable


def check_pkgs(pkgname, portdb=None, bindb=None):
    if portdb is None or bindb is None:
        _, portdb, bindb = get_context()

    is_missing = 0
    is_vague = 0

    for pkg in pkgname:
        if "/" not in pkg:
            all_cp = set(portdb.cp_all()) | set(bindb.cp_all())
            matching_cp = [cp for cp in all_cp if cp.split("/")[-1] == pkg]
            if len(matching_cp) > 1:
                is_vague = 1
                continue

        try:
            portdb.xmatch("match-all", pkg)
            bindb.match(pkg)
        except portage.exception.AmbiguousPackageName:
            is_vague = 1
            continue
        except portage.exception.InvalidAtom:
            is_missing = 1
            continue

        visible_ebuilds = portdb.xmatch("match-visible", pkg)
        visible_binpkgs = bindb.match(pkg)
        if not visible_ebuilds and not visible_binpkgs:
            is_missing = 1

    return is_missing, is_vague


def check_installed_pkgs(pkgname):
    trees = portage.create_trees()
    vardb = trees[portage.root]["vartree"].dbapi

    is_installed = 1
    is_vague = 0

    for pkg in pkgname:
        if "/" not in pkg:
            matching_cp = [cp for cp in vardb.cp_all() if cp.split("/")[-1] == pkg]
            if len(matching_cp) > 1:
                is_vague = 1
                continue

        try:
            matches = vardb.match(pkg)
        except portage.exception.AmbiguousPackageName:
            is_vague = 1
            continue
        except portage.exception.InvalidAtom:
            is_installed = 0
            continue

        if not matches:
            is_installed = 0

    return is_installed, is_vague


def deselect_world_atoms(atoms):
    trees = portage.create_trees()
    root_config = trees[portage.root]
    setconfig = portage._sets.load_default_config(
        root_config["vartree"].settings, root_config
    )
    world_set = setconfig.getSets()["selected"]
    for atom in atoms:
        world_set.remove(atom)
