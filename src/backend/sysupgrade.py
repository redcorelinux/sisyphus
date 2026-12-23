#!/usr/bin/python3

import atexit
import colorama
import fcntl
import io
import os
import pickle
import portage
import portage._sets
import selectors
import signal
import subprocess
import sys
import time
import sisyphus.checkenv
import sisyphus.colsview
import sisyphus.depsolve
import sisyphus.dlbinpkg
import sisyphus.getfs
import sisyphus.syncdb
import sisyphus.syncall
import sisyphus.verifysig
import sisyphus.watchdog
from colorama import Fore, Back, Style

colorama.init()


def set_nonblocking(fd):
    flags = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)


def spinner_animation():
    spinner = ['-', '\\', '|', '/']
    sel = selectors.DefaultSelector()
    sel.register(sys.stdin, selectors.EVENT_READ)

    for _ in range(10):
        for char in spinner:
            sys.stdout.write('\b' + char)
            sys.stdout.flush()
            events = sel.select(timeout=0.1)
            if events:
                return
    sys.stdout.write('\b')


def sigint_handler(signal, frame):
    raise KeyboardInterrupt


signal.signal(signal.SIGINT, sigint_handler)


def deselect_world_atoms(atoms):
    trees = portage.create_trees()
    root_config = trees[portage.root]
    setconfig = portage._sets.load_default_config(
        root_config["vartree"].settings, root_config
    )
    world_set = setconfig.getSets()["selected"]
    for atom in atoms:
        world_set.remove(atom)


