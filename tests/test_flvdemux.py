"""Tests for eyepiece-pc/flvdemux.py (taken from PR #12 by JF-Belanger).

Pure Python, no Mac and no ffmpeg needed: the records and FLV tags are built here byte by byte.
Run: python -X utf8 -m pytest tests/test_flvdemux.py   (or python -X utf8 tests/test_flvdemux.py)
"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'eyepiece-pc'))

import flvdemux  # noqa: E402
from flvdemux import AUD, MAX_TAG, START, FlvDemuxer, NativeDemuxer  # noqa: E402

SPS = b'\x67\x42\x00\x1f'
PPS = b'\x68\xce\x3c\x80'
IDR = b'\x65\x88\x84\x00\x11'
PSLICE = b'\x41\x9a\x00\x22'
AUD_NAL = b'\x09\xf0'


def sglf(au, key, t_us):
    return b'SGLF' + struct.pack('<IBQ', len(au), 1 if key else 0, t_us) + au


def flv_header():
    return b'FLV\x01\x01' + struct.pack('>I', 9) + b'\x00\x00\x00\x00'


def flv_tag(body, ttype=9):
    size = len(body)
    head = bytes([ttype]) + size.to_bytes(3, 'big') + b'\x00\x00\x00\x00' + b'\x00\x00\x00'
    return head + body + struct.pack('>I', 11 + size)


def avc_config():
    rec = bytes([1, 0x42, 0x00, 0x1f, 0xFF, 0xE1]) + struct.pack('>H', len(SPS)) + SPS
    rec += bytes([1]) + struct.pack('>H', len(PPS)) + PPS
    return flv_tag(bytes([0x17, 0, 0, 0, 0]) + rec)


def avcc(*nals):
    return b''.join(struct.pack('>I', len(n)) + n for n in nals)


def avc_picture(key, *nals):
    return flv_tag(bytes([0x17 if key else 0x27, 1, 0, 0, 0]) + avcc(*nals))


def native_stream():
    """Three SGLF records (key, delta, key) and what NativeDemuxer must return for them."""
    key1 = AUD + START + SPS + START + PPS + START + IDR
    delta = AUD + START + PSLICE
    key2 = AUD + START + SPS + START + PPS + START + IDR + START + IDR  # a keyframe in two slices
    data = sglf(key1, True, 1000) + sglf(delta, False, 11000) + sglf(key2, True, 21000)
    return data, [(key1, True), (delta, False), (key2, True)]


def flv_stream():
    """File header, a script tag, the sequence header, then key, delta, key; and the expected output."""
    # script tag (type 18) whose body is the AMF string "onMetaData": 0x02 = string, then u16 length 10
    data = (flv_header() + flv_tag(b'\x02\x00\x0aonMetaData', ttype=18) + avc_config()
            + avc_picture(True, AUD_NAL, IDR) + avc_picture(False, AUD_NAL, PSLICE)
            + avc_picture(True, AUD_NAL, IDR, IDR))  # last keyframe in two slices
    params = START + SPS + START + PPS
    return data, [
        (AUD + params + START + IDR, True),
        (AUD + START + PSLICE, False),
        (AUD + params + START + IDR + START + IDR, True),
    ]


def feed_all(demuxer, chunks):
    """Feed the chunks one after another and collect everything that comes out."""
    out = []
    for chunk in chunks:
        out += demuxer.feed(chunk)
    return out


class ChunkSplitTest(unittest.TestCase):
    """The bytes come from a pipe, so a chunk may end anywhere. The output must not depend on it."""

    STREAMS = ((NativeDemuxer, native_stream), (FlvDemuxer, flv_stream))

    def test_several_records_in_one_chunk(self):
        for cls, stream in self.STREAMS:
            with self.subTest(demuxer=cls.__name__):
                data, expected = stream()
                d = cls()
                self.assertEqual(d.feed(data), expected)
                self.assertEqual(len(d.buf), 0)

    def test_two_chunks_at_every_split_offset(self):
        for cls, stream in self.STREAMS:
            data, expected = stream()
            for i in range(len(data) + 1):
                with self.subTest(demuxer=cls.__name__, split=i):
                    d = cls()
                    self.assertEqual(feed_all(d, [data[:i], data[i:]]), expected)
                    self.assertEqual(len(d.buf), 0)

    def test_byte_by_byte(self):
        for cls, stream in self.STREAMS:
            with self.subTest(demuxer=cls.__name__):
                data, expected = stream()
                d = cls()
                self.assertEqual(feed_all(d, [data[i:i + 1] for i in range(len(data))]), expected)
                self.assertEqual(len(d.buf), 0)

    def test_one_record_over_three_chunks(self):
        au = AUD + START + PSLICE
        cases = (
            (NativeDemuxer, b'', sglf(au, False, 5)),
            (FlvDemuxer, flv_header() + avc_config(), avc_picture(False, PSLICE)),
        )
        for cls, preamble, record in cases:
            # every way to cut the record into three non-empty parts
            for i in range(1, len(record) - 1):
                for j in range(i + 1, len(record)):
                    with self.subTest(demuxer=cls.__name__, cuts=(i, j)):
                        d = cls()
                        self.assertEqual(d.feed(preamble), [])
                        self.assertEqual(d.feed(record[:i]), [])
                        self.assertEqual(d.feed(record[i:j]), [])
                        self.assertEqual(d.feed(record[j:]), [(au, False)])


class BadInputTest(unittest.TestCase):
    def test_truncated_last_record_is_held_back(self):
        # The demuxers have no end-of-stream call: a cut-off record is never returned, its bytes stay
        # in buf (that is what native_probe() in eyepiece_pc.py checks).
        au = AUD + START + PSLICE
        cases = (
            (NativeDemuxer, b'', sglf(au, False, 5)),
            (FlvDemuxer, flv_header() + avc_config(), avc_picture(False, PSLICE)),
        )
        for cls, preamble, record in cases:
            for keep in range(1, len(record)):
                with self.subTest(demuxer=cls.__name__, bytes_kept=keep):
                    d = cls()
                    self.assertEqual(d.feed(preamble + record + record[:keep]), [(au, False)])
                    self.assertEqual(d.feed(b''), [])
                    self.assertEqual(d.buf, record[:keep])

    def test_native_wrong_magic_after_a_good_record(self):
        d = NativeDemuxer()
        good = sglf(AUD + START + PSLICE, False, 5)
        self.assertEqual(len(d.feed(good)), 1)
        with self.assertRaisesRegex(ValueError, 'bad frame record'):
            d.feed(b'SGLX' + good[4:])

    def test_flv_wrong_magic_at_every_split_offset(self):
        data = b'FLX' + flv_stream()[0][3:]          # a valid stream except for the third letter
        for i in range(len(data) + 1):
            with self.subTest(split=i):
                with self.assertRaisesRegex(ValueError, 'not an FLV stream'):
                    feed_all(FlvDemuxer(), [data[:i], data[i:]])

    def test_native_length_limit_is_checked_as_soon_as_the_header_is_complete(self):
        # magic, u32 length, u8 flags, u64 time: no byte of the access unit has arrived yet
        head = b'SGLF' + struct.pack('<IBQ', MAX_TAG + 1, 0, 0)
        d = NativeDemuxer()
        self.assertEqual(feed_all(d, [head[i:i + 1] for i in range(len(head) - 1)]), [])
        with self.assertRaisesRegex(ValueError, 'bad frame record'):
            d.feed(head[-1:])
        # exactly MAX_TAG is allowed: wait for the data, no error
        self.assertEqual(NativeDemuxer().feed(b'SGLF' + struct.pack('<IBQ', MAX_TAG, 0, 0)), [])

    def test_flv_length_limit_is_checked_as_soon_as_the_tag_header_is_complete(self):
        # tag header: u8 type, u24 length (big endian), then 7 bytes of timestamp and stream id
        head = bytes([9]) + (MAX_TAG + 1).to_bytes(3, 'big') + b'\x00' * 7
        d = FlvDemuxer()
        d.feed(flv_header())
        self.assertEqual(feed_all(d, [head[i:i + 1] for i in range(len(head) - 1)]), [])
        with self.assertRaisesRegex(ValueError, 'FLV tag too large'):
            d.feed(head[-1:])
        # exactly MAX_TAG is allowed: wait for the data, no error
        d = FlvDemuxer()
        self.assertEqual(d.feed(flv_header() + bytes([9]) + MAX_TAG.to_bytes(3, 'big') + b'\x00' * 7), [])


class NativeDemuxerTest(unittest.TestCase):
    def test_header_is_17_bytes_like_the_swift_writer(self):
        # sgl-capture.swift writes 4 + 4 + 1 + 8 bytes before the access unit.
        self.assertEqual(NativeDemuxer.HDR.size, 17)

    def test_records_split_at_any_byte(self):
        au1 = AUD + START + SPS + START + PPS + START + IDR
        au2 = AUD + START + PSLICE
        data = sglf(au1, True, 1000) + sglf(au2, False, 11000)
        d, out = NativeDemuxer(), []
        for i in range(len(data)):
            out += d.feed(data[i:i + 1])
        self.assertEqual(out, [(au1, True), (au2, False)])
        self.assertEqual(d.last_capture_us, 11000)
        self.assertEqual(len(d.buf), 0)

    def test_partial_record_waits(self):
        d = NativeDemuxer()
        rec = sglf(AUD + START + PSLICE, False, 5)
        self.assertEqual(d.feed(rec[:-1]), [])
        self.assertEqual(d.feed(rec[-1:]), [(AUD + START + PSLICE, False)])

    def test_bad_magic_raises(self):
        with self.assertRaises(ValueError):
            NativeDemuxer().feed(b'XXXX' + struct.pack('<IBQ', 1, 0, 0) + b'\x00')

    def test_oversized_length_raises(self):
        with self.assertRaises(ValueError):
            NativeDemuxer().feed(b'SGLF' + struct.pack('<IBQ', MAX_TAG + 1, 0, 0))


class FlvDemuxerTest(unittest.TestCase):
    def test_keyframe_gets_aud_and_parameter_sets(self):
        data = flv_header() + avc_config() + avc_picture(True, AUD_NAL, IDR) + avc_picture(False, PSLICE)
        d, out = FlvDemuxer(), []
        for i in range(0, len(data), 3):
            out += d.feed(data[i:i + 3])
        self.assertEqual(out, [
            (AUD + START + SPS + START + PPS + START + IDR, True),
            (AUD + START + PSLICE, False),
        ])

    def test_file_header_and_sequence_header_are_handled_once(self):
        d = FlvDemuxer()
        # neither of them produces a picture
        self.assertEqual(d.feed(flv_header() + avc_config()), [])
        self.assertTrue(d.header_done)
        self.assertEqual(d.params, [SPS, PPS])
        # later chunks are read as tags (no second file header expected), and every keyframe gets
        # exactly one copy of SPS/PPS, also after the encoder repeats the sequence header
        key_au = AUD + START + SPS + START + PPS + START + IDR
        self.assertEqual(d.feed(avc_picture(True, IDR)), [(key_au, True)])
        self.assertEqual(d.feed(avc_config() + avc_picture(True, IDR)), [(key_au, True)])
        self.assertEqual(d.params, [SPS, PPS])

    def test_picture_released_without_waiting_for_the_next(self):
        d = FlvDemuxer()
        d.feed(flv_header() + avc_config())
        self.assertEqual(len(d.feed(avc_picture(False, PSLICE))), 1)

    def test_complete_tag_cannot_release_a_partial_picture(self):
        body = avc_picture(True, IDR)[11:-4]
        for tail in (b'\0', b'\0\0\0\0', avcc(IDR)[:-1]):
            tag = flv_tag(body + tail)
            d = FlvDemuxer()
            self.assertEqual(d.feed(flv_header() + avc_config() + tag[:-1]), [])
            with self.assertRaisesRegex(ValueError, 'NAL'):
                d.feed(tag[-1:])

    def test_truncated_sequence_header_cannot_replace_or_reuse_parameters(self):
        body = avc_config()[11:-4]
        for cut in range(5, len(body)):
            d = FlvDemuxer()
            d.feed(flv_header() + avc_config())
            with self.assertRaisesRegex(ValueError, 'AVC'):
                d.feed(flv_tag(body[:cut]) + avc_picture(True, IDR))
        # A valid empty list means subsequent pictures must supply their own headers.
        d = FlvDemuxer()
        d.feed(flv_header() + avc_config() + flv_tag(body[:10] + b'\xe0\0'))
        self.assertEqual(d.params, [])

    def test_non_video_tags_are_skipped(self):
        d = FlvDemuxer()
        out = d.feed(flv_header() + flv_tag(b'\x02\x00\x0aonMetaData', ttype=18) + avc_picture(False, PSLICE))
        self.assertEqual(out, [(AUD + START + PSLICE, False)])

    def test_not_flv_raises(self):
        with self.assertRaises(ValueError):
            FlvDemuxer().feed(b'\x00\x00\x00\x01' * 4)

    def test_oversized_tag_raises(self):
        d = FlvDemuxer()
        d.feed(flv_header())
        with self.assertRaises(ValueError):
            d.feed(bytes([9]) + (MAX_TAG + 1).to_bytes(3, 'big') + b'\x00' * 7)

    def test_module_has_no_side_imports(self):
        # The demuxers must stay pure (no subprocess, no network) so the Windows sender can import them.
        self.assertEqual(sorted(n for n in vars(flvdemux) if not n.startswith('_')),
                         ['AUD', 'FlvDemuxer', 'MAX_TAG', 'NativeDemuxer', 'START', 'struct'])


if __name__ == '__main__':
    unittest.main()
