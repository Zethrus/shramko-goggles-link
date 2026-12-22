"""Offline N3 ELF and function-index checks described in linux/N3_RECEIVER.md."""
import csv
import gzip
import hashlib
import io
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[1] / 'goggles-mods/dist-n3-video0'


def _loader():
    source = (DIST / 'src/n3_video0_rx.c').read_text(encoding='utf-8')
    body = source.split('static int load_hal(')[1].split('static int init_pipeline(')[0]
    lookups = re.findall(r'c->sym\.(\w+)\s*=.*must_sym\(h_(\w+), "(\w+)"\)', body)
    assert len(lookups) == 17
    return lookups, set(re.findall(r'!c->sym\.(\w+)', body))


def _elf(path):
    report = subprocess.check_output(
        ['readelf', '-W', '-S', '-d', '-l', '--dyn-syms', '-V', path.resolve()],
        env={**os.environ, 'LC_ALL': 'C'}, text=True)
    assert "Symbol table '.dynsym'" in report
    needed = re.findall(r'\(NEEDED\).*?\[(.*?)\]', report)
    assert len(needed) == report.count('(NEEDED)')
    section = re.search(r'\] \.text\s+PROGBITS\s+\w+\s+(\w+)\s+(\w+)', report)
    assert section
    offset, size = (int(value, 16) for value in section.groups())
    code = path.read_bytes()[offset:offset + size]
    assert len(code) == size > 0
    return report, needed, hashlib.sha256(code).hexdigest()


def _exports(report):
    # Exclude imports, local/hidden symbols and non-default symbol versions.
    return set(re.findall(r'\bFUNC +(?:GLOBAL|WEAK) +(?:DEFAULT|PROTECTED) +\d+ +(\w+)(?=@@|\s|$)', report))


def test_n3_export_filter():
    assert _exports("""FUNC GLOBAL DEFAULT 12 plain
        FUNC WEAK PROTECTED 12 versioned@@CURRENT
        FUNC GLOBAL DEFAULT 12 old@PREVIOUS
        FUNC GLOBAL DEFAULT UND imported
        FUNC GLOBAL HIDDEN 12 hidden
        FUNC LOCAL DEFAULT 12 local
        OBJECT GLOBAL DEFAULT 12 variable""") == {'plain', 'versioned'}


@pytest.mark.skipif(not shutil.which('readelf'), reason='needs GNU readelf')
def test_n3_receiver_elf():
    report, needed, digest = _elf(DIST / 'n3_video0_rx')
    assert digest == '25cc48d09719c3696022ec1cf438022305b78432cf0244a8ea8ab1951dae203a'
    assert 'Requesting program interpreter: /system/bin/linker64]' in report
    assert needed == ['libdl.so', 'libc.so']
    exports = _exports(report)
    assert 'main' in exports and 'dlopen' not in exports
    versions = re.findall(r'File: (\S+) +Cnt: 1\s+\S+ +Name: LIBC +Flags: none +Version: (\d+)', report)
    assert dict(versions) == {'libc.so': '2', 'libdl.so': '3'}
    imports = re.findall(r'(FUNC|OBJECT) +GLOBAL +DEFAULT +UND +(\w+)@LIBC \((\d)\)', report)
    assert Counter((kind, version) for kind, _, version in imports) == {
        ('FUNC', '2'): 52, ('OBJECT', '2'): 1, ('FUNC', '3'): 3}
    assert ('OBJECT', 'stderr', '2') in imports
    assert {name for _, name, version in imports if version == '3'} == {'dlopen', 'dlerror', 'dlsym'}


def test_n3_library_elf():
    filename = os.getenv('N3_ELF_FILE')
    if not filename:
        pytest.skip('set N3_ELF_FILE to an archived HAL or codec library')
    check_library(Path(filename))


