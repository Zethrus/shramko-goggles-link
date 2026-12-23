"""Read only pinned plaintext N3 update images. No mount or target execution."""
import hashlib
import io
import json
import mmap
import os
import re
import struct
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

import pytest

from test_linux_n3_hal import (CAMERA_ENGINE_SHA256, DECODER, DISPLAY_TEST_SHA256, FILE_FORMAT_SHA256,
                               check_library, check_runtime_exports, check_stock_interfaces)

RECORDS = Path(__file__).resolve().parents[1] / 'docs/research/n3'
BLOCK = 4096
# The older record omits the complete module digest. Pin the verified Assistant copy.
CACHE_0600 = {'bytes': 212161280,
              'sha256': '3ebd6b272b0ae7164f394ea1fc8779501ccac01c27530b07d54c0e5848ee3ca2'}
KERNEL_0600 = '5.4.123-rt59-g3dd1c5c18648-ab24631'


def _records():
    old = json.loads((RECORDS / 'n3-firmware-0600-evidence.json').read_text(encoding='utf-8'))
    versions = json.loads((RECORDS / 'n3-stock-followup-evidence.json').read_text(encoding='utf-8'))['versions']
    for version in ('0600', '0900', '1000'):
        if version == '0600':
            source, modules, image = old['source'], old['outer_modules'], old['reconstructed_images'][0]
        else:
            record = versions[version]
            source, modules, image = record['provenance'], record['modules'], record['reconstruction']
        module, = (m for m in modules if m['chunks'][0]['id'] == '2805')
        yield version, source, module, image
        # Assistant can cache the signed 2805 member separately from the outer tar.
        cache = CACHE_0600 if version == '0600' else module
        yield version, dict(cache, standalone=True), module, image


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
                raise ValueError('block outside partition image')
            # This fresh, sparse file already reads as zero in unwritten ranges.
            if op == 'new':
                length = (end - start) * BLOCK
                output.seek(start * BLOCK)
                output.write(memoryview(data)[cursor:cursor + length])
                cursor += length
    if cursor != len(data):
        raise ValueError('transfer length mismatch')


def _reconstruct(target, image, transfer, compressed):
    data = subprocess.check_output(['brotli', '-dc'], input=compressed)
    assert len(data) == image['new_bytes']
    with target.open('x+b') as output:
        _write_image(output, transfer, data, image['image_bytes'])
        output.seek(0)
        assert hashlib.file_digest(output, 'sha256').hexdigest() == image['sha256']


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
        version, source, module, image = record
        archive.seek(0)
        if source.get('standalone'):
            body = archive.read()
        else:
            with tarfile.open(fileobj=archive, mode='r:') as tar:
                member = tar.getmember(module['member'])
                assert member.isfile()
                body = tar.extractfile(member).read()
        start = body.index(b'PK\x03\x04')
        if hashlib.sha256(memoryview(body)[start:]).hexdigest() != module['payload_sha256']:
            raise ValueError('unexpected N3 cache payload SHA-256')
    chunk = module['chunks'][0]
    payload = body[start:start + (chunk.get('bytes') or chunk['size'])]
    if hashlib.sha256(payload).hexdigest() != chunk['sha256']:
        raise ValueError('unexpected N3 ZIP SHA-256')
    del body
    with zipfile.ZipFile(io.BytesIO(payload)) as ota:
        if version == '0600':
            # Identify the boot container from the archived record. Its contents remain encrypted.
            with ota.open('normal.img') as boot:
                assert hashlib.file_digest(boot, 'sha256').hexdigest() == (
                    '1d3f93d7205ff5fcf926bc0b895d3eb3660876073720def7b24fb4a1e6080ac7')
            record = json.loads((RECORDS / 'n3-firmware-0600-evidence.json').read_text(encoding='utf-8'))
            vendor, = (i for i in record['reconstructed_images'] if i['partition'] == 'vendor')
            _reconstruct(target.with_name('vendor.img'), vendor, ota.read('vendor.transfer.list').decode('ascii'),
                         ota.read('vendor.new.dat.br'))
        transfer = ota.read('system.transfer.list').decode('ascii')
        compressed = ota.read('system.new.dat.br')
    del payload
    _reconstruct(target, image, transfer, compressed)
    print(version, 'archive SHA-256', digest, 'system SHA-256', image['sha256'])
    return version


def _check_display_irqs(hdmi):
    """Distinguish controller, output and plane state in the 0600 bridge's DWARF."""
    module = hdmi.read_bytes()
    assert hashlib.sha256(module).hexdigest() == '193a66170fe367c64f30b2d1cbbe2bdcddfdd83f59ead151280142bd0db5e8de'
    env = dict(os.environ, LC_ALL='C')
    info = subprocess.check_output(['readelf', '-wi', hdmi], text=True, env=env)
    # Scope each member to its parent type. The string table alone loses that distinction.
    types = {}
    for entry in re.split(r'\n +<1><', info):
        if '(DW_TAG_structure_type)' in entry:
            header, *members = entry.split('(DW_TAG_member)')
            match = re.search(r'DW_AT_name\s+.*: (\w+)$', header, re.M)
            if match:
                types[match[1]] = members
    for name, fields in {
        'dji_lcdc_device': {'stop_next_frame_completion': 32},
        'dji_vop_device': {'vop_planes': 3088, 'irq_cnt_rd_done': 10440},
        'dji_plane_status_info': {'cfg_frame_node': 552, 'dma_frame_node': 560, 'plane_inout_queue': 568,
                                  'plane_intout_queue_size': 576, 'frame_repeat': 588, 'total_frame_repeat': 592,
                                  'total_frame_drop': 596, 'cfg_frame_delay_cnt': 604},
        'dji_lcdc_reg_irq': {'all_rd_done': 80, 'plane_rd_done': 112, 'disp_vsync': 240},
        'dji_lcdc_vop_plat_ops': {'bld_irq_handle': 0, 'nbld_irq_handle': 8},
        'dji_output_ops': {'hpd_change_cb_register': 96, 'vblank_tick': 112},
        'lt9611_dev': {'output_dev': 16, 'hdmi_hpd_callback': 200},
    }.items():
        for field, offset in fields.items():
            member, = (m for m in types[name] if f': {field}\n' in m)
            assert re.search(rf'DW_AT_data_member_location:\s+{offset}$', member, re.M), (name, field)

    # lt9611_bind registers the GPIO handler. The output table has a hot-plug hook but no vblank hook.
    relocations = subprocess.check_output(['readelf', '-Wr', hdmi], text=True, env=env)
    assert re.search(r'^0+2d90\s+.*R_AARCH64_CALL26\s+.*request_threaded_irq \+ 0$', relocations, re.M)
    data = relocations.split("Relocation section '.rela.data'", 1)[1].split('\n\n', 1)[0]
    # lt9611_output_funcs begins at .data + 0x18 in this module.
    assert re.search(r'^0+78\s+.*R_AARCH64_ABS64\s+.*\.text \+ 444$', data, re.M)
    assert not re.search(r'^0+88\s', data, re.M)
    assert module[0x71f8 + 0x88:0x71f8 + 0x90] == bytes(8)


