"""Read only the two known, plaintext N3 system updates. No mount or target execution."""
import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

import pytest

from test_linux_n3_hal import check_library

RECORDS = Path(__file__).resolve().parents[1] / 'docs/research/n3'
BLOCK = 4096


def _records():
    old = json.loads((RECORDS / 'n3-firmware-0600-evidence.json').read_text(encoding='utf-8'))
    new = json.loads((RECORDS / 'n3-stock-followup-evidence.json').read_text(encoding='utf-8'))['versions']['0900']
    for version, source, modules, image in [
        ('0600', old['source'], old['outer_modules'], old['reconstructed_images'][0]),
        ('0900', new['provenance'], new['modules'], new['reconstruction']),
    ]:
        module, = (m for m in modules if m['chunks'][0]['id'] == '2805')
        yield version, source, module, image


def _write_image(output, transfer, data, size):
    version, _, _, _, *commands = transfer.splitlines()
    if version != '4' or size % BLOCK:
        raise ValueError('expected a block-aligned Android v4 update')
    output.truncate(size)
    cursor = 0
    for command in commands:
        op, ranges = command.split()
        count, *ends = map(int, ranges.split(','))
        if op not in ('new', 'zero', 'erase') or count != len(ends) or count % 2:
            raise ValueError('unsupported transfer command')
        for start, end in zip(ends[::2], ends[1::2]):
            if not 0 <= start < end <= size // BLOCK:
                raise ValueError('block outside system image')
            # This fresh, sparse file already reads as zero in unwritten ranges.
            if op == 'new':
                length = (end - start) * BLOCK
                output.seek(start * BLOCK)
                output.write(memoryview(data)[cursor:cursor + length])
                cursor += length
    if cursor != len(data):
        raise ValueError('transfer length mismatch')


def _system_image(package, target):
    with package.open('rb') as archive:
        size = os.fstat(archive.fileno()).st_size
        records = [r for r in _records() if r[1]['bytes'] == size]
        if not records:
            raise ValueError('unknown N3 archive size')
        digest = hashlib.file_digest(archive, 'sha256').hexdigest()
        record = next((r for r in records if r[1]['sha256'] == digest), None)
        if record is None:
            raise ValueError('unknown N3 archive SHA-256')
        version, _, module, image = record
        archive.seek(0)
        with tarfile.open(fileobj=archive, mode='r:') as tar:
            member = tar.getmember(module['member'])
            assert member.isfile()
            body = tar.extractfile(member).read()
    chunk = module['chunks'][0]
    start = body.index(b'PK\x03\x04')
    payload = body[start:start + (chunk.get('bytes') or chunk['size'])]
    assert hashlib.sha256(payload).hexdigest() == chunk['sha256']
    del body
    with zipfile.ZipFile(io.BytesIO(payload)) as ota:
        transfer = ota.read('system.transfer.list').decode('ascii')
        compressed = ota.read('system.new.dat.br')
    del payload
    data = subprocess.check_output(['brotli', '-dc'], input=compressed)
    assert len(data) == image['new_bytes']
    with target.open('x+b') as output:
        _write_image(output, transfer, data, image['image_bytes'])
        output.seek(0)
        assert hashlib.file_digest(output, 'sha256').hexdigest() == image['sha256']
    print(version, 'archive SHA-256', digest, 'system SHA-256', image['sha256'])
    return version


def test_n3_archive():
    filename = os.getenv('N3_FIRMWARE_ARCHIVE')
    if not filename:
        pytest.skip('set N3_FIRMWARE_ARCHIVE to a recorded 0600 or 0900 update')
    with tempfile.TemporaryDirectory() as folder:
        system = Path(folder) / 'system.img'
        version = _system_image(Path(filename), system)
        for library in ('libduml_hal.so', 'libduml_vcodec.so'):
            path = Path(folder) / library
            path.write_bytes(subprocess.check_output(['debugfs', '-R', f'cat /lib64/{library}', system]))
            check_library(path, version)


def test_n3_archive_rejects_unknown(tmp_path, monkeypatch):
    records = list(_records())
    monkeypatch.setattr(__name__ + '._records', lambda: records)
    fake = tmp_path / 'unknown.bin'
    fake.write_bytes(b'wrong bytes')
    records[0][1]['bytes'] = fake.stat().st_size
    with pytest.raises(ValueError, match='SHA-256'):
        _system_image(fake, tmp_path / 'system.img')
    assert not (tmp_path / 'system.img').exists()


def test_n3_transfer(tmp_path):
    data = b'a' * BLOCK + b'b' * BLOCK
    header = '4\n3\n0\n0\n'
    with (tmp_path / 'system').open('w+b') as output:
        _write_image(output, header + 'zero 2,1,2\nnew 4,2,3,0,1', data, 3 * BLOCK)
        output.seek(0)
        assert output.read() == b'b' * BLOCK + bytes(BLOCK) + b'a' * BLOCK
        for bad in ('new 2,0,4', 'new 2,0,1', 'new 2,0,3', 'new 3,0,2', 'move 2,0,2'):
            with pytest.raises(ValueError):
                _write_image(output, header + bad, data, 3 * BLOCK)