def check_library(path, version=None):
    pins = {
        '0e3e489bbb69cc24662c6ff7b27914985b89f82672f4b093082ed74cfb02c9f4': ('0600', 'hal'),
        '3df35f7d26cfa6db2a18d8db5291bfecd341833c7eb001819ede14aa33b6ef41': ('0900', 'hal'),
        '1ea128023f42ea8d738a6f19ff16b8a45f62258c22a236e68b9374be1c5a0cd6': ('0600/0900', 'vc'),
    }
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest in pins, 'unknown N3 library hash'
    firmware, handle = pins[digest]
    assert version is None or version in firmware.split('/'), 'wrong firmware for this library'
    report, needed, text_hash = _elf(path)
    print(firmware, handle, digest, 'DT_NEEDED', needed, '.text SHA-256', text_hash)
    lookups, required = _loader()
    exports = _exports(report)
    requested = {name for _, lib, name in lookups if lib == handle}
    assert len(requested) == (14 if handle == 'hal' else 3)
    print('direct exports', sorted(requested & exports))
    print('missing startup names', sorted(name for slot, lib, name in lookups
                                          if lib == handle and slot in required and name not in exports))
    assert requested <= exports, sorted(requested - exports)


def test_n3_hal_function_indexes():
    directory = os.getenv('N3_FUNCTION_INDEX_DIR')
    if not directory:
        pytest.skip('set N3_FUNCTION_INDEX_DIR to the two pinned OpenDJI CSV archives')

    def read_index(filename, digest):
        data = (Path(directory) / filename).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, filename
        rows = {name: Counter() for name in ('libduml_hal.so', 'libduml_vcodec.so', 'libOmxFFNetDemuxer.so',
                                             'libOmxPlayer.so', 'libDjiMediaPlayerServer.so', 'libc.so',
                                             'libdl.so', 'linker64', 'test_disp', 'test_vdec')}
        with gzip.open(io.BytesIO(data), 'rt', encoding='utf-8') as stream:
            reader = csv.reader(stream)
            assert next(reader) == ['binary', 'addr', 'addr_hex', 'size', 'hash', 'name']
            for library, _, _, size, signature, name in reader:
                if library in rows:
                    rows[library][name, int(size), signature] += 1
        return rows

    old = read_index('fw-0600.csv.gz', 'd6e8bb951e0d3e0c96581a465e14295cffbc15f590c1167876e415ead60dd376')
    new = read_index('zv300-0900.csv.gz', '3c2927d26e92239da7e1f935799adeb3c11375d01df6325b8444ddb83f44af61')
    for library, count in [('linker64', 2780), ('libc.so', 2791), ('libdl.so', 57)]:
        assert sum(old[library].values()) == count and old[library] == new[library]
    symbols, required = _loader()
    for index in (old, new):
        display = {name for name, _, _ in index['test_disp']}
        decoder = {name for name, _, _ in index['test_vdec']}
        assert {name for _, lib, name in symbols if lib == 'hal'} <= display
        assert {name for _, lib, name in symbols if lib == 'vc'} <= decoder
    for handle, library, count, needed, total in [('hal', 'libduml_hal.so', 2119, 12, 14),
                                                 ('vc', 'libduml_vcodec.so', 643, 2, 3)]:
        # Keep duplicate names and compare within the library the receiver actually requests.
        assert sum(old[library].values()) == count and old[library] == new[library]
        lookups = [(slot, name) for slot, lib, name in symbols if lib == handle]
        assert len({symbol for _, symbol in lookups}) == total
        assert sum(slot in required for slot, _ in lookups) == needed
        for slot, symbol in lookups:
            matches = [(size, h) for name, size, h in old[library] if name == symbol]
            assert matches and all(re.fullmatch('[0-9a-f]{16}', h) for _, h in matches), symbol
            print(library, symbol, 'required' if slot in required else 'unchecked', sorted(matches))

    # Same row counts can hide changes. Compare the player libraries with known .text results.
    for library, count, matches in [('libDjiMediaPlayerServer.so', 532, 532),
                                    ('libOmxFFNetDemuxer.so', 373, 370), ('libOmxPlayer.so', 1122, 388)]:
        assert sum(old[library].values()) == sum(new[library].values()) == count
        assert sum((old[library] & new[library]).values()) == matches
