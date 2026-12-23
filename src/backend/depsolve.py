#!/usr/bin/python3

import animation
import os
import pickle
import portage
import portage._sets
import re
import signal
import subprocess
import sys
import sisyphus.getfs


def sigint_handler(signal, frame):
    raise KeyboardInterrupt


signal.signal(signal.SIGINT, sigint_handler)


def get_portage_context():
    trees = portage.create_trees()
    root_config = trees[portage.root]
    portdb = root_config["porttree"].dbapi
    bintree = root_config["bintree"]
    bintree.populate(getbinpkgs=True)
    bindb = bintree.dbapi
    return trees, root_config, portdb, bindb


def get_unavailable_world_atoms(trees, root_config, portdb, bindb):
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


def check_pkgs(pkgname, portdb, bindb):
    is_missing = 0
    is_vague = 0

    for pkg in pkgname:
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


@animation.wait('resolving dependencies')
def start(pkgname=None, nodeps=False, onlydeps=False):
    bin_list = []
    src_list = []
    is_missing = 0
    is_vague = 0
    need_cfg = 0
    unavailable = []

    trees, root_config, portdb, bindb = get_portage_context()

    if pkgname:
        is_missing, is_vague = check_pkgs(pkgname, portdb, bindb)
        if is_missing or is_vague:
            pickle.dump([bin_list, src_list, is_missing, is_vague, need_cfg], open(
                os.path.join(sisyphus.getfs.pkg_metadata_dir, "sisyphus_pkgdeps.pickle"), "wb"))
            return

        args = ['--quiet', '--pretend', '--getbinpkg', '--rebuilt-binaries',
                '--misspell-suggestion=n', '--fuzzy-search=n'] + list(pkgname)
        if nodeps:
            args.append('--nodeps')
        else:
            args.append('--with-bdeps=y')

        if onlydeps:
            args.append('--onlydeps')
    else:
        unavailable = get_unavailable_world_atoms(
            trees, root_config, portdb, bindb)
        args = ['--quiet', '--update', '--deep', '--newuse', '--pretend', '--getbinpkg', '--rebuilt-binaries',
                '--backtrack=100', '--with-bdeps=y', '--misspell-suggestion=n', '--fuzzy-search=n', '@world']

    p_exe = subprocess.Popen(
        ['emerge'] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    try:
        stdout, stderr = p_exe.communicate()

        stdout_lines = stdout.decode('utf-8').splitlines()
        stderr_lines = stderr.decode('utf-8').splitlines()
        combined_output = stdout_lines + stderr_lines

        config_patterns = [
            r"The following .* changes are necessary to proceed",
            r"REQUIRED_USE flag constraints are unsatisfied",
            r"masked packages.*required to complete your request"
        ]

        need_cfg = int(any(
            any(re.search(p, line) for p in config_patterns)
            for line in combined_output
        ))

        for p_out in stdout_lines:
            if "[binary" in p_out:
                is_bin = p_out.split("]")[1].split("[")[0].strip()
                bin_list.append(is_bin)

            if "[ebuild" in p_out:
                is_src = p_out.split("]")[1].split("[")[0].strip()
                src_list.append(is_src)

        if pkgname:
            pickle.dump([bin_list, src_list, is_missing, is_vague, need_cfg], open(
                os.path.join(sisyphus.getfs.pkg_metadata_dir, "sisyphus_pkgdeps.pickle"), "wb"))
        else:
            pickle.dump([bin_list, src_list, is_missing, is_vague, need_cfg, unavailable], open(
                os.path.join(sisyphus.getfs.pkg_metadata_dir, "sisyphus_worlddeps.pickle"), "wb"))
    except KeyboardInterrupt:
        p_exe.terminate()
        try:
            p_exe.wait(1)
        except subprocess.TimeoutExpired:
            p_exe.kill()
        sys.exit(130)
