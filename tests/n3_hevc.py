# SPDX-License-Identifier: AGPL-3.0-or-later
"""PC-only model for generated, single-layer HEVC with an AUD before each picture."""
import re
import struct

from linux.n3_linux import video

START = re.compile(rb'\x00?\x00\x00\x01')
AUD = re.compile(START.pattern + rb'\x46\x01')


def split_aus(stream):
    """Split a successful encoder run. A read error abandons the pending picture."""
    buf = bytearray()
    while chunk := stream.read(65536):
        # At most five bytes of a six-byte delimiter can straddle reads.
        scan = len(buf) - 5
        buf.extend(chunk)
        yield from split_buffer(buf, scan=scan)
    yield from split_buffer(buf, flush=True)


def split_buffer(buf, flush=False, *, scan=6):
    """Test replacement for the sender's AVC splitter. Keep the unfinished picture."""
    start = 0
    # Skip the leading AUD, including its shorter three-byte start code.
    for match in AUD.finditer(buf, max(6, scan)):
        end = match.start()
        if not AUD.match(buf, start) or end - start > video.MAX_AU_BYTES:
            raise ValueError('Invalid HEVC frame boundary')
        yield bytes(buf[start:end])
        start = end
    del buf[:start]
    if len(buf) > video.MAX_AU_BYTES + 5:
        raise ValueError('Oversized HEVC frame')
    if flush and buf:
        if not AUD.match(buf) or len(buf) > video.MAX_AU_BYTES:
            raise ValueError('Invalid final HEVC frame')
        yield bytes(buf)
        buf.clear()


def is_idr(au):
    """Check NAL headers and slice boundaries. FFmpeg checks the encoded payload."""
    if not AUD.match(au) or len(au) > video.MAX_AU_BYTES:
        raise ValueError('Expected a bounded HEVC frame starting with AUD')
    headers = []
    picture = None
    for index, nal in enumerate(START.split(au)[1:]):
        if len(nal) < 3 or nal[0] & 0x81 or nal[1] != 1:
            raise ValueError('Invalid or unsupported HEVC NAL header')
        kind = nal[0] >> 1
        if index == 0:
            if nal[2:] not in (b'\x10', b'\x30'):
                raise ValueError('Expected an I or P picture delimiter')
            continue
        if kind in (32, 33, 34) and picture is None:
            headers.append(kind)
        elif kind == 39 and picture is None:  # prefix SEI
            continue
        elif kind in (0, 1, 19, 20):
            first = bool(nal[2] & 0x80)
            if first != (picture is None) or (not first and kind != picture):
                raise ValueError('Inconsistent HEVC slices')
            picture = kind
        else:
            raise ValueError('Unexpected HEVC NAL type or order')
    if picture is None:
        raise ValueError('Missing HEVC picture')
    key = picture in (19, 20)
    if headers != ([32, 33, 34] if key else []):
        raise ValueError('Expected VPS, SPS and PPS on each IDR only')
    return key


def packets(stream):
    """Read bounded length-prefixed pictures from a buffered pipe."""
    while header := stream.read(4):
        if len(header) != 4:
            raise ValueError('Truncated frame header')
        size, = struct.unpack('<I', header)
        if not 0 < size <= video.MAX_AU_BYTES:
            raise ValueError('Invalid frame length')
        au = stream.read(size)
        if len(au) != size:
            raise ValueError('Truncated frame body')
        yield au


def receive(stream):
    """One buffered, length-prefixed session. Start fresh after a loss or disconnect."""
    ready = False
    for au in packets(stream):
        if is_idr(au):
            ready = True
        if ready:
            yield au
