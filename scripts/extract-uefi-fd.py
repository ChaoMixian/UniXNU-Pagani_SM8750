#!/usr/bin/env python3
"""Extract the Mu-Silicium firmware volume from an assembled UniXNU boot image.

The image keeps gzip(BootShim + FD + embedded payload) + appended DTB in the
Android kernel field.  A previously built boot image therefore contains a
complete FD, which ``./unixnu bootimg --fd`` accepts without the UEFI checkout.
"""
import argparse
import gzip
import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path

FV_SIGNATURE = b'_FVH'
PAGE = 4096


def kernel_blob(image):
    if image[:8] != b'ANDROID!':
        raise ValueError('Not an Android boot image')
    version = struct.unpack_from('<I', image, 40)[0]
    if version >= 3:
        kernel_size = struct.unpack_from('<I', image, 8)[0]
        page = PAGE
    else:
        kernel_size, page = struct.unpack_from('<I', image, 8)[0], struct.unpack_from('<I', image, 36)[0]
        if page not in (2048, 4096, 8192, 16384):
            raise ValueError(f'Unsupported page size {page}')
    if not kernel_size or len(image) < page + kernel_size:
        raise ValueError('Truncated kernel field')
    return image[page:page + kernel_size], version


def decompress(blob):
    stream = zlib.decompressobj(31)
    try:
        data = stream.decompress(blob) + stream.flush()
    except zlib.error as error:
        raise ValueError(f'Kernel field is not a gzip stream: {error}') from None
    if not stream.eof:
        raise ValueError('Kernel field does not start with a complete gzip stream')
    return data, stream.unused_data


def find_fd(data, size):
    for start in range(0, len(data) - 40, 4):
        if data[start + 40:start + 44] != FV_SIGNATURE:
            continue
        length = struct.unpack_from('<Q', data, start + 32)[0]
        header_length = struct.unpack_from('<H', data, start + 48)[0]
        if length != size or not 0x48 <= header_length <= 0x1000 or start + length > len(data):
            continue
        words = struct.unpack_from(f'<{header_length // 2}H', data, start)
        if sum(words) & 0xffff:
            continue
        return start, length
    raise ValueError(f'No {size:#x}-byte firmware volume header in the decompressed kernel')


def extract(path, size):
    image = Path(path).read_bytes()
    blob, version = kernel_blob(image)
    data, appended = decompress(blob)
    start, length = find_fd(data, size)
    fd = data[start:start + length]
    payload = data[start + length:]
    report = dict(boot_header=version, image_bytes=len(image), kernel_bytes=len(blob),
                  shim_bytes=start, fd_bytes=len(fd), payload_bytes=len(payload),
                  appended_bytes=len(appended), fd_sha256=hashlib.sha256(fd).hexdigest(),
                  payload_sha256=hashlib.sha256(payload).hexdigest() if payload else None)
    return fd, report


def fv_header(payload, size):
    header = bytearray(0x48)
    header[16:32] = bytes(range(16))
    struct.pack_into('<Q', header, 32, size)
    header[40:44] = FV_SIGNATURE
    struct.pack_into('<I', header, 44, 0x4feff)
    struct.pack_into('<H', header, 48, len(header))
    total = sum(struct.unpack_from(f'<{len(header) // 2}H', header))
    struct.pack_into('<H', header, 50, (-total) & 0xffff)
    return bytes(header) + payload


def wrap(shim, fd, payload, dtb, version=4):
    kernel = gzip.compress(shim + fd + payload, mtime=0) + dtb
    header = bytearray(PAGE)
    header[:8] = b'ANDROID!'
    struct.pack_into('<4I', header, 8, len(kernel), 0, 0, 1584 if version == 4 else 1580)
    struct.pack_into('<I', header, 40, version)
    if version == 4:
        struct.pack_into('<I', header, 1580, PAGE)
    pad = lambda value: value + bytes(-len(value) % PAGE)
    return bytes(header) + pad(kernel) + pad(b'')


def self_test(directory):
    size, shim, payload = 0x300000, b'shim' * 97, b'payload' * 4096
    fd = fv_header(bytes(size - 0x48), size)
    assert len(fd) == size
    dtb = struct.pack('>10I', 0xd00dfeed, 40, 40, 40, 40, 17, 16, 0, 0, 0)
    for version in (0, 4):
        if version == 0:
            kernel = gzip.compress(shim + fd + payload, mtime=0) + dtb
            header = bytearray(PAGE)
            header[:8] = b'ANDROID!'
            struct.pack_into('<10I', header, 8, len(kernel), 0x10008000, 0, 0, 0, 0,
                             0x10000100, PAGE, 0, 0)
            image = bytes(header) + kernel + bytes(-len(kernel) % PAGE)
        else:
            image = wrap(shim, fd, payload, dtb, version)
        path = directory / f'boot-v{version}.img'
        path.write_bytes(image)
        got, report = extract(path, size)
        assert got == fd and report['shim_bytes'] == len(shim)
        assert report['payload_bytes'] == len(payload) and report['appended_bytes'] == len(dtb)
    bad = directory / 'bad.img'
    bad.write_bytes(b'ANDROID!' + bytes(PAGE - 8))
    try:
        extract(bad, size)
    except ValueError:
        pass
    else:
        raise AssertionError('empty kernel accepted')
    truncated = (directory / 'boot-v4.img').read_bytes()[:-PAGE]
    (directory / 'cut.img').write_bytes(truncated[:-len(payload) - 64])
    try:
        extract(directory / 'cut.img', size)
    except ValueError:
        pass
    else:
        raise AssertionError('short image accepted')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path, nargs='?', help='assembled boot.img')
    parser.add_argument('--output', type=Path, help='write the firmware volume here')
    parser.add_argument('--fd-size', type=lambda value: int(value, 0), default=0x300000)
    parser.add_argument('--self-test', action='store_true', help='synthesize and re-read a fixture')
    args = parser.parse_args()
    if args.self_test:
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            self_test(Path(directory))
        print('PASS: Android v0/v4 extraction, payload split and fail-closed cases')
        return
    if not args.image:
        parser.error('an image is required (or --self-test)')
    fd, report = extract(args.image, args.fd_size)
    if args.output:
        args.output.write_bytes(fd)
        report['output'] = str(args.output)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    try:
        main()
    except ValueError as error:
        sys.exit(f'FAIL: {error}')