def start(ask=False, ebuild=False, verifysig=False, gfx_ui=False, keepgoing=False):
    go_args = ['--quiet', '--verbose', '--update', '--deep', '--newuse',
               '--backtrack=100', '--with-bdeps=y', '--misspell-suggestion=n', '--fuzzy-search=n']
    if keepgoing:
        go_args.append('--keep-going')
    nogo_args = ['--quiet', '--update', '--deep', '--newuse', '--pretend', '--getbinpkg',
                 '--rebuilt-binaries', '--backtrack=100', '--with-bdeps=y', '--misspell-suggestion=n', '--fuzzy-search=n',]
    if not sisyphus.checkenv.root():
        print(
            f"{Fore.WHITE}\nYou need root permissions to do this, exiting!\n{Style.RESET_ALL}")
        sys.exit()
    else:
        if gfx_ui:
            sisyphus.depsolve.start.__wrapped__()  # undecorate
        else:
            sisyphus.syncall.start(verifysig=verifysig, gfx_ui=False)
            sisyphus.depsolve.start()

        bin_list, src_list, is_missing, is_vague, need_cfg, unavailable = pickle.load(
            open(os.path.join(sisyphus.getfs.pkg_metadata_dir, "sisyphus_worlddeps.pickle"), "rb"))

        if unavailable:
            if gfx_ui:
                print(
                    f"\nUnavailable/Masked packages found in @world: {', '.join(unavailable)}\n"
                    "Please deselect them manually via 'emerge --deselect' and try again."
                )
                for i in range(15, 0, -1):
                    print(f"Killing application in : {i} seconds!")
                    time.sleep(1)
                os.kill(os.getpid(), signal.SIGTERM)
            else:
                print(
                    f"{Fore.YELLOW}{Style.BRIGHT}\nThe following packages in @world are unavailable or masked:\n{Style.RESET_ALL}"
                )
                for atom in unavailable:
                    print(f"  {Fore.RED}{atom}{Style.RESET_ALL}")
                while True:
                    user_input = input(
                        f"{Fore.WHITE}{Style.BRIGHT}\nDeselect them from @world and continue?{Style.RESET_ALL} "
                        f"[{Fore.GREEN}{Style.BRIGHT}Yes{Style.RESET_ALL}/{Fore.RED}{Style.BRIGHT}No{Style.RESET_ALL}] "
                    )
                    if user_input.lower() in ['yes', 'y', '']:
                        deselect_world_atoms(unavailable)
                        sisyphus.depsolve.start()
                        bin_list, src_list, is_missing, is_vague, need_cfg, unavailable = pickle.load(
                            open(os.path.join(sisyphus.getfs.pkg_metadata_dir, "sisyphus_worlddeps.pickle"), "rb"))
                        break
                    elif user_input.lower() in ['no', 'n']:
                        return
                    else:
                        print(
                            f"\nApologies, the response '{user_input}' was not recognized.\n")
                        continue

    if need_cfg != 0:  # catch aliens
        p_exe = subprocess.Popen(['emerge'] + nogo_args + ['@world'])
        try:
            p_exe.wait()
        except KeyboardInterrupt:
            p_exe.terminate()
            try:
                p_exe.wait(1)
            except subprocess.TimeoutExpired:
                p_exe.kill()
            sys.exit(130)
        if gfx_ui:
            print("\nCannot proceed!\nPlease apply the above changes to your portage configuration files and try again.")
            for i in range(15, 0, -1):
                print(f"Killing application in : {i} seconds!")
                time.sleep(1)

            os.kill(os.getpid(), signal.SIGTERM)  # kill GUI window
        else:
            print(f"{Fore.RED}{Style.BRIGHT}\nCannot proceed!\n{Style.RESET_ALL}{Fore.WHITE}{Style.BRIGHT}Please apply the above changes to your portage configuration files and try again!{Style.RESET_ALL}")
            sys.exit()
    else:
        if len(bin_list) == 0 and len(src_list) == 0:
            if gfx_ui:
                print("\nThe system is up to date; no package upgrades are required.\n")
            else:
                print(
                    f"{Fore.GREEN}{Style.BRIGHT}\nThe system is up to date; no package upgrades are required.\n{Style.RESET_ALL}")
                sys.exit()

        if ebuild:  # ebuild mode
            if len(bin_list) == 0 and len(src_list) != 0:  # source mode, ignore aliens
                sisyphus.colsview.print_packages(src_list=src_list)
                while True:
                    if ask:
                        user_input = input(
                            f"{Fore.WHITE}{Style.BRIGHT}Would you like to proceed?{Style.RESET_ALL} [{Fore.GREEN}{Style.BRIGHT}Yes{Style.RESET_ALL}/{Fore.RED}{Style.BRIGHT}No{Style.RESET_ALL}] ")
                    else:
                        user_input = 'yes'

                    if user_input.lower() in ['yes', 'y', '']:
                        p_exe = subprocess.Popen(
                            ['emerge'] + go_args + ['@world'])
                        try:
                            set_nonblocking(sys.stdout.fileno())
                            spinner_animation()

                            sel = selectors.DefaultSelector()
                            sel.register(sys.stdin, selectors.EVENT_READ)

                            while True:
                                events = sel.select(timeout=0.1)
                                for key, mask in events:
                                    if key.fileobj == sys.stdin:
                                        line = sys.stdin.readline().strip()
                                        if line.lower() == 'q':
                                            sys.exit()
                                if p_exe.poll() is not None:
                                    break
                        except KeyboardInterrupt:
                            p_exe.terminate()
                            try:
                                p_exe.wait(1)
                            except subprocess.TimeoutExpired:
                                p_exe.kill()
                            sys.exit(130)
                        finally:
                            p_exe.wait()
                        sisyphus.syncdb.local_table()
                        break
                    elif user_input.lower() in ['no', 'n']:
                        break
                    else:
                        print(
                            f"\nApologies, the response '{user_input}' was not recognized.\n")
                        continue
            elif len(bin_list) != 0 and len(src_list) != 0:  # hybrid mode, ignore aliens
                sisyphus.colsview.print_packages(
                    bin_list=bin_list, src_list=src_list)
                while True:
                    if ask:
                        user_input = input(
                            f"{Fore.WHITE}{Style.BRIGHT}Would you like to proceed?{Style.RESET_ALL} [{Fore.GREEN}{Style.BRIGHT}Yes{Style.RESET_ALL}/{Fore.RED}{Style.BRIGHT}No{Style.RESET_ALL}] ")
                    else:
                        user_input = 'yes'

                    if user_input.lower() in ['yes', 'y', '']:
                        sisyphus.dlbinpkg.start(dl_world=True)

                        if verifysig:
                            sisyphus.verifysig.binpkg_cache(
                                sisyphus.verifysig.GPG_FINGERPRINT, gfx_ui=gfx_ui)

                        os.chdir(sisyphus.getfs.pkg_cache_dir)
                        p_exe = subprocess.Popen(
                            ['emerge'] + go_args + ['--usepkg', '--rebuilt-binaries', '@world'])
                        try:
                            set_nonblocking(sys.stdout.fileno())
                            spinner_animation()

                            sel = selectors.DefaultSelector()
                            sel.register(sys.stdin, selectors.EVENT_READ)

                            while True:
                                events = sel.select(timeout=0.1)
                                for key, mask in events:
                                    if key.fileobj == sys.stdin:
                                        line = sys.stdin.readline().strip()
                                        if line.lower() == 'q':
                                            sys.exit()
                                if p_exe.poll() is not None:
                                    break
                        except KeyboardInterrupt:
                            p_exe.terminate()
                            try:
                                p_exe.wait(1)
                            except subprocess.TimeoutExpired:
                                p_exe.kill()
                            sys.exit(130)
                        finally:
                            p_exe.wait()
                        sisyphus.syncdb.local_table()
                        break
                    elif user_input.lower() in ['no', 'n']:
                        break
                    else:
                        print(
                            f"\nApologies, the response '{user_input}' was not recognized.\n")
                        continue
            elif len(bin_list) != 0 and len(src_list) == 0:  # binary mode, fallback
                sisyphus.colsview.print_packages(bin_list=bin_list)
                while True:
                    if ask:
                        user_input = input(
                            f"{Fore.WHITE}{Style.BRIGHT}Would you like to proceed?{Style.RESET_ALL} [{Fore.GREEN}{Style.BRIGHT}Yes{Style.RESET_ALL}/{Fore.RED}{Style.BRIGHT}No{Style.RESET_ALL}] ")
                    else:
                        user_input = 'yes'

                    if user_input.lower() in ['yes', 'y', '']:
                        sisyphus.dlbinpkg.start(dl_world=True)

                        if verifysig:
                            sisyphus.verifysig.binpkg_cache(
                                sisyphus.verifysig.GPG_FINGERPRINT, gfx_ui=gfx_ui)

                        os.chdir(sisyphus.getfs.pkg_cache_dir)
                        p_exe = subprocess.Popen(
                            ['emerge'] + go_args + ['--usepkg', '--usepkgonly', '--rebuilt-binaries', '@world'])
                        try:
                            set_nonblocking(sys.stdout.fileno())
                            spinner_animation()

                            sel = selectors.DefaultSelector()
                            sel.register(sys.stdin, selectors.EVENT_READ)

                            while True:
                                events = sel.select(timeout=0.1)
                                for key, mask in events:
                                    if key.fileobj == sys.stdin:
                                        line = sys.stdin.readline().strip()
                                        if line.lower() == 'q':
                                            sys.exit()
                                if p_exe.poll() is not None:
                                    break
                        except KeyboardInterrupt:
                            p_exe.terminate()
                            try:
                                p_exe.wait(1)
                            except subprocess.TimeoutExpired:
                                p_exe.kill()
                            sys.exit(130)
                        finally:
                            p_exe.wait()
                        sisyphus.syncdb.local_table()
                        break
                    elif user_input.lower() in ['no', 'n']:
                        break
                    else:
                        print(
                            f"\nApologies, the response '{user_input}' was not recognized.\n")
                        continue
        else:  # non-ebuild mode
            if len(bin_list) == 0 and len(src_list) != 0:  # source mode (noop), catch aliens
                if gfx_ui:
                    print("\nSource package(s) found in the mix!\n")
                    print(
                        f"Use the Sisyphus CLI command: 'sisyphus upgrade --ebuild' to perform the upgrade; Aborting.")

                    for i in range(15, 0, -1):
                        print(f"Killing application in : {i} seconds!")
                        time.sleep(1)

                    os.kill(os.getpid(), signal.SIGTERM)  # kill GUI window
                else:
                    print(
                        f"{Fore.RED}{Style.BRIGHT}\nSource package(s) found in the mix!{Style.RESET_ALL}")
                    print(
                        f"{Fore.WHITE}{Style.BRIGHT}Use 'sisyphus upgrade --ebuild' to perform the upgrade; Aborting.{Style.RESET_ALL}")
                    sys.exit()
            elif len(bin_list) != 0 and len(src_list) != 0:  # hybrid mode (noop), catch aliens
                if gfx_ui:
                    print("\nSource package(s) found in the mix!\n")
                    print(
                        f"Use the Sisyphus CLI command: 'sisyphus upgrade --ebuild' to perform the upgrade; Aborting.")

                    for i in range(15, 0, -1):
                        print(f"Killing application in : {i} seconds!")
                        time.sleep(1)

                    os.kill(os.getpid(), signal.SIGTERM)  # kill GUI window
                else:
                    print(
                        f"{Fore.RED}{Style.BRIGHT}\nSource package(s) found in the mix!{Style.RESET_ALL}")
                    print(
                        f"{Fore.WHITE}{Style.BRIGHT}Use 'sisyphus upgrade --ebuild' to perform the upgrade; Aborting.{Style.RESET_ALL}")
                    sys.exit()
            elif len(bin_list) != 0 and len(src_list) == 0:  # binary mode
                if gfx_ui:
                    sisyphus.dlbinpkg.start(dl_world=True, gfx_ui=gfx_ui)

                    if verifysig:
                        sisyphus.verifysig.binpkg_cache(
                            sisyphus.verifysig.GPG_FINGERPRINT, gfx_ui=gfx_ui)

                    os.chdir(sisyphus.getfs.pkg_cache_dir)
                    p_exe = subprocess.Popen(['emerge'] + go_args + ['--usepkg', '--usepkgonly',
                                             '--rebuilt-binaries', '@world'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    # kill portage if the program dies or it's terminated by the user
                    atexit.register(sisyphus.watchdog.start, p_exe)

                    for p_out in io.TextIOWrapper(p_exe.stdout, encoding="utf-8"):
                        print(p_out.rstrip())

                    p_exe.wait()
                    sisyphus.syncdb.local_table()
                else:
                    sisyphus.colsview.print_packages(bin_list=bin_list)
                    while True:
                        if ask:
                            user_input = input(
                                f"{Fore.WHITE}{Style.BRIGHT}Would you like to proceed?{Style.RESET_ALL} [{Fore.GREEN}{Style.BRIGHT}Yes{Style.RESET_ALL}/{Fore.RED}{Style.BRIGHT}No{Style.RESET_ALL}] ")
                        else:
                            user_input = 'yes'

                        if user_input.lower() in ['yes', 'y', '']:
                            sisyphus.dlbinpkg.start(dl_world=True)

                            if verifysig:
                                sisyphus.verifysig.binpkg_cache(
                                    sisyphus.verifysig.GPG_FINGERPRINT, gfx_ui=gfx_ui)

                            os.chdir(sisyphus.getfs.pkg_cache_dir)
                            p_exe = subprocess.Popen(
                                ['emerge'] + go_args + ['--usepkg', '--usepkgonly', '--rebuilt-binaries', '@world'])
                            try:
                                set_nonblocking(sys.stdout.fileno())
                                spinner_animation()

                                sel = selectors.DefaultSelector()
                                sel.register(sys.stdin, selectors.EVENT_READ)

                                while True:
                                    events = sel.select(timeout=0.1)
                                    for key, mask in events:
                                        if key.fileobj == sys.stdin:
                                            line = sys.stdin.readline().strip()
                                            if line.lower() == 'q':
                                                sys.exit()
                                    if p_exe.poll() is not None:
                                        break
                            except KeyboardInterrupt:
                                p_exe.terminate()
                                try:
                                    p_exe.wait(1)
                                except subprocess.TimeoutExpired:
                                    p_exe.kill()
                                sys.exit(130)
                            finally:
                                p_exe.wait()
                            sisyphus.syncdb.local_table()
                            break
                        elif user_input.lower() in ['no', 'n']:
                            break
                        else:
                            print(
                                f"\nApologies, the response '{user_input}' was not recognized.\n")
                            continue