def _check_display_alternatives(extract):
    """Separate crash-kernel symbols and updater graphics from the normal display path."""
    image = extract('Image_k2', 'bin').read_bytes()
    assert hashlib.sha256(image).hexdigest() == 'eb9cebe8450e613a016b6b91cf61c1b2985f84a3a0e71c8a9380ccf8080aa078'
    assert image[56:60] == b'ARM\x64' and b'Linux version ' + KERNEL_0600.encode() + b' ' in image
    crash = extract('dji_crashdump.sh', 'bin').read_bytes()
    assert b'kexec -p /system/bin/Image_k2 --initrd=/system/bin/ramdisk_k2.img' in crash
    assert b'/proc/vmcore' in extract('start_dji_system_k2.sh', 'bin').read_bytes()

    # Pinned Image_k2 kallsyms names only. Check every 256th boundary against the marker table.
    tokens = image[0x3f6e80:0x3f7230].split(b'\0')[:256]
    count, = struct.unpack_from('<Q', image, 0x38f640)
    assert count == 35923
    pos = 0x38f648
    names = set()
    for i in range(count):
        if i % 256 == 0:
            assert struct.unpack_from('<I', image, 0x3f6c48 + i // 256 * 4) == (pos - 0x38f648,)
        end = pos + 1 + image[pos]
        names.add(b''.join(tokens[t] for t in image[pos + 1:end])[1:].lower())
        pos = end
    assert pos == 0x3f6c41 and {b'_text', b'crash_smp_send_stop', b'dji_knotify_event_submit'} <= names
    assert not any(re.search(rb'display|lcdc|vop|disp_|dji_fb|drm|dma_fence', name) for name in names)

    updater = extract('dji_update_engine', 'xbin').read_bytes()
    assert hashlib.sha256(updater).hexdigest() == '335be8de57a05d3e661a04948f4e52dd1da2e15d1046293e817a19a403f8d50b'
    # ADF waits on its own fence for 3000 ms. DRM passes zero flags and user data to drmModePageFlip.
    assert struct.unpack_from('<2I', updater, 0x6d0a4 - 0x1000) == (0x52817701, 0x940004ce)
    assert struct.unpack_from('<2I', updater, 0x6edf8 - 0x1000) == (0x2a1f03e3, 0xaa1f03e4)
    assert struct.unpack_from('<I', updater, 0x6ee14 - 0x1000) == (0x9400045b,)


def _check_display_headers(extract):
    """Cross-check the 0600 kernel build and declarations without loading any modules."""
    kernel_headers = extract('kheaders.ko', 'lib/modules')
    hdmi = extract('hdmi_lt9611.ko', 'lib/modules')
    odcma = extract('odcma_drv.ko', 'lib/modules')
    for module in (kernel_headers, hdmi, odcma, extract('vc_decoder.ko', 'lib/modules')):
        info = subprocess.check_output(['readelf', '-Wp', '.modinfo', module], text=True)
        assert f'vermagic={KERNEL_0600} SMP preempt_rt mod_unload aarch64' in info, module.name
    # Source paths and type names in the HDMI bridge come from debug metadata.
    debug = subprocess.check_output(['readelf', '-Wp', '.debug_str', hdmi], text=True)
    assert 'drivers/video/eagle/display/hdmi_lt9611.c' in debug
    assert {'dji_lcdc_device', 'stop_next_frame_completion',
            'dji_fb_frame_node', 'dji_fb_inout_queue'} <= set(debug.split())
    assert {line.split()[-1] for line in debug.splitlines() if 'buildin_frame' in line} == {
        'buildin_frame', 'dji_disp_buildin_frame'}
    assert 'buildin_frame' not in subprocess.check_output(['readelf', '-Ws', hdmi], text=True)
    _check_display_irqs(hdmi)
    data = kernel_headers.read_bytes()
    assert hashlib.sha256(data).hexdigest() == 'e7ce123e87928c50f3484a966609f38a0b87922bc721902868ffdf99dd8aee4b'
    start = data.index(b'\xfd7zXZ\x00')
    display = './include/uapi/video/dji_display.h'
    dss = './include/video/dji_dss.h'
    consumer = './include/video/dji_disp_consumer.h'
    frame = './include/uapi/dji/display/dji_framebuffer_base.h'
    eventpoll = './include/uapi/linux/eventpoll.h'
    dma = './include/linux/dma-buf.h'
    resv = './include/linux/dma-resv.h'
    release = './include/generated/utsrelease.h'
    config = './include/generated/autoconf.h'
    cma = './include/linux/cma.h'
    ion = './include/uapi/linux/ion.h'
    disp_mem = './include/video/dji_disp_mem.h'
    e3t = './include/soc/dji/display/dji_lcdc_e3t.h'
    registers = './include/soc/dji/display/dji_lcdc_reg.h'
    uapi = ('video/dji_display.h', 'video/dji_display_timing.h', 'video/dji_framebuffer.h', 'video/dji_panel.h',
            'dji/display/dji_framebuffer_base.h', 'dji/display/dji_lcdc_common_uapi.h',
            'linux/dma-buf.h', 'linux/sync_file.h', 'drm/drm.h', 'drm/drm_mode.h', 'drm/dji_drm.h')
    wanted = {'./include/uapi/' + name for name in uapi} | {
        dss, consumer, eventpoll, dma, resv, release, config, cma, ion, disp_mem, e3t, registers}
    headers = {}
    with tarfile.open(fileobj=io.BytesIO(data[start:]), mode='r|xz') as archive:
        for member in archive:
            if not member.isfile():
                continue
            assert member.name.rsplit('/', 1)[-1] != 'dji_lcdc.h'
            body = archive.extractfile(member).read()
            assert b'stop_next_frame_completion' not in body, member.name
            if any(name in body for name in (b'dji_fb_frame_node', b'dji_fb_inout_queue',
                                             b'disp_dev_deinit', b'disp_vop_deinit')):
                assert member.name == dss, member.name
            if b'dji_disp_consumer' in body or b'dji_display_wait_vsync' in body:
                assert member.name == consumer, member.name
            if member.name in wanted:
                headers[member.name] = body.decode()
    assert headers[release].strip() == f'#define UTS_RELEASE "{KERNEL_0600}"'
    options = set(headers[config].splitlines())
    for option in ('ARCH_E3T', 'DJI_DISPLAY', 'DJI_DISPLAY_BASE', 'DJI_LCDC', 'DJI_DSS_PANEL', 'DRM_DJI', 'DRM_DJI_VOP_V4',
                   'DMA_SHARED_BUFFER', 'SYNC_FILE', 'ION', 'ION_EAGLE', 'CMA', 'OF_RESERVED_MEM', 'ARM64_4K_PAGES'):
        assert f'#define CONFIG_{option} 1' in options, option
        assert f'#define CONFIG_{option}_MODULE 1' not in options, option
    assert '#define CONFIG_HDMI_LT9611_MODULE 1' in options
    assert not any(line.startswith(('#define CONFIG_ADF ', '#define CONFIG_ADF_MODULE ')) for line in options)
    assert re.findall(r'^#define DRM_IOCTL_DRM_DJI_(\w+)', headers['./include/uapi/drm/dji_drm.h'], re.M) == [
        'BO_CREATE', 'BO_DESTROY', 'GET_ID_TABLE', 'GET_VSYNC']
    print('Kernel', KERNEL_0600, 'matches all four modules. DJI display support configured built-in.')
    assert '#define CONFIG_CMA_AREAS 7' in options
    assert '#define MAX_CMA_AREAS\t(1 + CONFIG_CMA_AREAS)' in headers[cma]
    assert not any(line.startswith('#define CONFIG_CMA_SIZE_') for line in options)
    assert 'struct ion_handle *display_memory_alloc(unsigned int size);' in headers[disp_mem]
    # Heap types vary even within this build. Neither enum identifies the heaps in a request mask.
    assert 'ION_HEAP_TYPE_DMA = 2,' in headers[ion]
    debug = subprocess.check_output(['readelf', '-wi', odcma], text=True, env={**os.environ, 'LC_ALL': 'C'})
    assert re.search(r': ION_HEAP_TYPE_DMA\n\s*<\w+>\s+DW_AT_const_value\s+: 4\b', debug)
    assert 'struct dma_resv *resv;' in headers[dma]
    assert 'get_file(dmabuf->file);' in headers[dma]
    assert 'struct dma_buf *dma_buf_get(int fd);' in headers[dma]
    assert 'void dma_buf_put(struct dma_buf *dmabuf);' in headers[dma]
    assert 'struct dma_fence_cb cb;' in headers[dma] and '} cb_excl, cb_shared;' in headers[dma]
    assert 'void dma_resv_add_shared_fence(' in headers[resv]
    # Only the pinned headers, in the archive test's temporary directory. No linking or execution.
    include = kernel_headers.parent / 'include'
    for name in uapi:
        path = include / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(headers['./include/uapi/' + name], encoding='utf-8')
    (include / 'dji_lcdc_e3t.h').write_text(headers[e3t], encoding='utf-8')
    irq = headers[registers].split('struct dji_lcdc_reg_irq {', 1)[1].split('};', 1)[0]
    assert 'struct dji_lcdc_reg plane_rd_done[DJI_DISP_PLANE_BLD_MAX];' in irq
    assert 'struct dji_lcdc_reg all_rd_done;' in irq
    sys_param = headers[registers].split('struct dji_lcdc_reg_sys_param {', 1)[1].split('};', 1)[0]
    assert 'struct dji_lcdc_reg axi_idle;' in sys_param and 'axi_idle' not in headers[display].lower()
    assert 'read_done' not in headers[display].lower() and 'rd_done' not in headers[display].lower()
    subprocess.run(['cc', '-std=c11', '-fsyntax-only', '-I', include,
                    Path(__file__).with_name('n3_display_layout.c')], check=True)
    for name in (display, dss, frame, eventpoll):
        headers[name] = ' '.join(headers[name].split())
    assert 'int disp_dev_deinit(struct dji_display_device *disp_dev, struct file *filp);' in headers[dss]
    assert 'int disp_vop_deinit(struct dji_display_device *disp_dev, struct dji_disp_parm *disp_parm);' in headers[dss]
    proc = headers[dss].split('struct dji_display_proc {', 1)[1].split('};', 1)[0]
    for entry in ('status', 'plane', 'irqs'):
        assert f'struct proc_dir_entry *{entry};' in proc
    plane = headers[dss].split('struct dji_plane_status_info {', 1)[1].split('};', 1)[0]
    assert 'uint32_t frame_count;' in plane and 'struct dji_fb_frame_node *dma_frame_node;' in plane
    assert 'struct dji_fb_frame_node *cfg_frame_node;' in plane
    # The driver tracks queue size separately from the six addresses in a recycle group.
    assert 'struct dji_fb_inout_queue *plane_inout_queue; int plane_intout_queue_size;' in plane
    assert 'plane_intout_queue_size' not in headers[display]
    assert headers[dss].count('dji_fb_frame_node') == 2 and headers[dss].count('dji_fb_inout_queue') == 1
    assert 'struct dji_frame_buffer_info *curr_frame;' in plane and 'int total_frame_drop;' in plane
    assert 'struct dji_display_feature { int num_vops; unsigned int disp_supported_vops_bitmap;' in headers[display]
    assert '#define EPOLLRDHUP (__force __poll_t)0x00002000' in headers[eventpoll]
    assert '#define EPOLL_CTL_ADD 1' in headers[eventpoll]
    assert '#define EPOLL_CTL_DEL 2' in headers[eventpoll]
    for action in ('get', 'push', 'restore'):
        assert f'int disp_vop_{action}_buildin_frame(' in headers[dss]
    assert not any(name in headers[display].lower() for name in ('buildin_frame', 'builtin_frame', 'built_in_frame'))
    assert 'DISP_VOP_ENABLE_PLANE' not in headers[display] and 'DISP_VOP_PLANE_ENABLE' not in headers[display]
    assert ('int (*set_output_pattern)(struct dji_vop_info *vop_info, struct dji_display_pattern *pattern);'
            in headers[dss])
    # A refresh, a snapshot of the current frame and a group of returned addresses are distinct.
    for name, code in [('GET_VSYNC', '15'), ('RELEASE_PLANE', '61'), ('PUSH_FRAME', '62'),
                       ('POP_FRAME', '63'), ('PEEK_DISPLAYING_FRAME', '65')]:
        assert f'#define DISP_VOP_{name} _IOWR(DISP_IOC_MAGIC, 0x{code}, struct dji_disp_parm)' in headers[display]
    assert 'int (*get_vsync)(struct dji_vop_info *vop_info);' in headers[dss]
    assert 'int (*set_metadata)(struct dji_vop_info *vop_info, struct dji_display_metadata *disp_md);' in headers[dss]
    assert 'struct dji_display_qsync { uint32_t vfp; bool enable; };' in headers[display]
    assert 'DISP_VOP_GET_MD' not in headers[display] and 'DISP_VOP_GET_QSYNC' not in headers[display]
    assert 'int (*check_frame)(struct dji_vop_info *vop_info, enum dji_display_plane_id plane_id, bool clear);' in headers[dss]
    assert ('int (*port_enable)(struct dji_vop_info *vop_info, enum dji_display_port_id port_id, bool enable);'
            in headers[dss])
    assert 'unsigned int port_ref_cnt[DJI_DISP_TYPE_MAX];' in headers[dss]
    # The kernel consumer API takes an opaque display handle. Only pop below takes a recycle group.
    assert 'struct dji_disp_consumer;' in headers[consumer]
    assert 'extern int dji_display_wait_vsync(struct dji_disp_consumer *disp_con);' in headers[consumer]
    for action in ('stop', 'deinit'):
        assert f'extern void dji_display_{action}(struct dji_disp_consumer *disp_con);' in headers[consumer]
    assert ('int (*peek_displaying_frame)(struct dji_vop_info *vop_info, enum dji_display_plane_id plane_id, '
            'struct dji_frame_buffer_info *frame_info);' in headers[dss])
    assert ('int (*pop_frame)(struct dji_vop_info *vop_info, enum dji_display_plane_id plane_id, '
            'struct dji_display_recycle_group *recycle_info);' in headers[dss])
    # The outer release handler has a parameter block. The VOP release hook has no batch argument.
    assert ('int disp_vop_release_plane(struct dji_display_device *disp_dev, '
            'struct dji_disp_parm *disp_parm);' in headers[dss])
    assert 'int (*plane_release)(struct dji_vop_info *vop_info, enum dji_display_plane_id plane_id);' in headers[dss]
    assert ('enum dji_vop_event_type { DJI_VOP_EVENT_NONE = 0, DJI_VOP_EVENT_PORT_ENABLE, '
            'DJI_VOP_EVENT_PORT_DISABLE, DJI_VOP_EVENT_START_PUSHFRAME, DJI_VOP_EVENT_ACQUIRE_PLANE, '
            'DJI_VOP_EVENT_MAX, };' in headers[display])
    assert '#define MAX_NUM_RECYCLE_FRAME_GROUP 6' in headers[display]
    assert ('struct dji_display_recycle_group { int num_frames; void *frame_info[MAX_NUM_RECYCLE_FRAME_GROUP]; };'
            in headers[display])
    assert 'struct dji_display_recycle_group recycle_group;' in headers[display]
    assert '#define DJI_FRGAME_MAX_PLANES 4' in headers[frame]
    assert 'struct dji_frame_buffer_info { unsigned int frame_index;' in headers[frame]
    assert 'enum dji_pixel_fmt pixel_format; void *user_ctx; unsigned long long ion_handle;' in headers[frame]


def check_call(image, va, target):
    # The reviewed 0600 ELF text segments have a 0x1000 VA to file offset difference.
    instruction, = struct.unpack_from('<I', image, va - 0x1000)
    expected = 0x94000000 | (((target - va) // 4) & 0x3ffffff)  # AArch64 BL
    assert instruction == expected, hex(va)


def _check_display_actions(extract):
    """Inspect the six packaged examples without assuming they run on the N3."""
    config = extract('disp_auto_test.json', 'etc').read_bytes()
    assert hashlib.sha256(config).hexdigest() == DISPLAY_TEST_SHA256
    cases = json.loads(config)
    assert list(cases) == [f'case{i}' for i in range(1, 7)]
    release = 'duss_hal_display_release_plane'
    for name, case in cases.items():
        actions = list(case['action_group'].values())
        video, = (a for a in actions if a['type'] == 'frame_config' and a['plane_id'] == 4)
        width = 1440 if name == 'case5' else 1920
        assert video['parms'] == f'0_{width}_1080_chessBoard_{width}x1080_nv12$1'
        # The long test ends the delay loop before stopping. Others stop inside a loop.
        tail = [a for a in actions if a['type'] != 'control_loop_end'][-7:]
        assert [a['type'] for a in tail] == ['stop_pushframe', 'port_disable', release, release, release,
                                             'close', 'delay']
        assert tail[1]['parms'] == '7' and [a['parms']['plane_id'] for a in tail[2:5]] == [4, 5, 6]

    # The program can take a caller-supplied config or default to a different location.
    app = extract('test_disp', 'bin').read_bytes()
    assert app.startswith(b'blackbox/disp_auto_test.json\0', 0x9616)
    for call, target in [
        (0x2a468, 0x7ada0),  # atoi after the filename separator, for fps
        (0x2d730, 0x7af70), (0x2d91c, 0x7af80),  # timer create and destroy
        (0x2ded8, 0x7afc0), (0x43edc, 0x7ae90), (0x2df78, 0x7afd0),  # port, plane, close
        # Separate disp_auto_test path releases planes and deinitializes each source before port disable.
        (0x2eab8, 0x7ae90), (0x2eaec, 0x26f00), (0x2eb34, 0x7afc0), (0x2eb68, 0x7afd0),
    ]:
        check_call(app, call, target)
    osal = extract('libduml_osal.so').read_bytes()
    check_call(osal, 0x14e38, 0x15620)  # pthread_join on the timer thread


def _check_display_diagnostics(extract):
    """Inspect the stock scripts as text only. Their spellings disagree."""
    for name, separator, minimum in [
        ('simulator_test', 'plnae', '250'), ('test_workmode_switch', 'plnae', '50'),
        ('test_scale_percent_switch', 'plnae', '400'), ('test_wl_codec', 'plane', '$min_frame_cnt'),
    ]:
        script = extract(name + '.sh', 'bin').read_text(encoding='utf-8')
        if name == 'simulator_test':
            assert 'ZV900 SIMULATOR TEST' in script
        reader = script.split('function getLcdcVideoPlaneCount()', 1)[1].split('\n}', 1)[0]
        assert 'cat /proc/display/plane' in reader and 'grep "frame cnt:"' in reader, name
        for delimiter in ('VOP', separator):
            assert f"awk -F{delimiter} '{{print $2}}'" in reader, name
        assert script.count('$(getLcdcVideoPlaneCount)') >= 2 and f'$frame_diff -lt {minimum} ]' in script, name
    status = extract('test_djidss_close_user_app.sh', 'bin').read_text(encoding='utf-8')
    assert 'cat /proc/display/status | grep "user pid"' in status
    assert 'user_apps=($@)\nunset user_apps[0]' in status
    assert 'start ${user_apps[$app_index]}' in status
    assert 'elif [ "$cmd" == "start" ]; then\n    recover_user_application' in status


def _check_display_logs(extract):
    """Check the configured collection path without assuming what Assistant exports."""
    for name, filename in [('init.e3t.rc', 'fatal.log'), ('init.log.rc', 'system.log')]:
        init = extract(name, 'etc/init').read_text(encoding='utf-8')
        service, = (line.split() for line in init.splitlines() if line.startswith('service system_log '))
        assert service[2] == '/system/bin/logcat'
        assert service[service.index('-f') + 1] == '/blackbox/system/' + filename
        assert [arg for arg in service if arg.startswith(('*:', 'DUSS26'))] == ['*:E']
    config = json.loads(extract('blackbox.json', 'etc').read_text(encoding='utf-8'))
    collector, = (entry['configuration'] for entry in config['core'] if entry['module'] == 'log_collector')
    assert {'path': '/blackbox/system/', 'module': 'system'} in collector['necessity']
    assert any(entry['module'] == 'log_exporter' for entry in config['application'])


def _check_file_inputs(extract):
    """Distinguish launcher examples from the readers in the stock component list."""
    launcher = extract('media-launch-1.0', 'bin').read_bytes()
    for role in (b'video_reader.usb', b'video_reader.uvc', b'video_reader.udp', b'video_reader.binary',
                 b'iv_renderer.avc.usb_socket', b'iv_renderer.disp_engine.overlay'):
        assert b'OMX.dji.' + role + b'\0' in launcher
    assert b'OMX.dji.video_reader.usb\0' in extract('omx_srctest', 'bin').read_bytes()
    # Registration, URI copy, open, stream probe and packet read in the two readers.
    demux = extract('libOmxFFDemuxer.so').read_bytes()
    for va, target in [(0xa4a8, 0x17fc0), (0xbd84, 0x18080), (0xdca8, 0x18180),
                       (0xdd14, 0x18190), (0x14fd0, 0x184b0)]:
        check_call(demux, va, target)
    binary = extract('libOmxFileSource.so').read_bytes()
    for va, target in [(0x6270, 0xcb20), (0x74ac, 0xcc00), (0x7c1c, 0xccd0),
                       (0x7c30, 0xcce0), (0x9f20, 0xce80), (0x7aec, 0xcc90)]:  # also fopen
        check_call(binary, va, target)
    fmt = extract('libavformat.so').read_bytes()
    assert hashlib.sha256(fmt).hexdigest() == FILE_FORMAT_SHA256
    for va in (0x24154, 0x24160, 0x2416c, 0x24178, 0x24184):
        check_call(fmt, va, 0x25570)  # ffurl_register_protocol
    # djiin2 and djidio open files. Along with file, all three ultimately call read.
    for va, target in [(0x2c7cc, 0x23a20), (0x23ab4, 0x804e0), (0x2c834, 0x23b70), (0x23b84, 0x80530),
                       (0x2bdec, 0x2c680), (0x2bfa8, 0x2c680), (0x2c718, 0x804e0), (0x2c13c, 0x80530),
                       (0x2edc8, 0x809f0), (0x2ef4c, 0x80530)]:
        check_call(fmt, va, target)
    for va in (0x2b9a0, 0x71c00):  # muxbuffer_read and shineIO_read return -EINVAL
        assert struct.unpack_from('<3I', fmt, va - 0x1000) == (0x128002a0, 0xf84107fe, 0xd65f03c0)
    assert struct.unpack_from('<2I', fmt, 0x7d710 - 0x1000) == (0x2a1f03e0, 0xd65f03c0)  # network_init


def _check_camera_display(extract):
    """The camera sink's flush worker and the display are independent on 0600."""
    sink = extract('libOmxCamDispEngSink.so').read_bytes()
    engine = extract('libdcam_media.so').read_bytes()
    assert hashlib.sha256(sink).hexdigest() == 'e197fc8a38070c9589977f9d0cf1573671f9789247f7f9f058702e08b01fd855'
    assert hashlib.sha256(engine).hexdigest() == CAMERA_ENGINE_SHA256
    assert b'OMX.dji.iv_renderer.disp_engine.overlay\0' in sink
    assert b'libdcam_disp_e3t_lcdc.so\0' in sink and b'e3t_disp_eng_create\0' in sink

    # Copy the last pixels and descriptor, then launch and detach a submission worker.
    for va, target in [(0x1f2c4, 0x2f140), (0x1f6ec, 0x2ea40), (0x1fb20, 0x2ea40),
                       (0x1fe4c, 0x2f190), (0x1fea4, 0x2f1a0)]:
        check_call(sink, va, target)
    check_call(sink, 0x203e0, 0x2f230)  # cam_disp_eng_on_frame
    # Both success and the error notification lead to the push-done flag at +0x530.
    assert struct.unpack_from('<I', sink, 0x20464 - 0x1000) == (0x34000100,)  # cbz w0, 0x20484
    check_call(sink, 0x20480, 0x2ebf0)
    assert struct.unpack_from('<3I', sink, 0x20484 - 0x1000) == (0x9114c268, 0x52800029, 0x089ffd09)
    assert struct.unpack_from('<3I', sink, 0x1ff3c - 0x1000) == (0x9114c268, 0x08dffd08, 0x37001608)
    check_call(sink, 0x1fffc, 0x2f210)  # timed wait can be skipped
    # The cached descriptor at +0x4e0 goes to notify_all without decrementing +0x248.
    assert struct.unpack_from('<2I', sink, 0x14d48 - 0x1000) == (0xeb16011f, 0x54000a60)
    check_call(sink, 0x14ef0, 0x2edf0)

    # Frame stats copy two submission counters, with no per-picture identity.
    assert struct.unpack_from('<3I', engine, 0xad80 - 0x1000) == (0xf9401008, 0xd63f0100, 0x34000620)
    for va, load, store in [(0xb0e0, 0xb9407268, 0xb9007268), (0xafc0, 0xb9407668, 0xb9007668)]:
        assert struct.unpack_from('<3I', engine, va - 0x1000) == (load, 0x11000508, store)
    assert struct.unpack_from('<2I', engine, 0xca10 - 0x1000) == (0xb9407288, 0xf94013e9)
    assert struct.unpack_from('<I', engine, 0xca1c - 0x1000) == (0xb9407688,)
    # Backend stop error can join the success path, clear started and return zero.
    check_call(sink, 0x13444, 0x2eb50)
    assert struct.unpack_from('<3I', engine, 0xa4d4 - 0x1000) == (0xf9400808, 0xd63f0100, 0x34000e40)
    assert struct.unpack_from('<I', engine, 0xa4fc - 0x1000) == (0x36000d40,)
    assert struct.unpack_from('<I', engine, 0xa6ac - 0x1000) == (0x3901827f,)
    assert struct.unpack_from('<2I', engine, 0xa6d0 - 0x1000) == (0x2a1f03e0, 0x36000808)


def _check_omx_liveview(extract):
    """Check the 0600 OMX port definitions and state handlers without loading them."""
    sink = extract('libOmxLiveDispSink.so').read_bytes()
    decoder = extract('libOmxVC8000DCodec.so').read_bytes()
    graph = json.loads(extract('latency_first_lvpipe.json', 'etc').read_bytes())
    live, = (n for n in graph['Nodes'] if n['name'] == 'OMX.dji.iv_renderer.yuv.liveview')
    assert live['parameter']['portDef'] == [
        {'portIndex': 0, 'width': 1920, 'height': 1080, 'colorFormat': 'YUV420SP'}]
    assert [(e['fromNode'], e['fromPort'], e['toPort']) for e in graph['Edges']
            if e['toNode'] == live['nodeId']] == [(1, 1, 0)]

    # VideoInit returns (nPorts, nStartPortNumber). The count comes from the
    # renderer itself, independent of how many ports the graph connects.
    assert struct.unpack_from('<4I', sink, 0x11c48 - 0x1000) == (
        0xf0ffffa8, 0xfd44ed00, 0x2a1f03f4, 0xfd000440)  # load 0x89d8, store at +8
    assert struct.unpack_from('<2I', sink, 0x89d8) == (1, 0)
    # Constructor literals: index, direction, initial buffer count, minimum.
    assert struct.unpack_from('<4I', sink, 0x8a10) == (0, 0, 3, 3)
    assert struct.unpack_from('<4I', decoder, 0x6b30) == (1, 1, 4, 3)
    check_call(sink, 0x10b40, 0x298b0)  # input port
    check_call(decoder, 0xe41c, 0x25930)  # output port

    # Idle can initialize a Loaded component even on an error cleanup path.
    check_call(decoder, 0x16a80, 0x25cb0)  # init
    check_call(sink, 0x176c0, 0x29e10)  # init
    check_call(sink, 0x1782c, 0x29a30)  # Idle -> Loaded: deinit
    check_call(sink, 0x11104, 0x29a30)  # destructor also calls deinit
    check_call(sink, 0x177b0, 0x29c80)  # returnLastHoldBuffer
    assert struct.unpack_from('<I', sink, 0x177b4 - 0x1000) == (0xaa1603e0,)  # overwrite result
    assert struct.unpack_from('<I', sink, 0x14604 - 0x1000) == (0x52800157,)  # ten attempts
    assert struct.unpack_from('<2I', sink, 0x1462c - 0x1000) == (0x5290d400, 0x72a00020)  # 100000 us
    check_call(sink, 0x14634, 0x29d60)  # usleep


def _check_omx_frames(extract):
    """Trace the two 0600 frame producers to liveview, without executing firmware."""
    source = extract('libOmxWlVdecSource.so').read_bytes()
    splitter = extract('libOmxSplitter.so').read_bytes()
    decoder = extract('libOmxVC8000DCodec.so').read_bytes()
    core = extract('libOmxCore.so').read_bytes()
    allocator = extract('libOmxDuss.so').read_bytes()
    sink = extract('libOmxLiveDispSink.so').read_bytes()

    # Decoder output changes request 256-byte alignment. Liveview rounds the
    # incoming stride up to the same boundary. Format 21 selects two planes.
    assert struct.unpack_from('<I', decoder, 0x1252c - 0x1000) == (0x52802001,)
    check_call(decoder, 0x12530, 0x25980)  # getStride
    assert struct.unpack_from('<2I', sink, 0x11dcc - 0x1000) == (0x1103fd08, 0x12185d08)
    format_index = 21 - 1  # both jump tables start at format 1
    assert allocator[0x7b36 + format_index] == 0  # first target, 0x112c0
    assert struct.unpack_from('<2I', allocator, 0x112c0 - 0x1000) == (0x52800049, 0x14000045)  # format 2
    assert struct.unpack_from('<I', allocator, 0x113d8 - 0x1000) == (0x53017d08,)  # half-height UV
    assert 0x1f7bc + 4 * core[0x12e35 + format_index] == 0x1f81c  # getFrameSize
    assert struct.unpack_from('<3I', core, 0x1f81c - 0x1000) == (0x1b087d28, 0x0b080508, 0x53017d00)

    # SplitterBase copies six OMX header fields from x21 to x0 through w8/x8.
    # Check matching source and destination offsets, including both pointers.
    for pc, offset, width in [(0x5934, 96, 4), (0x5948, 20, 4), (0x5950, 24, 4),
                              (0x5958, 88, 8), (0x5960, 40, 8), (0x5968, 8, 8)]:
        store = (0xb9000008 if width == 4 else 0xf9000008) | ((offset // width) << 10)
        assert struct.unpack_from('<I', splitter, pc - 0x1000) == (store | 0x400000 | (21 << 5),)
        dest = 0x5944 if pc == 0x5934 else pc + 4
        assert struct.unpack_from('<I', splitter, dest - 0x1000) == (store,)
    check_call(splitter, 0x5a3c, 0x85a0)  # setMask after delivery
    check_call(splitter, 0x5714, 0x8520)  # unsetMask on output return
    check_call(splitter, 0x5720, 0x8530)  # getMask before returning input

    # Both plain producers look up the header by descriptor. Only the
    # wireless producer imports fillWlMetaData. Bit 6 selects extra data.
    check_call(decoder, 0xf634, 0x25b20)  # getBufferHeader
    check_call(source, 0xdd44, 0x17820)
    assert b'fillWlMetaData' in source and b'fillWlMetaData' not in decoder
    check_call(source, 0xe284, 0x17840)
    assert struct.unpack_from('<I', core, 0x2087c - 0x1000) == (0x321a0108,)  # OR 0x40
    assert struct.unpack_from('<I', sink, 0x18838 - 0x1000) == (0x373000c9,)  # TBNZ bit 6
    # No extra data and no container: null metadata skips the frame ID update.
    assert struct.unpack_from('<4I', sink, 0x18840 - 0x1000) == (
        0xaa1f03f4, 0x39554a68, 0x350001a8, 0x14000019)
    assert struct.unpack_from('<I', sink, 0x188b0 - 0x1000) == (0xb4004ab4,)  # CBZ x20, 0x19204
    assert struct.unpack_from('<I', sink, 0x19214 - 0x1000) == (0x2a1f03e0,)  # return 0
    check_call(sink, 0x1a184, 0x29fa0)  # getLvmtAndUpdateFrameId
    check_call(sink, 0x1a248, 0x2a040)  # display push

    # A callback increments the count even when the peer refuses the header
    # and the core has to attempt a local requeue.
    check_call(core, 0x2df00, 0x37160)  # pushBuffer
    assert struct.unpack_from('<I', sink, 0x198a8 - 0x1000) == (0x2a1f03e2,)  # zero retries
    check_call(sink, 0x198ac, 0x2a020)  # returnBuffer
    assert struct.unpack_from('<4I', sink, 0x198b0 - 0x1000) == (
        0x9109c2a8, 0x52800029, 0xb8e90108, 0x14000014)  # add one at +0x270, branch to success
    assert struct.unpack_from('<I', sink, 0x1990c - 0x1000) == (0x2a1f03f6,)
    _check_omx_returns(core, decoder)
    _check_omx_client(core, decoder, sink, allocator)
    _check_omx_mapping(core, decoder, allocator, extract('libduml_hal.so').read_bytes(),
                       extract('libion.so').read_bytes())


def _check_omx_returns(core, decoder):
    """Separate tunnel acceptance, port ownership and decoder submission on 0600."""
    # The tunnel bypasses the two client callbacks. FillThisBuffer queues a
    # message and returns success before the worker's result is available.
    assert struct.unpack_from('<I', core, 0x2dd68 - 0x1000) == (0x370000e8,)  # TBNZ to 0x2dd84
    check_call(core, 0x2dd7c, 0x37200)  # notifyFillBufferDone
    check_call(core, 0x2de74, 0x371f0)  # notifyEmptyBufferDone
    check_call(core, 0x258ec, 0x36ff0)  # fillThisBuffer
    check_call(core, 0x28af0, 0x25c10)  # message push
    assert struct.unpack_from('<I', core, 0x28b04 - 0x1000) == (0x2a1f03f4,)  # success
    check_call(core, 0x28d48, 0x29290)  # worker pop
    assert struct.unpack_from('<3I', core, 0x28e48 - 0x1000) == (
        0xf9403d08, 0xd63f0100, 0xaa1703e0)  # bufferHandler, overwrite x0
    check_call(core, 0x29bb8, 0x37160)  # pushBuffer
    assert struct.unpack_from('<3I', core, 0x29c50 - 0x1000) == (
        0xf9404908, 0xd63f0100, 0x2a1f03f3)  # processBuffer, discard status

    # The owner byte reported by dumpPortInfo is already set on the full path.
    assert struct.unpack_from('<I', core, 0x2dbac - 0x1000) == (0x3940239c,)  # load byte at +8
    assert struct.unpack_from('<2I', core, 0x3007c - 0x1000) == (0x52800028, 0x39002128)  # store 1 at +8
    assert struct.unpack_from('<2I', core, 0x300e4 - 0x1000) == (0xeb970f1f, 0x54000d82)  # B.HS
    check_call(core, 0x3032c, 0x37100)  # dumpPortInfo

    check_call(decoder, 0x177b4, 0x25f50)  # getBuffer
    assert struct.unpack_from('<I', decoder, 0x177bc - 0x1000) == (0xaa0003f8,)  # header in x24
    check_call(decoder, 0x18270, 0x25f70)  # output duss_hal_vdec_decstrm
    assert struct.unpack_from('<I', decoder, 0x18274 - 0x1000) == (0x340002e0,)  # CBZ w0, 0x182d0
    assert struct.unpack_from('<2I', decoder, 0x182e0 - 0x1000) == (0xb8e90368, 0xb8e90328)  # counters
    check_call(decoder, 0x182e8, 0x258f0)  # getLogLevel
    assert struct.unpack_from('<2I', decoder, 0x182ec - 0x1000) == (0x7100041f, 0x5400034c)  # >1 skips log
    assert struct.unpack_from('<I', decoder, 0x18340 - 0x1000) == (0xaa1803e6,)  # header in x6
    check_call(decoder, 0x18354, 0x25910)  # optional log
    check_call(decoder, 0x18360, 0x25f80)  # popBuffer

    # Failure compares the old count to 10. <=10 bypasses the pop and event.
    assert struct.unpack_from('<6I', decoder, 0x182b8 - 0x1000) == (
        0xb9430a68, 0x11000509, 0x7100291f, 0xb9030a69, 0x5400054d, 0x14000173)
    check_call(decoder, 0x188a0, 0x25f30)  # popAndReturnBuffer
    assert struct.unpack_from('<2I', decoder, 0x188b4 - 0x1000) == (0x52800023, 0xaa1f03e4)  # port 1, NULL
    check_call(decoder, 0x188bc, 0x25c20)  # notifyEvent


def _check_omx_client(core, decoder, sink, allocator):
    """Check client header identity, descriptor ownership and interrupted returns on 0600."""
    # EmptyBufferDone and FillBufferDone receive the original header in x2.
    for pc, slot in [(0x2b16c, 0xf9400508), (0x2b1dc, 0xf9400908)]:
        assert struct.unpack_from('<6I', core, pc - 0x1000) == (
            slot, 0xb40000c8, 0xf9400c00, 0xaa0103e2, 0xf9400801, 0xd63f0100)
    check_call(decoder, 0xfb28, 0x25b70)  # frameBufferFullProcess -> returnBuffer
    assert struct.unpack_from('<I', decoder, 0xfb58 - 0x1000) == (0xf9402e96,)  # later timestamp read

    # OMXUseBuffer passes NULL in x5. allocateBuffer passes the allocation,
    # independently of the mapped data in x4. Both use port slot +0x38.
    assert struct.unpack_from('<4I', core, 0x25508 - 0x1000) == (
        0xaa1f03e5, 0xf9400008, 0xf9401d08, 0xd63f0100)
    assert struct.unpack_from('<3I', core, 0x2e108 - 0x1000) == (0xf9401d08, 0xaa1703e5, 0xd63f0100)
    assert struct.unpack_from('<I', core, 0x2e66c - 0x1000) == (0xaa0503f5,)  # x21 = x5
    assert struct.unpack_from('<I', core, 0x2e8c0 - 0x1000) == (0xa9025417,)  # app +32, descriptor +40
    check_call(sink, 0x10b5c, 0x298c0)  # FrameAllocator
    check_call(sink, 0x10b68, 0x298d0)  # setAllocator
    check_call(allocator, 0x114b8, 0x16dc0)  # initFrameBuffer
    check_call(allocator, 0x114dc, 0x16d50)  # duss_hal_mem_alloc
    assert struct.unpack_from('<3I', allocator, 0x1189c - 0x1000) == (
        0x7100051f, 0x54000780, 0x35000748)  # mode 1 keeps descriptor, mode 0 maps
    check_call(allocator, 0x118b4, 0x16d70)  # duss_hal_mem_map
    assert struct.unpack_from('<5I', sink, 0x1a044 - 0x1000) == (
        0x9100a288, 0x34000049, 0xf9400108, 0xf9400116, 0xb94052c8)  # read descriptor from +40
    # A non-tunneled free with a descriptor calls unmap and release.
    assert struct.unpack_from('<4I', core, 0x2e398 - 0x1000) == (
        0xf94016a1, 0xb4000181, 0x3945b268, 0x37000148)
    assert struct.unpack_from('<2I', core, 0x2e3b0 - 0x1000) == (0xf9401508, 0xd63f0100)
    assert struct.unpack_from('<2I', core, 0x2e3c4 - 0x1000) == (0xf9400d08, 0xd63f0100)

    # Empty input, failed display push and normal completion converge. The
    # input return clears length and flags before notifying the client.
    assert struct.unpack_from('<I', sink, 0x1a03c - 0x1000) == (0x340006a8,)  # empty
    assert struct.unpack_from('<I', sink, 0x1a324 - 0x1000) == (0x34000657,)  # success skips error return
    check_call(sink, 0x1a164, 0x2a020)  # same returnBuffer as the display callback
    check_call(sink, 0x1a388, 0x2a020)
    assert struct.unpack_from('<3I', core, 0x2de64 - 0x1000) == (0xb900169f, 0xaa1403e1, 0xb900629f)

    # Flush returns queued headers and separately checks outstanding owners.
    assert struct.unpack_from('<I', core, 0x2d6d0 - 0x1000) == (0xb900151f,)  # zero filled length
    check_call(core, 0x2d6e8, 0x372e0)  # returnBuffer
    assert struct.unpack_from('<2I', core, 0x2da00 - 0x1000) == (0x39402108, 0x34ffff68)  # owner +8
    assert struct.unpack_from('<I', core, 0x2d9ec - 0x1000) == (0x390002bc,)  # delay flag
    assert struct.unpack_from('<2I', core, 0x2da7c - 0x1000) == (0x52820214, 0x72b00014)  # 0x80001010
    assert struct.unpack_from('<I', core, 0x2b0e8 - 0x1000) == (0x34000220,)  # only zero reaches flag check
    assert struct.unpack_from('<2I', core, 0x2b12c - 0x1000) == (0x394013e8, 0x35fffbc8)  # delayed
    check_call(core, 0x2b14c, 0x37140)  # portFlush completion event


def _check_omx_mapping(core, decoder, allocator, hal, ion):
    """Follow the plain FrameAllocator defaults into the 0600 ION backend."""
    check_call(decoder, 0xe5c8, 0x259a0)  # same FrameAllocator constructor as the live sink
    check_call(decoder, 0xe5d4, 0x25960)  # setAllocator
    check_call(allocator, 0x110c8, 0x16d30)  # BufferAllocator
    assert struct.unpack_from('<I', core, 0x2becc - 0x1000) == (0xb900081f,)  # map type = 0
    assert struct.unpack_from('<I', allocator, 0x110fc - 0x1000) == (0xb900427f,)  # flags = 0
    assert struct.unpack_from('<I', allocator, 0x114cc - 0x1000) == (0xb94042a5,)  # flags in w5
    assert struct.unpack_from('<I', hal, 0x76fbc - 0x1000) == (0x2a0503f6,)  # w22 = w5
    assert struct.unpack_from('<I', hal, 0x7727c - 0x1000) == (0x29035ab3,)  # flags at handle +28

    # The ordinary mapping requests read/write and shared access.
    assert struct.unpack_from('<I', hal, 0x77afc - 0x1000) == (0x52800062,)  # protection = 3
    assert struct.unpack_from('<I', hal, 0x77c30 - 0x1000) == (0x52800024,)  # MAP_SHARED
    check_call(hal, 0x77c44, 0xe2b10)  # ion_map
    assert struct.unpack_from('<2I', ion, 0x2028 - 0x1000) == (0x2a1703e2, 0xb9400fe3)
    check_call(ion, 0x2034, 0x2c10)  # mmap

    # Format 21 initialization fills both planes before requesting sync.
    check_call(allocator, 0x11960, 0x16dd0)
    check_call(allocator, 0x11974, 0x16dd0)
    assert struct.unpack_from('<I', allocator, 0x1197c - 0x1000) == (0x528002c1,)  # 0x16
    check_call(allocator, 0x11980, 0x16e00)
    check_call(hal, 0x77efc, 0x785b0)  # ordinary ION sync -> range sync
    # Missing mapping reaches exit even before the uncached fast path.
    assert struct.unpack_from('<2I', hal, 0x785d0 - 0x1000) == (0xf9401428, 0xb4000ee8)
    check_call(hal, 0x78804, 0xe2580)  # exit
    assert struct.unpack_from('<2I', hal, 0x7867c - 0x1000) == (0x3940728b, 0x3720028b)  # bit 4
    assert struct.unpack_from('<2I', hal, 0x786c8 - 0x1000) == (0x2a1f03e0, 0x17ffffe3)  # success
    check_call(hal, 0x7870c, 0xe29d0)  # ion_custom_sync on cached path


def _check_compositor(extract):
    config = json.loads(extract('zv90x_gui_disp.json', 'etc/gui').read_bytes())
    assert (config['gui_width'], config['gui_height']) == (1920, 1080)
    assert config['composer'] == 'lcdc' and config['plane'] == 'DUSS_DISP_PLANE_GRAP0'
    assert config['pixel_format'] == config['lcd_display_format'] == 'DUSS_PIXFMT_ARGB8_I32'

    # Text offsets are 0x1000 below the ELF addresses in both pinned 0600 libraries.
    gui = extract('libewplatform_unity.so').read_bytes()
    assert struct.unpack_from('<I', gui, 0x23b60 - 0x1000) == (0xd65f03c0,)  # WaitForCompletion: ret
    compositor = extract('liblw_compositor.so').read_bytes()
    assert struct.unpack_from('<I', compositor, 0x10d64 - 0x1000) == (0x2a1f03e0,)  # pushBuffer ignores pushBack
    # ScaleHandler::process with no operations and a first input skips the draw and returns zero.
    assert struct.unpack_from('<I', compositor, 0x14558 - 0x1000) == (0x34000188,)  # cbz w8, 0x14588
    assert struct.unpack_from('<2I', compositor, 0x14588 - 0x1000) == (
        0x2a1f03f9, 0xb5001156)  # mov w25, wzr then cbnz x22, 0x147b4
    assert struct.unpack_from('<I', compositor, 0x147c4 - 0x1000) == (0x2a1903e0,)  # mov w0, w25


def _check_usb_and_album(extract):
    """Check the stock USB configuration, Album availability and Gallery exit on 0600."""
    from linux import n3_linux as n3

    rules = extract('init.e3t.usb.rc', 'etc/init').read_text(encoding='utf-8')
    setup = extract('setup_usb.sh', 'bin').read_text(encoding='utf-8')
    profile = 'rndis,mass_storage,bulk,acm'
    assert f'setprop sys.usb.config {profile}\n' in setup
    assert 'empty_storage' not in rules + setup
    network = json.loads((RECORDS / 'n3-usb-network-evidence.json').read_text(encoding='utf-8'))['offline_archive']
    table = json.loads(extract('device_table.json', 'etc').read_bytes())
    assert table['host_info']['rndis0_ip'] == network['configured_rndis0_ipv4'] == n3.video.RX_HOST
    dji_sys = extract('dji_sys', 'bin').read_bytes()
    assert hashlib.sha256(dji_sys).hexdigest() == network['binary']['sha256']
    assert network['runtime_override_property'].encode() + b'\0' in dji_sys
    assert b'rndis,empty_storage,bulk\0' in dji_sys

    # The profile name alone does not tell us which functions get linked.
    blocks = dict(block.split('\n', 1) for block in rules.split('\non ')[1:])
    unconfigured = blocks['property:sys.usb.config=none']
    assert 'setprop sys.usb.state ${sys.usb.config}' in unconfigured
    assert not re.search(r'^\s*(?:start|restart|class_start|trigger|exec)\s', unconfigured, re.M)
    assert 'dji_glasses' not in rules + setup and 'glasses_service' not in rules + setup
    expected = ['rndis.0', 'mass_storage.0', 'ffs.bulk', 'ffs.bulk4', 'ffs.bulk5', 'ffs.bulk6', 'ffs.bulk1']
    root = '/sys/kernel/config/usb_gadget/g1'
    assert re.findall(rf'mkdir {root}/configs/(c\.\d+)\s', rules) == ['c.1']
    for event in ('init_usb1', f'property:sys.usb.config={profile}'):
        links = [row.split()[1:] for row in blocks[event].splitlines() if row.strip().startswith('symlink ')]
        # Initial setup has an extra eighth link. The stock profile has seven.
        assert len(links) == (8 if event == 'init_usb1' else 7)
        assert links[:7] == [[f'{root}/functions/{name}', f'{root}/configs/c.1/f{i}']
                             for i, name in enumerate(expected, 1)], event
    for event, body in blocks.items():
        if 'rndis' in event or '/functions/rndis.0 ' in body:
            assert '/functions/mass_storage.0 ' in body, event

    # Pin the comparison strings in the inspected VolumeManager::handleUsbEvent.
    vold = extract('vold', 'bin').read_bytes()
    assert hashlib.sha256(vold).hexdigest() == '877855bd87989e00b7aba274f33a8e7ce4ef684d68faf683ffdcbc7f6988a1f1'
    assert vold.startswith(b'/devices/virtual/android_usb/android0\0', 0x1b4d9)
    assert vold.startswith(b'CONFIGURED\0', 0x1a681)
    assert vold.startswith(b'DISCONNECTED\0', 0x17bf6)

    check_call(vold, 0xbd428, 0xbc450)  # unmount
    check_call(vold, 0xbd434, 0xbd890)  # exportPC
    check_call(vold, 0xbd448, 0xbcce0)  # mount on export failure
    check_call(vold, 0xbeb50, 0x896b0)  # releaseExportPCInfo
    check_call(vold, 0xbeb58, 0xbcce0)  # mount on detach

    gallery = extract('libew_gls.so').read_bytes()
    assert hashlib.sha256(gallery).hexdigest() == '4fe586f78ab9c4d4411b1f217d826189cbc19e840b67c93c39f4193d0729eb5c'
    assert b'/system/etc/gui/zv90x_gui_disp.json\0' in gallery
    assert b'libewplatform_unity.so\0' in gallery
    # DuGalleryMenuG_Init passes each comparison value in w2 immediately before the call.
    status_eq = {0x5547590: 0, 0x55475d0: 3, 0x5547634: 8, 0x5547674: 9}
    recording_neq = {0x5547730: 3, 0x5547780: 2, 0x55477c0: 4}
    for target, comparisons in ((0x56ea070, status_eq), (0x56e7270, recording_neq)):
        for va, value in comparisons.items():
            check_call(gallery, va, target)
            mov, = struct.unpack_from('<I', gallery, va - 0x1004)
            expected = 0x52800002 | (value << 5) if value else 0x2a1f03e2  # zero uses wzr
            assert mov == expected, hex(va)
    check_call(gallery, 0x5672860, 0x56ea140)  # OnSetEnableOutlet
    check_call(gallery, 0x567287c, 0x56f0e80)  # OnSetVisibleOutlet

    # OnSetPageState dispatches state 6 to stop and state 7 to the live-view request.
    states = gallery[0xed8044:0xed8044 + 9]
    assert [0x55414c4 + 4 * states[i] for i in (6, 7)] == [0x55417cc, 0x5541598]
    check_call(gallery, 0x5541818, 0x56e6c30)  # RequestStop
    check_call(gallery, 0x5541648, 0x56e8aa0)  # TimeoutTask_Initialize
    check_call(gallery, 0x554166c, 0x56e6800)  # WorkMode_OnSetMode
    # Both the live-view notification and the timeout select page state 2.
    for va, value in ((0x553e78c, 7), (0x5541638, 5000), (0x5541668, 1), (0x55408f0, 2), (0x55419c8, 2)):
        mov, = struct.unpack_from('<I', gallery, va - 0x1000)
        assert mov == 0x52800001 | (value << 5), hex(va)  # mov w1, #value


def _check_display_boot(extract):
    """Trace the 0600 normal boot request without running init or the scripts."""
    init = extract('init.e3t.rc', 'etc/init').read_text(encoding='utf-8')
    assert ('service start_dji_system /system/bin/start_dji_system.sh\n'
            '    class main\n    oneshot\n\n') in init
    boot = extract('start_dji_system.sh', 'bin').read_text(encoding='utf-8').splitlines()
    dispatch = boot.index('    product_$1_config')
    assert boot.index('source product_config.sh') < dispatch < boot.index('boot_config service')

    product = extract('product_config.sh', 'bin').read_text(encoding='utf-8')
    early = product.split('\nproduct_service_early_config()\n', 1)[1].split('\n}', 1)[0]
    assert '    start system_log\n' in early
    assert 'bootmode=`cat /sys/devices/platform/soc/soc:bootmode/bootmode`' in product
    service = product.split('\nproduct_service_config()\n', 1)[1].split('\n}', 1)[0]
    branch = service.split("if [ $bootmode == '1' ]; then", 1)[1].split('\n    fi', 1)[0]
    charger, normal = branch.split('\n    else\n')
    assert 'dji.glasses_service' not in charger
    assert product.count('dji.glasses_service') == normal.count('setprop dji.glasses_service 1\n') == 1

    ui = extract('dji_glasses.rc', 'etc/init').read_text(encoding='utf-8')
    assert ' '.join(ui.split()) == (
        'service dji_glasses /system/bin/dji_glasses -g -f disabled user root '
        'on property:dji.glasses_service=1 start dji_glasses '
        'on property:dji.glasses_service=0 stop dji_glasses')

    # Pin the exact executable and LCD monitor strings from the offline callback review.
    app = extract('dji_glasses', 'bin').read_bytes()
    assert hashlib.sha256(app).hexdigest() == '7f4589c84ff87bffed59e3d636b7fbd7be8bfceab86b28b024d94c272b7426a4'
    assert app.startswith(b'dji.debug.lcd_recover\0', 0xcf67)
    assert app.startswith(b'gs_backlight_detect_and_recover_bl\0', 0xec26)
    assert app.startswith(b'%s() line %d: running\0', 0xb452)

    # Account for the other literal service requests outside normal boot and init.
    for name in ('dji_sys', 'cpu_dvfs.sh', 'cpu_hotplug.sh', 'ddr_dfs.sh', 'devpd_ctrl.sh',
                 'system_suspend_rtc_resume.sh'):
        assert b'setprop dji.glasses_service 0' in extract(name, 'bin').read_bytes(), name
    for name, line in [('simulator_test.sh', b'start dji_glasses'),
                       ('player_test_script.sh', b'start dji_media_player dji_glasses dji_media_server'),
                       ('zv900_timing_switch_test.sh', b'# start dji_glasses')]:
        script = extract(name, 'bin').read_bytes()
        assert line in (row.strip() for row in script.splitlines()), name


def _check_image_paths(system, vendor):
    """Check the stock mount entry and direct references, without inferring runtime cleanup."""
    fstab = subprocess.check_output(['debugfs', '-R', 'cat /etc/fstab.e3t', vendor], text=True)
    data, = (row.split() for row in fstab.splitlines() if row.split()[1:2] == ['/data'])
    assert data[:3] == ['/dev/block/by-name/userdata', '/data', 'ext4']
    etc = subprocess.check_output(['debugfs', '-R', 'ls -p /etc', system])
    assert b'/omx_config.json/' in etc and b'/omx_comp.txt/' not in etc
    assert b'/rtp_player_pipe_aac.json/' in etc
    for path in (system, vendor):
        with path.open('rb') as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as image:
            requests = re.findall(rb'dji\.glasses_service(.{0,2})', image)
            assert sorted(requests) == ([b' 0'] * 6 + [b' 1', b'=0', b'=1'] if path == system else [])
            assert image.find(b'init.svc.dji_glasses') == -1
            # Both occurrences of the camera wrapper name belong to libdcam_base.so.
            for symbol, count in ((b'vmem_import_fd_dbg', 2),
                                  (b'gls_player_play_file', 2), (b'player_set_data_source', 10),
                                  (b'_ZN8EwAddons9UsbEngine12receiveFrameEP17duss_frame_buffer', 1),
                                  (b'_ZN8EwAddons9UsbEngine9pushFrameEP17duss_frame_buffer', 2),
                                  (b'mirror_control_downward_get_entry', 1),
                                  (b'_ZN14DjiMediaPlayer13setDataSourceEPKc', 3),
                                  (b'video_reader.avc.mdc', 2), (b'video_reader.hevc.mdc', 2),
                                  (b'OMX.dji.video_reader.usb', 2), (b'OMX.dji.video_reader.uvc', 1),
                                  (b'OMX.dji.video_reader.udp', 1), (b'OMX.dji.video_reader.binary', 2),
                                  (b'OMX.dji.iv_renderer.avc.usb_socket', 1),
                                  (b'OMX.dji.iv_renderer.disp_engine.overlay', 2),
                                  (b'libdcam_disp_e3t_lcdc.so', 1), (b'e3t_disp_eng_create', 1),
                                  (b'simulator_mdc_channel', 1), (b'create_simulator_linker', 2),
                                  (b'start_simulator_linker', 2)):
                assert len(re.findall(re.escape(symbol) + b'\0', image)) == (count if path == system else 0), symbol
            # Only directory entries contain these names. Computed paths remain possible.
            for name in (b'rtp_player_pipe', b'simulator_test.sh', b'player_test_script.sh',
                         b'zv900_timing_switch_test.sh', b'test_djidss_close_user_app.sh'):
                first = image.find(name)
                if path == system:
                    assert first >= 0 and image.find(name, first + 1) == -1, name
                else:
                    assert first == -1, name
            assert image.find(b'/data/local/tmp') >= 0
            # No plain flattened device tree magic or explicit CMA size argument in either image.
            for name in (b'\xd0\x0d\xfe\xed', b'cma=', b'linux,cma',
                         b'shramko-n3', b'n3_video0_rx', b'stop_revert.sh', b'/odji', b'mod_n3_menu.so',
                         b'dji_display_wait_vsync', b'dji_display_stop', b'dji_display_deinit',
                         b'disp_dev_deinit', b'disp_vop_deinit',
                         b'/proc/display/irqs', b'extra_blending'):
                assert image.find(name) == -1, (path.name, name)


def _media_configs(image):
    """Find media definitions independently of the filenames in the stock player checks."""
    def read(command, inode):
        return subprocess.check_output(['debugfs', '-R', f'{command} <{inode}>', image],
                                       stderr=subprocess.DEVNULL)

    pending = [(2, '')]  # ext4 root inode
    seen = set()
    media = set()
    count = 0
    while pending:
        inode, directory = pending.pop()
        assert inode not in seen
        seen.add(inode)
        # debugfs can report an unreadable directory on stderr and still exit zero.
        listing = read('ls -p', inode).decode()
        assert listing.startswith(f'/{inode}/04'), f'Cannot list {image}:{directory}/'
        for row in listing.splitlines():
            if not row:
                continue
            _, index, mode, _, _, name, size, _ = row.split('/')
            if not int(index) or name in ('.', '..'):
                continue
            path = f'{directory}/{name}'
            if mode.startswith('04'):
                pending.append((int(index), path))
            elif mode.startswith('10') and name.lower().endswith('.json'):
                data = read('cat', int(index))
                assert len(data) == int(size), path
                config = json.loads(data)
                count += 1
                if not isinstance(config, dict):
                    continue
                keys = config.keys()
                if {'Nodes', 'Edges'} <= keys or keys & {'MediaPipes', 'modes', 'component'}:
                    media.add(path)
    return count, media


def test_n3_media_config_discovery(monkeypatch):
    graph = b'{"Nodes": [], "Edges": []}'
    listing = {
        'ls -p <2>': b'/2/040755/0/0/.//\n/3/040755/0/0/sub//\n/4/120777/0/0/link/3/\n',
        'ls -p <3>': (f'/3/040755/0/0/.//\n/2/040755/0/0/..//\n/5/100644/0/0/other.JSON/{len(graph)}/\n'
                      '/6/100644/0/0/powerhint.json/12/\n').encode(),
        'cat <5>': graph,
        'cat <6>': b'{"Nodes":[]}',
    }
    monkeypatch.setattr(subprocess, 'check_output', lambda cmd, **kw: listing[cmd[2]])
    assert _media_configs('test.img') == (2, {'/sub/other.JSON'})
    listing['ls -p <3>'] = b''
    with pytest.raises(AssertionError, match='Cannot list test.img:/sub/'):
        _media_configs('test.img')


def test_n3_archive():
    filename = os.getenv('N3_FIRMWARE_ARCHIVE')
    if not filename:
        pytest.skip('set N3_FIRMWARE_ARCHIVE to a recorded 0600, 0900 or 1000 update or system module')
    with tempfile.TemporaryDirectory() as folder:
        system = Path(folder) / 'system.img'
        version = _system_image(Path(filename), system)
        inspected = set()

        def extract(name, directory='lib64'):
            path = Path(folder) / name
            path.write_bytes(subprocess.check_output(['debugfs', '-R', f'cat /{directory}/{name}', system]))
            inspected.add(f'/{directory}/{name}')
            return path

        check_library(extract('libduml_hal.so'), version)
        check_library(extract('libduml_vcodec.so'), version, decoder=extract(DECODER))
        check_stock_interfaces(extract, version)
        if version == '0600':
            count, media = _media_configs(system)
            assert media <= inspected, f'Unreviewed media configurations: {sorted(media - inspected)}'
            assert (count, len(media)) == (339, 10)
            assert _media_configs(system.with_name('vendor.img')) == (0, set())
            print(f'0600 system: checked {len(media)} media definitions across {count} JSON files. Vendor: none.')
            check_runtime_exports(extract)
            _check_display_headers(extract)
            _check_display_alternatives(extract)
            _check_display_actions(extract)
            _check_display_diagnostics(extract)
            _check_display_logs(extract)
            _check_file_inputs(extract)
            _check_camera_display(extract)
            _check_omx_liveview(extract)
            _check_omx_frames(extract)
            _check_compositor(extract)
            _check_usb_and_album(extract)
            _check_display_boot(extract)
            _check_image_paths(system, system.with_name('vendor.img'))


def test_n3_archive_rejects_unknown(tmp_path, monkeypatch):
    records = list(_records())
    monkeypatch.setattr(__name__ + '._records', lambda: records)
    fake = tmp_path / 'unknown.bin'
    fake.write_bytes(b'wrong bytes')
    records[0][1]['bytes'] = fake.stat().st_size
    with pytest.raises(ValueError, match='SHA-256'):
        _system_image(fake, tmp_path / 'system.img')
    assert not (tmp_path / 'system.img').exists()


@pytest.mark.parametrize('version,size', [('0600', 212161280), ('0900', 222053376), ('1000', 222314976)])
def test_n3_standalone_module(tmp_path, monkeypatch, version, size):
    (_, source, module, _), = (r for r in _records() if r[0] == version and r[1].get('standalone'))
    assert source['bytes'] == size
    if version != '0600':
        assert source['sha256'] == module['sha256']
    monkeypatch.setattr(__name__ + '._records', lambda: [(version, source, module, {})])
    package = tmp_path / 'module.cache'
    package.write_bytes(b'wrong bytes')
    source['bytes'] = package.stat().st_size
    with pytest.raises(ValueError, match='archive SHA-256'):
        _system_image(package, tmp_path / 'system.img')


def test_n3_cache_checks_payload_before_zip(tmp_path, monkeypatch):
    data = b'header' + b'PK\x03\x04fake' + bytes(3)
    package = tmp_path / '0600.cache'
    package.write_bytes(data)
    source = dict(standalone=True, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    module = {'payload_sha256': '0' * 64, 'chunks': [{'bytes': 8, 'sha256': '0' * 64}]}
    monkeypatch.setattr(__name__ + '._records', lambda: [('0600', source, module, {})])
    target = tmp_path / 'system.img'
    with pytest.raises(ValueError, match='cache payload SHA-256'):
        _system_image(package, target)
    module['payload_sha256'] = hashlib.sha256(data[6:]).hexdigest()
    with pytest.raises(ValueError, match='ZIP SHA-256'):
        _system_image(package, target)
    module['chunks'][0]['sha256'] = hashlib.sha256(data[6:-3]).hexdigest()
    with pytest.raises(zipfile.BadZipFile):
        _system_image(package, target)
    assert not target.exists()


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
