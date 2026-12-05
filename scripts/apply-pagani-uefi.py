#!/usr/bin/env python3
"""Integrate UniXNU into a Mu-Silicium checkout; idempotent and reversible.

Board.toml [firmware] preflight runs this before the EDK II build. The patch
adds the UniXNU application, its DXE registrar, the Mu-Silicium initrd handoff
and the embedded-payload BootShim to Platforms/OnePlus/paganiPkg.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def patch_path():
    # The build tree copies scripts/ but not patches/uefi: use the device
    # repository handed over by the firmware preflight.
    candidates = [ROOT / 'patches/uefi/pagani-unixnu.patch']
    if os.environ.get('UNIXNU_DEVICE'):
        candidates.insert(0, Path(os.environ['UNIXNU_DEVICE']) / 'patches/uefi/pagani-unixnu.patch')
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    sys.exit('FAIL: missing patches/uefi/pagani-unixnu.patch')
MARKERS = (
    ('Platforms/OnePlus/paganiPkg/pagani.dsc',
     'UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf'),
    ('Platforms/OnePlus/paganiPkg/pagani.fdf',
     'UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf'),
    ('BootShim/BootShim.S', '_PatchInitrd'),
)


def git(uefi, *arguments):
    return subprocess.run(['git', '-C', str(uefi), *arguments], capture_output=True, text=True)


def state(uefi):
    for name, marker in MARKERS:
        path = uefi / name
        if not path.is_file():
            sys.exit(f'FAIL: not a Mu-Silicium checkout: {path}')
        if marker not in path.read_text(encoding='utf-8', errors='replace'):
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uefi', type=Path, default=os.environ.get('UNIXNU_UEFI'))
    parser.add_argument('--apply', action='store_true', help='apply the integration (default)')
    parser.add_argument('--revert', action='store_true', help='remove the integration')
    parser.add_argument('--check', action='store_true', help='report the state only')
    args = parser.parse_args()
    if not args.uefi:
        parser.error('--uefi or UNIXNU_UEFI is required')
    uefi = args.uefi.resolve()
    patch = patch_path()
    applied = state(uefi)
    if args.check:
        print('applied' if applied else 'not applied')
        return
    if args.revert:
        if not applied:
            print('already absent')
            return
        result = git(uefi, 'apply', '--reverse', '--check', str(patch))
        if result.returncode:
            sys.exit(f'FAIL: cannot revert cleanly: {result.stderr.strip()}')
        git(uefi, 'apply', '--reverse', str(patch))
        print('reverted')
        return
    if applied:
        print('already applied')
        return
    result = git(uefi, 'apply', '--check', str(patch))
    if result.returncode:
        sys.exit(f'FAIL: patch does not apply: {result.stderr.strip()}')
    result = git(uefi, 'apply', str(patch))
    if result.returncode:
        sys.exit(f'FAIL: {result.stderr.strip()}')
    print('applied')


if __name__ == '__main__':
    main()
