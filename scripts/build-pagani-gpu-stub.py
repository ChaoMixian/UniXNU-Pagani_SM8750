#!/usr/bin/env python3
"""Build the CPU-profile no-op archive for the A830 display/audio/torch symbols."""
import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/pagani-gpu-stub')
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    source = ROOT / 'scripts/pagani-gpu-stub.c'
    obj = out / 'pagani-gpu-stub.o'
    library = out / 'libPaganiGpuStub.a'
    subprocess.run(['clang', '-target', 'arm64-apple-ios17.0', '-ffreestanding',
                    '-fno-builtin', '-fno-stack-protector', '-O2', '-c',
                    str(source), '-o', str(obj)], check=True)
    subprocess.run(['llvm-ar', 'rcs', str(library), str(obj)], check=True)
    print(library)


if __name__ == '__main__':
    main()
