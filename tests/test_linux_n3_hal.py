"""Offline N3 ELF and function-index checks described in linux/N3_RECEIVER.md."""
import csv
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[1] / 'goggles-mods/dist-n3-video0'
OSAL_SHA256 = '82814a0bcd932f81ed4ad3b5ff54da885af2262bd2b70c31a098c4849bcb7bd4'
DISPLAY_TEST_SHA256 = '7833b2ae45eb4bc92363e1e128144a3d16d6049121034b11027e2fff3dd71e4a'
CAMERA_ENGINE_SHA256 = '51edb17b88189429deb2337874a1fd1d93fb12bf2b9ec2e8d611aa713ff311bb'
FILE_FORMAT_SHA256 = 'cb8d51d648e370006c6d0fc4a18d1cc4dd8369c9fb5eb5969e2e5545cddce88c'
# The 0600 worker entry up to the next exported function, including possible padding.
WORKER_START = 0xc18f0
WORKER_SHA256 = 'd3983b8630767bc55372d3d9434235a044bfc15478e398ac59f222f35a2186cd'
# ELF addresses and sizes for the 0600 display and memory paths.
HAL_FUNCTIONS = {
    'duss_hal_mem_alloc': (0x671d0, 44), 'duss_hal_mem_free': (0x67200, 52),
    'duss_hal_mem_get_fd': (0x67300, 60), 'duss_hal_mem_sync': (0x674a0, 60),
    'duss_hal_mem_share': (0x674e0, 60), 'duss_hal_mem_sync_ext': (0x67580, 68),
    'duss_hal_mem_import': (0x67520, 44), 'duss_hal_mem_import_fd': (0x67550, 44),
    'duss_hal_mem_register_free_cb': (0x67600, 64), 'duss_hal_mem_unregister_free_cb': (0x67640, 52),
    'duss_hal_mem_dma_request_chan': (0x67680, 144), 'duss_hal_mem_dma_submit': (0x67710, 224),
    'duss_hal_mem_dma_issue': (0x678e0, 136),
    'ion_custom_export_share_handle': (0x76390, 176), 'ion_custom_import_share_handle': (0x76440, 176),
    'ion_custom_sync': (0x764f0, 148), 'duss_hal_attach_ion_mem': (0x76b20, 420),
    'duss_hal_attach_disp': (0xbcc60, 348), 'platform_disp_hal_class_get': (0xc8fd0, 740),
    'platform_disp_hal_dev_get': (0xc6db0, 44), 'duss_hal_core_register_device': (0x692c0, 1864),
    'duss_hal_core_unregister_device': (0x69aa0, 416), 'duss_hal_device_close': (0x6a010, 856),
    'duss_hal_display_device_close': (0xbcf70, 136), 'duss_hal_display_close': (0x643e0, 44),
    'display_destroy': (0xc0de0, 324), 'ioctl_disp_close': (0xc9dc0, 224),
    'duss_hal_display_get_feature': (0x64410, 44), 'display_get_feature': (0xc1420, 240),
    'duss_hal_display_port_enable': (0x64740, 52), 'display_port_enable': (0xc2600, 340),
    'ioctl_disp_port_enable': (0xcb430, 324), 'duss_hal_display_release_plane': (0x64840, 48),
    'ioctl_disp_get_feature': (0xc9ea0, 1104),
    'duss_hal_display_get_plane_order': (0x648a0, 48), 'display_get_plane_order': (0xc3c90, 8),
    'duss_hal_display_get_property': (0x65060, 48), 'ioctl_disp_get_property': (0xceca0, 292),
    'duss_hal_display_register_frame_cycle_callback': (0x64900, 48),
    'duss_hal_display_set_frame_cycle': (0x64930, 48),
    'duss_hal_display_register_vsync_callback': (0x64960, 48),
    'duss_hal_display_wait_sync_signal': (0x64990, 48),
    'duss_hal_display_bkg_set': (0x644a0, 48), 'duss_hal_display_set_osd_color': (0x64a30, 48),
    'duss_hal_display_plane_fcolor_set': (0x64d00, 48), 'duss_hal_display_plane_src_set': (0x64d90, 48),
    'duss_hal_display_output_src_set': (0x64e50, 48), 'duss_hal_display_pattern_set': (0x651e0, 48),
    'display_bkg_set': (0xc2ff0, 332), 'display_set_osd_color': (0xc44a0, 276),
    'display_plane_fcolor_set': (0xc50c0, 280), 'display_plane_src_set': (0xc5420, 352),
    'display_output_src_set': (0xc5730, 336), 'display_pattern_set': (0xc89e0, 332),
    'ioctl_disp_vop_set_bkg': (0xcafc0, 316), 'ioctl_disp_set_osd_color': (0xccdd0, 268),
    'ioctl_disp_plane_fcolor_set': (0xcd960, 256), 'ioctl_disp_vop_plane_src_set': (0xcde40, 712),
    'ioctl_disp_vop_output_src_set': (0xce110, 404), 'ioctl_disp_vop_set_pattern': (0xcf1e0, 340),
    # These wrappers exist even though the 0600 class initializer leaves their slots empty.
    'duss_hal_display_enable_plane': (0x64af0, 48),
    'duss_hal_display_epoll_wait': (0x652e0, 48),
    'duss_hal_display_plane_peek_displaying_frame': (0x65310, 48),
    'duss_hal_display_plane_pop_frame': (0x65340, 48),
    'duss_hal_display_dsync_init': (0x65370, 48), 'duss_hal_display_dsync_deinit': (0x653a0, 48),
    'duss_hal_display_pushframe_dsync': (0x653d0, 48),
    'display_open': (0xc1510, 984), 'display_close': (0xc0f30, 1256),
    'display_aquire_plane': (0xc3500, 1012), 'ioctl_disp_vop_aquire_plane': (0xcc5d0, 744),
    'ioctl_disp_vop_open': (0xca2f0, 1568), 'display_timing_detail_get': (0xc4710, 332),
    'display_timing_set': (0xc2360, 332), 'display_timing_set_sync': (0xc6f00, 332),
    'display_set_frame_cycle': (0xc1df0, 908), 'display_register_event_handler': (0xc6440, 860),
    'duss_hal_display_register_event_handler': (0x64a60, 48), 'duss_hal_display_qsync_set': (0x64710, 48),
    'display_metadata_set': (0xc2ea0, 332), 'ioctl_disp_vop_set_metadata': (0xcaec0, 256),
    'display_register_vsync_callback': (0xc40b0, 308), 'display_wait_sync_signal': (0xc41f0, 300),
    'display_push_frame': (0xc3ca0, 300), 'display_release_plane': (0xc3900, 884),
    'display_register_frame_cycle_callback': (0xc3f70, 312),
    'ioctl_disp_vop_get_vsync': (0xcbbe0, 280), 'ioctl_disp_vop_peek_displaying_frame': (0xcbd00, 404),
    'ioctl_disp_vop_close': (0xca910, 280), 'ioctl_disp_vop_push_frame': (0xcbea0, 1352),
    'ioctl_disp_vop_pop_frame': (0xcc3f0, 480), 'ioctl_disp_vop_release_plane': (0xcca00, 732),
}
DISPLAY_CONTROLS = {'duss_hal_display_' + name for name in (
    'enable_plane', 'pattern_set', 'plane_fcolor_set', 'set_osd_color', 'bkg_set', 'plane_src_set', 'output_src_set')}
LIBRARY_HASHES = {
    '0e3e489bbb69cc24662c6ff7b27914985b89f82672f4b093082ed74cfb02c9f4': ('0600', 'hal'),
    '3df35f7d26cfa6db2a18d8db5291bfecd341833c7eb001819ede14aa33b6ef41': ('0900/1000', 'hal'),
    '1ea128023f42ea8d738a6f19ff16b8a45f62258c22a236e68b9374be1c5a0cd6': ('0600/0900/1000', 'vc'),
}
DECODER = 'lib_vc_decoder.so'
DECODER_HASHES = {
    '7145669a93665f681e71498cb173cd139ca5e654ab4d35c56c9486a1e443e4e3': '0600',
    '4fe91f14cc261a39df7ed4ce97b9d3c2c56038baf40924041a60e125038091ab': '0900/1000',
}
INVENTORIES = {
    '0112': 'e7fad5064927666ebe562d59ed1671fda67a970c24ce324d1356a8810d6caa6b',
    '0200': 'e7fad5064927666ebe562d59ed1671fda67a970c24ce324d1356a8810d6caa6b',
    '0300': '47988d13f48cad8ace889beeebf2700df76df44824f664af7e9633988952b139',
    '0400': '8048b19bcc60e555eac0570d564165babce83d73d16204afff029e6c3f46fab6',
    '0500': 'f0b78ef92124b845471ab6b9a1c59056b26efe22b2216fb84b64704bc228139e',
    '0600': '65ddb3086c4b7d6ad10119dff17656ae3cac384ff2aa997ca32e5386cc42e287',
    '0900': '0ad3ff66274aa6d04b59a355f9f5ff5736f4776cb27b3c8c7e3bbf35aa54e9d1',
    '1000': '5915f33f2c0756ad5a4671faba40dc727f75609b0f4959d67fc314e0beb840e5',
}


def _loader():
    source = (DIST / 'src/n3_video0_rx.c').read_text(encoding='utf-8')
    body = source.split('static int load_hal(')[1].split('static int init_pipeline(')[0]
    lookups = re.findall(r'c->sym\.(\w+)\s*=.*must_sym\(h_(\w+), "(\w+)"\)', body)
    assert len(lookups) == 17
    return lookups, set(re.findall(r'!c->sym\.(\w+)', body))


def _text_section(report):
    section = re.search(r'\] \.text\s+PROGBITS\s+(\w+)\s+(\w+)\s+(\w+)', report)
    assert section
    return tuple(int(value, 16) for value in section.groups())


def _elf(path):
    report = subprocess.check_output(
        ['readelf', '-W', '-S', '-d', '-l', '--dyn-syms', '-V', path.resolve()],
        env={**os.environ, 'LC_ALL': 'C'}, text=True)
    assert "Symbol table '.dynsym'" in report
    needed = re.findall(r'\(NEEDED\).*?\[(.*?)\]', report)
    assert len(needed) == report.count('(NEEDED)')
    _, offset, size = _text_section(report)
    code = path.read_bytes()[offset:offset + size]
    assert len(code) == size > 0
    return report, needed, hashlib.sha256(code).hexdigest()


def _exports(report):
    # Exclude imports, local/hidden symbols and non-default symbol versions.
    return set(re.findall(r'\bFUNC +(?:GLOBAL|WEAK) +(?:DEFAULT|PROTECTED) +\d+ +(\w+)(?=@@|\s|$)', report))


def _imports(report):
    # Versioned names remain in the import list and cannot match a bare export name.
    return set(re.findall(r'\bFUNC +(?:GLOBAL|WEAK) +DEFAULT +UND +(\S+)', report))


def _decoder_link(wrapper, needed, decoder=None):
    imports = _imports(wrapper)
    matches = imports & _exports(decoder) if decoder is not None else None
    return DECODER in needed, imports, matches


@pytest.mark.skipif(sys.platform != 'linux' or not shutil.which('readelf') or not shutil.which('cc'),
                    reason='needs Linux, readelf and cc')
def test_n3_decoder_link(tmp_path):
    def build(name, source, *libs):
        path = tmp_path / name
        subprocess.run(['cc', '-shared', '-fPIC', '-nostdlib', '-o', path, '-x', 'c', '-', '-L', tmp_path, *libs],
                       input=source, text=True, check=True)
        return _elf(path)

    decoder, _, _ = build(DECODER, 'int DecInit(void) { return 0; }')
    source = 'extern int DecInit(void); int start(void) { return DecInit(); }'
    wrapper, needed, _ = build('linked.so', source, '-l_vc_decoder')
    assert _decoder_link(wrapper, needed) == (True, {'DecInit'}, None)
    assert _decoder_link(wrapper, needed, decoder) == (True, {'DecInit'}, {'DecInit'})
    shutil.copyfile(tmp_path / DECODER, tmp_path / 'libother.so')
    wrapper, needed, _ = build('other.so', source, '-lother')
    assert needed == ['libother.so']
    assert _decoder_link(wrapper, needed, decoder) == (False, {'DecInit'}, {'DecInit'})
    assert _decoder_link('FUNC GLOBAL DEFAULT UND DecInit@OLD', [DECODER], decoder) == (True, {'DecInit@OLD'}, set())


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
    lookups, _ = _loader()
    assert not any('display_timing' in name or name in (
        'duss_hal_display_release_plane', 'duss_hal_display_close', 'duss_hal_device_close',
        'duss_hal_display_device_close', 'duss_hal_display_port_enable') for _, _, name in lookups)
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


def check_runtime_exports(extract):
    """Compare the receiver's versioned LIBC imports with the two Android providers."""
    receiver, _, _ = _elf(DIST / 'n3_video0_rx')
    imports = re.findall(r'(FUNC|OBJECT) +GLOBAL +DEFAULT +UND +(\w+)@LIBC \((\d+)\)', receiver)
    for name, version, count, digest in [
        ('libc.so', '2', 53, 'a9b8ea8502c77577a449404d5d1849554a6eb5d7082615ef28972076f1f39e45'),
        ('libdl.so', '3', 3, '51077902e744c1de57e6baf5d672b8da15a08e2451ff324356aebe5c934e06cd'),
    ]:
        path = extract(name)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
        report, _, _ = _elf(path)
        exports = set(re.findall(
            r'(FUNC|OBJECT) +(?:GLOBAL|WEAK) +(?:DEFAULT|PROTECTED) +\d+ +(\w+)@@?LIBC(?=\s|$)', report))
        expected = {(kind, symbol) for kind, symbol, v in imports if v == version}
        assert len(expected) == count
        assert expected <= exports, (name, sorted(expected - exports))
        print(name, 'LIBC imports matched', count)


def _check_display_queue(extract, engine, needed):
    """Check the 0600 compositor's display and buffer paths without loading them."""
    def library(name, digest, dependencies):
        path = extract(name)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
        report, linked, _ = _elf(path)
        assert dependencies <= set(linked), name
        return report

    fb = library('libduml_fb.so', 'e25811f5526104b3bb6d0664f66f4a18b2f622bf71d7fe19b5f5024389110657',
                 {'libduml_hal.so'})
    utils = library('libdfb_utils.so', '3a795710ebc20e64af4c185d23f8cff13bad698f45b0eb97368ebf07fc71ceab',
                    {'libduml_fb.so'})
    queue = library('libbufferque.so', '67afaa9659b39b64988a646f3140bf761bf690e1a999159335d6c130ef23c25e',
                    {'libdfb_utils.so'})
    compositor = library('liblw_compositor.so', '0d92b52161a3998c155335022b0d57f0c6366e2a05a28d551a62e7d188379317',
                         {'libdisp_eng.so', 'libbufferque.so', 'libc2d_eng.so', 'libfast2d_utils.so', 'libewbsp_usbeng.so'})
    usb = library('libewbsp_usbeng.so', 'f83d95e3645dc9c9255bb616c999db9a9b3160fc835fcddf06dc54f313b921f1',
                  {'libduml_frwk.so', 'libdfb_utils.so'})
    # The engine implements both directions. The compositor links only the sender.
    push = '_ZN8EwAddons9UsbEngine9pushFrameEP17duss_frame_buffer'
    receive = '_ZN8EwAddons9UsbEngine12receiveFrameEP17duss_frame_buffer'
    assert {push, receive} <= _exports(usb)
    assert {push, receive} & _imports(compositor) == {push}
    assert {'usbpri2_send', 'usbpri2_recv', 'dfb_calc_size', 'duss_hal_mem_sync'} <= _imports(usb)
    assert 'libduml_fb.so' in needed
    assert _imports(engine) & _exports(fb) == {'fb_disp_get_timing'}
    assert {'duss_hal_mem_alloc', 'duss_hal_mem_map', 'duss_hal_mem_unmap', 'duss_hal_mem_free'} <= _imports(fb)
    assert not any(s.startswith('duss_hal_display_') for s in _imports(fb))
    assert {'fb_mem_alloc_with_info', 'fb_mem_free'} <= _imports(utils) & _exports(fb)
    assert _imports(queue) & _exports(utils) == {'dfb_alloc_buffer_alignment', 'dfb_free_buffer'}
    assert '_ZN8EwAddons9BufferQue14getBufferIndexEP17duss_frame_buffer' in _exports(queue)
    imports = _imports(compositor)
    assert {'_ZN8EwAddons13BufferQueUser' + suffix for suffix in (
        '13dequeueBufferEj', '11queueBufferEP17duss_frame_buffer',
        '13acquireBufferEj', '13releaseBufferEP17duss_frame_buffer')} <= imports & _exports(queue)
    assert {'_ZN8EwAddons13DisplayEngine' + suffix for suffix in (
        '12displayFrameEP17duss_frame_buffer', '21displayFrameWithVsyncEP17duss_frame_buffer',
        '16registerCallbackEPFiP25duss_disp_instance_info_taP17duss_frame_bufferPvES5_',
        '12releasePlaneEa', '18closeDisplayEngineEv')} <= imports & _exports(engine)

    wrapper = library('liblw_compositor_wrapper.so', '66534db0bdcb1df248fd7ca87dc10bf94ec0dd71003d49987564e6d3240a9cfc',
                      {'liblw_compositor.so'})
    sender = library('libewbsp_gfx_sender.so', '04d0111a58a2c688f3bd1e8f1213649905c9935f7117ba9cee8d5224492bb755',
                     {'liblw_compositor_wrapper.so'})
    gui = library('libewplatform_unity.so', '26a494388eeed668dffd9ffe5dd2e0d4dec5d0b1cada2f3e00543f104ed75fa5',
                  {'liblw_compositor_wrapper.so', 'libewbsp_gfx_sender.so', 'libmirror_control.so'})
    mirror = library('libmirror_control.so', '0a2d483122648ce2901ef00089619cccbf089bf960236746e98a5b5167e5bea9',
                     {'libdisp_eng.so', 'libbufferque.so', 'libc2d_eng.so'})
    assert _imports(gui) & _exports(mirror) == {
        'mirror_control_upward_import_sender_ref', 'mirror_control_sender_subscribe_msg'}
    assert {'_ZN8EwAddons13DisplayEngine23openDisplayEngineMirrorEv',
            '_ZN8EwAddons13DisplayEngine12displayFrameEP17duss_frame_buffer'} <= _imports(mirror) & _exports(engine)
    assert '_Z31create_compositor_client_senderPv' in _imports(gui) & _exports(sender)
    assert {'compositor_client_create', 'compositor_client_register_callback',
            'compositor_client_destroy', 'compositor_close'} <= _imports(gui) & _exports(wrapper)
    assert 'compositor_client_push_frame' in _imports(sender) & _exports(wrapper)
    assert {'_ZN14DJI_COMPOSITOR16CompositorClient' + suffix for suffix in (
        '10pushBufferEP17duss_frame_buffer', '24registerOnBufferReleasedEPFvPvP17duss_frame_bufferES1_'
    )} <= _imports(wrapper) & _exports(compositor)
    assert {'f2d_rgba8888_to_rgb888_neon', 'f2d_rgba8888_to_bgr565_soft', 'f2d_rgba8888_to_rgb565_soft'} <= imports
    c2d = library('libc2d_eng.so', '982ba2f37e0c40aaf00aa6c58c9d7ce9bcddd08d4a8673ec88ccbbf967e1a502',
                  {'libduml_hal.so'})
    assert '_ZN8EwAddons9C2dEngine11doComposingEP17duss_frame_bufferS2_S2_' in imports & _exports(c2d)
    assert 'duss_hal_2d_draw' in _imports(c2d)


def _check_liveview_timing(extract, sink):
    """The stock live-view sink maps aircraft rates, independently of the PC receiver."""
    assert json.loads(sink['parameter']['url']) == {'config_file': '/etc/display_frame_rate_map.json'}
    rows = json.loads(extract('display_frame_rate_map.json', 'etc').read_bytes())['mapping_relation']
    rates = {row['real_fps']: row['display_timing'] for row in rows if 'real_fps' in row}
    assert len(rates) == 20
    data = extract('libOmxLiveDispSink.so').read_bytes()
    tolerance, = struct.unpack_from('<d', data, 0x89b0)
    assert tolerance == 0.00002
    # Display 0 has eleven 12-byte timing records. parseConfig loads each ID into w22.
    supported = struct.unpack_from('<' + 'I8x' * 11, data, 0xcc5c)
    assert len(set(rates.values())) == len(set(supported)) == 11
    for fps, suffix, address, timing in [(60, '60_0000', 0x156b0, 0x793), (60000 / 1001, '59_9403', 0x156a8, 0x790)]:
        match, = [value for rate, value in rates.items() if abs(rate - fps) <= tolerance]
        assert match == f'DUSS_DISP_RES_1920X1080_{suffix}HZ'
        assert match.encode() + b'\0' in data and timing in supported
        assert struct.unpack_from('<I', data, address - 0x1000) == (0x52800016 | (timing << 5),)
    assert not any(abs(rate - 59.94) <= tolerance for rate in rates)


def _check_liveview_source(extract, modes, configured):
    """Follow the 0600 live-view source separately from the app sharing graph."""
    config = modes['liveview']['workmode_config']
    assert config['app_liveview'] == {'supportable': True, 'implement_in_rec_module': True}
    assert all(config[name]['supportable'] is False for name in ('wifi_share', 'vst', 'virtual_liveview'))
    live = extract('libWorkModeLiveview.so')
    assert 'OMX_Init' in _imports(_elf(live)[0])
    data = live.read_bytes()
    for filename in ('latency_first_lvpipe.json', 'lcdcwb_pipe.json', 'app_liveview_pipe.json'):
        assert f'/system/etc/{filename}\0'.encode() in data

    graph = json.loads(extract('latency_first_lvpipe.json', 'etc').read_bytes())
    nodes = {n['nodeId']: n for n in graph['Nodes']}
    assert len(nodes) == len(graph['Nodes'])
    assert [i for i, n in nodes.items() if n['role'] == 'source'] == [0]
    assert [nodes[i]['name'] for i in (0, 1, 3)] == [
        'OMX.dji.video_reader.wlvdec', 'OMX.dji.video_splitter.yuv', 'OMX.dji.iv_renderer.yuv.liveview']
    assert sorted((e['fromNode'], e['toNode']) for e in graph['Edges']) == [(0, 1), (1, 3), (1, 4), (4, 5)]
    _check_liveview_timing(extract, nodes[3])
    source = json.loads(nodes[0]['parameter']['url'])
    assert (source['usb_vid'], source['usb_pid'], source['usb_interface']) == (0x2ca3, 0x1020, 3)
    assert source['input_fmt'] == 'h265'
    assert 'prot_type' not in source and 'usb_recv_slave' not in source
    assert {'libOmxWlVdecSource.so', 'libOmxSplitter.so', 'libOmxLiveDispSink.so'} <= configured

    reader = extract('libOmxWlVdecSource.so')
    report, needed, _ = _elf(reader)
    assert 'libduml_frwk.so' in needed
    framework = extract('libduml_frwk.so')
    exports = _exports(_elf(framework)[0])
    assert {'duss_wl_create_channel', 'duss_wl_recv_on', 'duss_wl_recv'} <= _imports(report) & exports
    assert {'wl_prot_vdec_create', 'usbpri2_open', 'usbpri2_host_register_device'} <= exports
    # Constructor defaults to USB (0x14). Both USB and libwlm (0x19) dispatch to the decoder.
    assert struct.unpack_from('<I', reader.read_bytes(), 0x88e0) == (0x52800289,)  # mov w9, #0x14
    data = framework.read_bytes()
    dispatch = struct.unpack_from('<27H', data, 0x93bf6)
    assert dispatch[0x14] == dispatch[0x19] == 0
    # wl_prot_vdec_create inverts usb_recv_slave. usbpri2_open branches away from host on zero.
    assert struct.unpack_from('<I', data, 0x1868a8) == (0x5200014c,)  # eor w12, w10, #1
    assert struct.unpack_from('<II', data, 0xd4b78) == (0x39400008, 0x34000688)

    wlm = json.loads(extract('wlm_cfg.json', 'etc').read_bytes())['wl_manager_library']
    media, = (m for m in wlm['modules'].values() if m['module_name'] == 'media_server')
    usb = media['channels'][media['datas']['data0']['link_sdr']['input']]
    assert usb['type'] == 'usbv2' and usb['host'] is True
    assert (usb['vid'], usb['pid'], usb['interface']) == ('2ca3', '1020', 3)
    # The two descriptions differ on the output endpoint. Keep that distinction explicit.
    assert (source['usb_ep_out'], usb['ep_out']) == (4, '3')

    # The other splitter output goes to MDC. It does not feed display node 3.
    assert nodes[5]['name'] == 'OMX.dji.iv_renderer.yuv.mdc_sender' and nodes[5]['role'] == 'sink'
    _check_mdc_graphs(extract, json.loads(nodes[5]['parameter']['url']))
    assert {'libOmxMdcSource.so', 'libOmxMdcSenderSink.so'} <= configured


def _check_mdc_graphs(extract, live_output):
    """Distinguish the recorder and app outputs from the disabled camera display graph."""
    def chain(filename, names):
        graph = json.loads(extract(filename, 'etc').read_bytes())
        nodes = graph['Nodes']
        assert [(n['nodeId'], n['name']) for n in nodes] == list(enumerate(names)), filename
        edges = sorted((e['fromNode'], e['toNode']) for e in graph['Edges'])
        assert edges == [(i, i + 1) for i in range(len(names) - 1)], filename
        return [n['parameter'] for n in nodes]

    recorder = json.loads(extract('recorder_cfg.json', 'etc').read_bytes())
    pipe, = recorder['MediaPipes']
    source = pipe['RecSrc']
    assert source['Name'] == 'video_reader.mdc' and source['DefaultRecvChlID'] == 0
    lcdc, pigeon = source['MdcChannelList']
    assert (lcdc['ChlName'], pigeon['ChlName']) == ('zv900_liveview_lcdc_chn', 'zv900_liveview_pigeon_chn')
    assert pipe['Encoder']['Codec'] == 'h264'
    sink = recorder['RecSink']['RecStreamSink']
    assert sink == {'Name': 'OMX.dji.iv_renderer.avc.mdc_sender', 'IsEnable': True}
    assert live_output == {'device': 'local_mdc', 'channel_id': 1, 'type': 0, 'name': pigeon['ChlName']}
    for channel in (lcdc, pigeon):
        assert (channel['ChlDev'], channel['ChlId'], channel['ChlType']) == ('local_mdc', 1, 0)

    reader = 'OMX.dji.video_reader.mdc'
    app, encoder, output = chain('app_liveview_pipe.json', [reader, 'OMX.dji.video_encoder.avc.vc8000e', sink['Name']])
    wifi, _ = chain('wifi_share_pipe.json', [reader, 'OMX.dji.iv_renderer.yuv.wl_encode'])
    assert json.loads(app['url']) == json.loads(wifi['url']) == dict(live_output, name=lcdc['ChlName'])
    assert app['portDef'][0]['colorFormat'] == 'YUV420SP' and encoder['portDef'][1]['codec'] == 'avc'
    assert json.loads(output['url']) == dict(live_output, name='zv900_app_liveview_chn')
    chain('lcdcwb_pipe.json', ['OMX.dji.video_reader.lcdc', 'OMX.dji.camera_2d.yuv',
                               'OMX.dji.iv_renderer.yuv.mdc_sender'])

    camera, display = chain('vst_left_eye_pipe.json', ['OMX.dji.video_reader.dcfb.mdc',
                                                       'OMX.dji.iv_renderer.yuv.liveview'])
    url = json.loads(camera['url'])
    assert (url['device'], url['name'], url['channel_id']) == ('dev_zv902', 'channel_zv902', 0)
    for node in (camera, display):
        port, = node['portDef']
        assert (port['colorFormat'], port['width'], port['height']) == ('YUV420SP', 1280, 720)


def _check_mdc_interfaces(extract):
    """Check the 0600 local transport, sender cleanup and simulator linkage."""
    client_path = extract('libmdcclient.so')
    client, deps, _ = _elf(client_path)
    server, server_deps, _ = _elf(extract('libmdcserver.so'))
    assert {'libbinder.so', 'libmdcbuffer.so'} <= set(deps) & set(server_deps)
    assert '_ZN7android21defaultServiceManagerEv' in _imports(client) & _imports(server)
    # The client sender listener returns immediately. Server disconnect owns the receiver's map.
    assert struct.unpack_from('<I', client_path.read_bytes(), 0x14fb0 - 0x1000) == (0xd65f03c0,)  # RET
    assert {'_ZN3MDC12BinderSender10disconnectEv', '_ZN3MDC14BinderReceiver10disconnectEv',
            '_ZN3MDC8Receiver10disconnectEv', '_ZN3MDC8Receiver13releaseBufferEm'} <= _exports(server)
    buffers = _imports(_elf(extract('libmdcbuffer.so'))[0])
    assert {'duss_hal_mem_share', 'duss_hal_mem_import', 'duss_hal_mem_free',
            '_ZN7android6Parcel11writeUint64Em', '_ZNK7android6Parcel10readUint64Ev'} <= buffers
    assert not {'duss_hal_mem_import_fd', 'duss_hal_mem_register_free_cb'} & buffers
    provider = _elf(extract('libOmxMdc.so'))[0]
    assert 'mdc_service_start' in _imports(provider) & _exports(server)
    assert 'mdc_service_stop' not in _imports(provider)

    source = extract('libOmxMdcSource.so')
    sender = extract('libOmxMdcSenderSink.so')
    read, write = _imports(_elf(source)[0]), _imports(_elf(sender)[0])
    assert '_ZN3dji18MdcServiceProviderC1Ev' in write & _exports(provider)
    assert {'mdc_service_create_receiver', 'mdc_buffer_retain', 'mdc_receiver_release'} <= read & _exports(client)
    assert {'mdc_service_create_sender', 'mdc_sender_send', 'mdc_sender_release'} <= write & _exports(client)
    assert {'mdc_buffer_release', 'mdc_service_disconnect'} <= read & write & _exports(client)
    source_data, sender_data = source.read_bytes(), sender.read_bytes()
    for codec in ('avc', 'hevc'):
        assert source_data.count(f'video_reader.{codec}.mdc\0'.encode()) == 2

    # Pinned 0600 text segments have a 0x1000 VA to file offset difference.
    log = extract('liblog.so')
    report, _, _ = _elf(log)
    assert '__android_log_assert' in read & write & _exports(report) and 'abort@LIBC' in _imports(report)
    assert struct.unpack_from('<I', log.read_bytes(), 0xaca4 - 0x1000) == (0x94003083,)  # abort in __android_log_assert
    assert struct.unpack_from('<5I', sender_data, 0xd6a4 - 0x1000) == (
        0x5289c400, 0x94003156, 0x1100077b, 0x7100cb7f, 0x54000aa0)  # usleep(20000), increment, compare to 50
    assert struct.unpack_from('<I', sender_data, 0xdc50 - 0x1000) == (0x94002ff8,)  # assert if still pending
    assert struct.unpack_from('<I', source_data, 0x10028 - 0x1000) == (0x94003f92,)  # assert on deInit error

    linker = extract('libMediaSimulatorLinker.so')
    api = _elf(linker)[0]
    assert {'mdc_buffer_create_from_dusssb', 'mdc_service_create_sender', 'mdc_sender_send'} <= (
        _imports(api) & _exports(client))
    data = linker.read_bytes()
    assert data.count(b'simulator_mdc_channel\0') == 1
    for symbol in ('create_simulator_linker', 'start_simulator_linker'):
        assert symbol in _exports(api) and data.count(symbol.encode() + b'\0') == 2
    system, deps, _ = _elf(extract('dji_sys', 'bin'))
    assert 'libMediaSimulatorLinker.so' in deps
    assert _imports(system) & _exports(api) == {'stop_simulator_linker', 'destory_simulator_linker'}
    stub = extract('libWorkModeSimulator.so')
    digest = hashlib.sha256(stub.read_bytes()).hexdigest()
    assert digest == '2278a70ffe5161f9ced09c0efec2b6c5c6a90c844a40ad838590b8ff191e5fc5'
    assert not _exports(_elf(stub)[0])


def _check_rtpts_pipeline(extract, configured):
    """Compare the six archived graph nodes with the stock OMX component list."""
    core = extract('libOmxCore.so')
    data = core.read_bytes()
    assert hashlib.sha256(data).hexdigest() == 'c1616afe03bb90ca2a939d825b049e0ec9b7ef37e205096a77cc9eb05f7592c5'
    assert b'/system/etc/omx_config.json\0' in data and b'/system/etc/omx_comp.txt\0' in data
    assert {'OMX_Init', 'OMX_GetHandle'} <= _exports(_elf(core)[0])
    local = extract('libWorkModeLocalPlayback.so')
    assert hashlib.sha256(local.read_bytes()).hexdigest() == 'ab9444fe32bd45cf417dbc6d58201c09abb6086a6041454092c1edacaa4c03ac'

    graph = json.loads(extract('rtp_player_pipe_aac.json', 'etc').read_bytes())
    nodes = graph['Nodes']
    assert [n['nodeId'] for n in nodes] == list(range(6))
    assert [n['role'] for n in nodes] == ['source', 'codec', 'filter', 'sink', 'codec', 'sink']
    assert nodes[0]['name'] == 'OMX.dji.container_demuxer.rtpts'
    assert set(nodes[0]['parameter']) == {'portDef'}
    assert nodes[3]['parameter']['portDef'] == [{'portIndex': 0, 'height': 1080, 'width': 1920, 'framerate': 30}]
    assert sorted((e['fromNode'], e['fromPort'], e['toNode'], e['toPort']) for e in graph['Edges']) == [
        (0, 0, 1, 0), (0, 1, 4, 0), (1, 1, 2, 0), (2, 1, 3, 0), (4, 1, 5, 0)]

    # A shipped factory can still be absent from the list the core reads at startup.
    providers = ('libOmxRtptsDemuxer.so', 'libOmxVC8000DCodec.so', 'libOmxEagleC2d.so',
                 'libOmxDispSink.so', 'libOmxFFCodec.so', 'libOmxAudioServiceOutput.so')
    assert set(providers) - configured == {'libOmxRtptsDemuxer.so'}
    for node, name in zip(nodes, providers, strict=True):
        path = extract(name)
        assert node['name'].encode() + b'\0' in path.read_bytes(), name
        report, needed, _ = _elf(path)
        assert 'libOmxCore.so' in needed and '_Z19getComponentFactoryv' in _exports(report), name
        if node['role'] == 'source':
            assert 'librtpts_demuxer.so' in needed
            transport, _, _ = _elf(extract('librtpts_demuxer.so'))
            assert {'_ZN3dji12RtptsDemuxer18createRtptsDemuxerEPNS_21IRtptsDemuxerCallbackE',
                    '_ZN3dji12RtptsDemuxer19destroyRtptsDemuxerEPS0_'} <= _imports(report) & _exports(transport)


def _check_video_profiles(extract, config, names, player):
    """Check the AVC and HEVC roles separately from the choice of display sink."""
    video, = (pipe for pipe in config['MediaPipes'] if pipe['MediaType'] == 'Video')
    assert {p['Codec'] for p in video['AllProfiles']} == {'avc', 'hevc'}
    render = video['Render']
    assert render['Name'] == 'iv_renderer.yuv' and render['DefaultChannel'] == 'lcdc0_dsi'
    screen, = (s for s in render['NativeScreenConfig'] if s['Channel'] == render['DefaultChannel'])
    assert (screen['OutWidth'], screen['OutHeight']) == (1920, 1080)
    assert {'libOmxVC8000DCodec.so', 'libOmxDispSink.so', 'libOmxLiveDispSink.so',
            'libOmxPanoVideoSink.so', 'libOmxLcdcWBSource.so'} <= names

    codec = extract('libOmxVC8000DCodec.so')
    data = codec.read_bytes()
    assert hashlib.sha256(data).hexdigest() == '0e4665cbf5f0eecaab26b79bff899ca5a8d767a91504a4392d48bb336543a38d'
    for role in (b'video_decoder.avc', b'video_decoder.hevc'):
        assert role + b'\0' in player and role + b'\0' in data
        assert b'OMX.dji.' + role + b'.vc8000d\0' in data
    assert b'vc8000d\0' in player and b'.overlay\0' in player
    report, needed, _ = _elf(codec)
    assert 'libduml_vcodec.so' in needed
    wrapper, _, _ = _elf(extract('libduml_vcodec.so'))
    assert {'duss_hal_attach_vdec', 'duss_hal_vdec_decstrm', 'duss_hal_vdec_reset',
            'duss_hal_detach_vdec'} <= _imports(report) & _exports(wrapper)


def _check_album(extract):
    """Check the staged clip's name against the 0600 scanner, without opening a card."""
    config = json.loads(extract('media_file2.json', 'etc').read_bytes())
    assert '.MP4' in config['capability']['video']
    assert config['policy']['only_dji_products'] is False and config['policy']['do_file_recover'] is True
    rule, = (r for r in config['rules'] if r['name'] == 'dcf')
    assert (rule['l1_dir_no_lower'], rule['dir_postfix']) == (100, 'MEDIA')
    assert (rule['file_prefix'], rule['file_no_lower']) == ('DJI_', 1)
    plugin, = (p for p in config['plugins'] if p['name'] == 'dcf')
    assert plugin['dl_path'] == '/system/lib64/libmf_fnm_dcf2.so'
    assert plugin['creator'] in _exports(_elf(extract('libmf_fnm_dcf2.so'))[0])
    server = extract('libmedia_file_server.so')
    pattern = rb'^/mnt/media_rw/[^/]+/DCIM/[0-9]{3}MEDIA/DJI_[0-9]{4}_?[0-9]{0,3}\.[A-Za-z0-9]{3,4}$'
    assert pattern + b'\0' in server.read_bytes()
    assert re.fullmatch(pattern, b'/mnt/media_rw/example/DCIM/100MEDIA/DJI_0001.MP4')
    common = _exports(_elf(extract('libmf_fnm_common.so'))[0])
    assert {'mf2_get_scan_policy', 'mf2_get_recover_policy', 'mf2_is_valid_ext', 'mf2_fnm_get_ready_file',
            'media_file_do_parse'} <= _imports(_elf(server)[0]) & common
    assert {'_ZN13Mp4FileParser9parse' + box + 'EP12mf_file_info'
            for box in ('MVHD', 'TKHD', 'MDHD', 'STSZ')} <= common


def _check_stock_player(extract):
    """Pin the inspected 0600 player path without loading any device libraries."""
    service = json.loads(extract('dji_media_service.json', 'etc').read_bytes())
    assert service['modules']['mdc_server']['loadable'] is False
    assert service['modules']['media_file']['loadable'] is True
    _check_album(extract)
    modes = service['modes']
    assert modes['default_workmode'] == 'liveview'
    assert {name for name, mode in modes.items() if name != 'default_workmode' and mode['supportable']} == {
        'liveview', 'local_playback'}
    for name in ('remote_playback', 'simulator', 'dmp', 'uvc_only'):
        assert modes[name]['supportable'] is False
    config = json.loads(extract('player_cfg.json', 'etc').read_bytes())
    assert config['MaxInstances'] == 1 and config['IsVideoOnly'] is False
    assert config['Source']['Name'] == 'OMX.dji.container_demuxer'
    assert any(p['Decoder'] == 'audio_decoder.aac' and not p['Disabled'] for p in config['MediaPipes'])
    components = json.loads(extract('omx_config.json', 'etc').read_bytes())['component']
    names = {c['name'] for c in components}
    assert 'libOmxFFNetDemuxer.so' in names
    # The network demuxer's protocol list does not apply to the stock file readers.
    local, _, _ = _elf(extract('libavformat.so'))
    protocols = set(re.findall(r'\bOBJECT +GLOBAL +DEFAULT +\d+ +ff_(\w+)_protocol\b', local))
    assert protocols == {'djiin2', 'djidio', 'file', 'muxbuffer', 'shineIO'}
    assert not {'socket', 'connect', 'recv', 'recvfrom'} & _imports(local)
    for name, role in [('libOmxFFDemuxer.so', b'container_demuxer'),
                       ('libOmxMultiFileSource.so', b'container_demuxer.multifilesrc'),
                       ('libOmxFileSource.so', b'video_reader.binary')]:
        assert name in names
        source = extract(name)
        assert b'OMX.dji.' + role + b'\0' in source.read_bytes()
        report, needed, _ = _elf(source)
        assert 'libavformat.so' in needed and 'libffmpeg4.so' not in needed
        assert {'av_register_all', 'avformat_open_input', 'avformat_find_stream_info',
                'av_read_frame'} <= _imports(report) & _exports(local)
    assert 'libOmxUvcSink.so' not in names
    # The camera engine is packaged separately from the registered overlay and live sinks.
    assert 'libOmxCamDispEngSink.so' not in names
    camera, needed, _ = _elf(extract('libOmxCamDispEngSink.so'))
    engine, _, _ = _elf(extract('libdcam_media.so'))
    assert 'libdcam_media.so' in needed
    assert {'cam_disp_eng_on_frame', 'cam_disp_eng_stop', 'cam_disp_eng_close'} <= _imports(camera) & _exports(engine)
    assert 'cam_disp_eng_get_frame_stat' in _exports(engine) - _imports(camera)
    uvc = extract('libOmxUvcSink.so')
    assert 'duss_hal_uvc_xfer' in _imports(_elf(uvc)[0])
    assert b'push uvc framebuffer size' in uvc.read_bytes()
    _check_liveview_source(extract, modes, names)
    _check_mdc_interfaces(extract)
    _check_rtpts_pipeline(extract, names)

    ui, needed, _ = _elf(extract('dji_glasses', 'bin'))
    assert {'libapp_util.so', 'libew_gls.so'} <= set(needed)
    assert {'eventSDCardFilePlay', 'gls_player_play_file', 'gls_player_stop',
            'media_service_set_workmode_wrap'} <= _imports(ui)
    app = extract('libapp_util.so')
    manager, needed, _ = _elf(app)
    assert {'gls_player_play_file', 'gls_player_stop', 'gls_player_stop_ack',
            'media_service_set_workmode_wrap', '_ZN14StorageManager16pushStorageStateEv'} <= _exports(manager)
    data = app.read_bytes()
    # pushStorageState at VA 0x19b324 maps status 6 to 1 and clears the inserted flag.
    assert struct.unpack_from('<4I', data, 0x19a324) == (
        0x71001adf, 0x54000061, 0x52800036, 0x3900627f)
    # Release (4) and card loss (11) enter different message handlers.
    dispatch = struct.unpack_from('<17H', data, 0x104ec4)
    assert [0x1ceb3c + 4 * dispatch[i] for i in (4, 11)] == [0x1cec88, 0x1cec50]
    # onHandleRelease can acknowledge true without doRelease. A failed parameter query
    # also reaches the true return in doRelease before the call to player_release.
    assert struct.unpack_from('<II', data, 0x1cc294) == (0x52800020, 0x940457da)
    assert struct.unpack_from('<I', data, 0x1ca904) == (0x14000017,)  # b 0x1cb960
    assert struct.unpack_from('<I', data, 0x1ca960) == (0x52800020,)  # mov w0, #1
    assert struct.unpack_from('<I', data, 0x1caa60) == (0x2a1f03e0,)  # release error returns false
    assert 'libmedia_player_remote.so' in needed
    remote, needed, _ = _elf(extract('libmedia_player_remote.so'))
    assert {'player_reset', 'player_set_data_source', 'player_prepare_async',
            'player_get_parameter', 'player_release'} <= _imports(manager) & _exports(remote)
    assert 'libOmxPlayer.so' in needed
    # Account for the other named consumers in the 0600 system image.
    assert 'player_set_data_source' in _exports(_elf(extract('libmedia_player_local.so'))[0])
    for name in ('libWorkModeDmp.so', 'dji_player_performance_test', 'dji_player_gtest',
                 'dji_plus_media_player_test', 'test_dmp'):
        consumer, deps, _ = _elf(extract(name, 'lib64' if name.endswith('.so') else 'bin'))
        assert 'player_set_data_source' in _imports(consumer) and 'libmedia_player_remote.so' in deps, name
    cpp = '_ZN14DjiMediaPlayer13setDataSourceEPKc'
    assert cpp in _exports(_elf(extract('libDjiMediaPlayer.so'))[0])
    assert cpp in _imports(remote) & _imports(_elf(extract('dji_playerclienttest', 'bin'))[0])

    component = b'OMX.dji.net_demuxer.http\0'
    player = extract('libOmxPlayer.so').read_bytes()
    _check_video_profiles(extract, config, names, player)
    demux = extract('libOmxFFNetDemuxer.so')
    assert component in player and component in demux.read_bytes()
    client, needed, _ = _elf(demux)
    assert 'libffmpeg4.so' in needed
    ffmpeg = extract('libffmpeg4.so')
    assert hashlib.sha256(ffmpeg.read_bytes()).hexdigest() == '9df98eb0031d3ea52ad590d72c976d55f243f701db37c16c4d8885a9fbf6570e'
    provider, _, _ = _elf(ffmpeg)
    assert {'avformat_open_input', 'avformat_find_stream_info', 'av_find_best_stream', 'av_read_frame',
            'av_bsf_get_by_name', 'av_bsf_send_packet', 'av_bsf_receive_packet'} <= _imports(client) & _exports(provider)
    # Exported objects alone do not establish registration in the iterator tables.
    objects = set(re.findall(r'\bOBJECT +GLOBAL +DEFAULT +\d+ +(ff_\w+)', provider))
    assert {'ff_http_protocol', 'ff_mpegts_demuxer', 'ff_h264_mp4toannexb_bsf', 'ff_aac_decoder'} <= objects


def _check_camera_memory(extract):
    """Separate the exported camera fd wrapper from the ordinary frame copy and free paths."""
    camera = extract('libdcam_base.so')
    data = camera.read_bytes()
    assert hashlib.sha256(data).hexdigest() == 'bfd35fde9128133a535727a19bdc6a297ab33026333acc2ab0e552454fadcd75'
    report, needed, _ = _elf(camera)
    assert 'libduml_hal.so' in needed
    assert {'vmem_import_fd_dbg', 'vmem_free_dbg', 'frame_buffer_free_vmem', 'frame_buffer_cp'} <= _exports(report)
    imports = _imports(report)
    assert {'duss_hal_mem_import_fd', 'duss_hal_mem_free', 'duss_hal_mem_map', 'duss_hal_mem_sync'} <= imports
    assert not any(name.startswith('duss_hal_display_') for name in imports)
    assert data.count(b'vmem_import_fd_dbg\0') == 2

    # Direct AArch64 B/BL targets in this pinned .text only. Indirect calls remain possible.
    branches = {}
    for pc in range(0x4d2e0, 0x1b7b80, 4):
        op, = struct.unpack_from('<I', data, pc - 0x1000)
        if op & 0x7c000000 == 0x14000000:
            displacement = op & 0x03ffffff
            if displacement & 0x02000000:
                displacement -= 0x04000000
            branches[pc] = pc + 4 * displacement
    assert 0xc0fd0 not in branches.values()  # vmem_import_fd_dbg
    assert [pc for pc, target in branches.items() if target == 0x1b8e70] == [0xc1000]  # HAL import_fd
    assert (branches[0xc12b4], branches[0xc12bc]) == (0x1b7c80, 0x1b7c90)  # abort, exit
    assert (branches[0x7b1b4], branches[0xbfcbc]) == (0x1b8550, 0x1b8e30)  # vmem_free_dbg, HAL free
    # frame_buffer_cp frees the destination, allocates, maps both, syncs, copies and syncs again.
    assert [branches[pc] for pc in (0x7e1cc, 0x7e2cc, 0x7e3d4, 0x7e4b8, 0x7e660, 0x7e728, 0x7e734)] == [
        0x1b8540, 0x1b8520, 0x1b8580, 0x1b8580, 0x1b85a0, 0x1b7d80, 0x1b85a0]


def check_stock_interfaces(extract, version):
    """Compare stock examples and the task provider without running any of them."""
    osal = extract('libduml_osal.so')
    assert hashlib.sha256(osal.read_bytes()).hexdigest() == OSAL_SHA256
    report, _, _ = _elf(osal)
    assert {'duss_osal_task_create', 'duss_osal_task_join', 'duss_osal_task_free'} <= _exports(report)
    assert re.search(r'FUNC +GLOBAL +DEFAULT +UND +pthread_join@LIBC\b', report)
    display_hash = ('ee5a1471965fc527a43a2dd6500bb9eb497ee6a670160154a118ee170873035c' if version == '0600'
                    else '8bfa943e665f12d5be692b9f013441ff8dd0e1fa3fcb55106c44d0d016c852ab')
    lookups, _ = _loader()
    for name, role, digest, cleanup in [
        ('test_vdec', 'vc', 'd1648730902e4c82ef2c90fdf5cc71b0a139fbe655e79d5e98034ada72b826cf',
         {'device_stop', 'device_close', 'mem_free', 'deinitialize'}),
        ('test_disp', 'hal', display_hash,
         {'display_release_plane', 'display_close', 'mem_unmap', 'mem_free', 'deinitialize'}),
    ]:
        path = extract(name, 'bin')
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
        report, _, _ = _elf(path)
        imports = set(re.findall(r'\bFUNC +GLOBAL +DEFAULT +UND +(duss_hal_\w+)', report))
        expected = {symbol for _, lib, symbol in lookups if lib == role}
        expected.update('duss_hal_' + suffix for suffix in cleanup)
        if version == '0600' and name == 'test_disp':
            expected.add('duss_hal_display_port_enable')
            expected.update(DISPLAY_CONTROLS)
            expected.update({'duss_hal_display_get_feature', 'duss_hal_display_get_plane_order',
                             'duss_hal_display_get_property'})
            expected.update({'duss_hal_display_dsync_init', 'duss_hal_display_dsync_deinit',
                             'duss_hal_display_pushframe_dsync'})
        assert expected <= imports, (name, sorted(expected - imports))

    if version == '0600':
        _check_stock_player(extract)
        util = extract('libduml_util.so')
        data = util.read_bytes()
        assert hashlib.sha256(data).hexdigest() == '8d35ae5f4d8cac4514ace42186e55e7ae56fbd7f69f89ec5b414768acaf6e0e3'
        report, _, _ = _elf(util)
        assert {'duss_log_gen_head', 'duss_log_print'} <= _exports(report)
        assert {'__android_log_write', '__android_log_buf_write'} <= _imports(report)
        assert b'DUSS%02X\0' in data
        # Android log writers index this priority table by DUSS level.
        assert struct.unpack_from('<6I', data, 0x2c348) == (7, 6, 5, 4, 3, 2)
        ion = extract('libion.so')
        assert hashlib.sha256(ion.read_bytes()).hexdigest() == '7c0f6c4548ee5a7929da6998a3c048f84ff3327e249fd8ab829864ba9cc06f00'
        report, _, _ = _elf(ion)
        assert {'ion_alloc', 'ion_free', 'ion_share', 'ion_import', 'ion_sync_fd'} <= _exports(report)
        framework = extract('libduml_frwk.so')
        assert hashlib.sha256(framework.read_bytes()).hexdigest() == 'a905f6be3f66f8d12c7adf1a571098655d5a4b8b0cd2def502254f7a40a78314'
        report, needed, _ = _elf(framework)
        assert 'libduml_hal.so' in needed
        imports = set(re.findall(r'\bFUNC +GLOBAL +DEFAULT +UND +duss_hal_mem_(\w+)', report))
        assert {'register_free_cb', 'import', 'share', 'free'} <= imports
        assert 'unregister_free_cb' not in imports
        assert {'remote_node_release_callback', 'dsh_channel_remote_shmhandle_set_flexed',
                'dsh_channel_remote_shmhandle_set_fixed', 'dsh_channel_remote_shmhandle_clear'} <= _exports(report)
        # The monitor compares handle age with 300001 us (MOV / MOVK into w21).
        code = framework.read_bytes()
        lo, hi = (struct.unpack_from('<I', code, pc - 0x1000)[0] for pc in (0x1ef904, 0x1ef918))
        assert (lo & 0xffe0001f, hi & 0xffe0001f) == (0x52800015, 0x72a00015)
        assert ((lo >> 5) & 0xffff) | (((hi >> 5) & 0xffff) << 16) == 300001
        _check_camera_memory(extract)
        for name, digest in [
            ('libdisp_eng.so', '6eb53a7d3398b901da21fe32c6cd953ccd5ecfb7cb573e140aafcc3baab32370'),
            ('libOmxDispSink.so', 'a8a8764ec428a77ad26a2b9f3d4bf55b287630e947587e0d8e06a111e37cdb7f'),
            ('libOmxLiveDispSink.so', '1e14211719d5ec1af425c915f3403c4233827d9863dbf937d21ecc5aa20837e3'),
            ('libOmxPanoVideoSink.so', '3fac5988e2ce276a14291354abc65948687f68d28117887b0f8050a048e16a06'),
            ('libOmxLcdcWBSource.so', '79f1aa2a3bb08f8459a187cd96b201c36f1db668a6ec65d6332bcd5b57487cb0'),
        ]:
            path = extract(name)
            assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
            report, needed, _ = _elf(path)
            assert 'libduml_hal.so' in needed
            imports = set(re.findall(r'\bFUNC +GLOBAL +DEFAULT +UND +duss_hal_display_(\w+)', report))
            expected = {'register_frame_cycle_callback', 'push_frame', 'wait_sync_signal', 'release_plane', 'close'}
            if name == 'libdisp_eng.so':
                _check_display_queue(extract, report, needed)
                assert 'duss_hal_device_close' in _imports(report)
                assert _imports(report) & DISPLAY_CONTROLS == {'duss_hal_display_output_src_set'}
            elif name == 'libOmxPanoVideoSink.so':
                assert b'OMX.dji.iv_renderer.yuv.panoramic\0' in path.read_bytes()
                expected.add('register_vsync_callback')
            elif name == 'libOmxLcdcWBSource.so':
                assert b'OMX.dji.video_reader.lcdc\0' in path.read_bytes()
            else:
                suffix = b'overlay' if name == 'libOmxDispSink.so' else b'liveview'
                assert b'OMX.dji.iv_renderer.yuv.' + suffix + b'\0' in path.read_bytes()
                if name == 'libOmxDispSink.so':
                    # The overlay can skip the held buffer and still return zero, as can stopVideo.
                    data = path.read_bytes()
                    assert struct.unpack_from('<4I', data, 0xf5e0) == (
                        0x7100115f, 0x7a480120, 0xfa400a84, 0x540004c0)
                    for va in (0x10688, 0xf87c):
                        assert struct.unpack_from('<I', data, va - 0x1000) == (0x2a1f03e0,)  # mov w0, wzr
                else:
                    expected.update({'timing_detail_get', 'timing_set', 'timing_set_sync'})
                expected.add('register_vsync_callback')
                assert _imports(report) & DISPLAY_CONTROLS == {'duss_hal_display_plane_fcolor_set'}
                assert '_ZN3dji11DisplaySink13setFalseColorEP30OMX_CONFIG_VIDEOFALSECOLORTYPE' in _exports(report)
            assert expected <= imports, name
            assert not {'dsync_init', 'dsync_deinit', 'pushframe_dsync'} & imports, name
            undefined = set(re.findall(r'\bUND +(\w+)', report))
            assert not {'duss_hal_mem_register_free_cb', 'duss_hal_mem_unregister_free_cb', 'duss_hal_mem_get_fd',
                        'ion_sync_fd', 'sync_wait', 'sync_merge', 'sync_file_info', 'poll', 'ppoll', 'epoll_wait'} & undefined, name
            assert not any(symbol.startswith('duss_hal_mem_dma_') for symbol in undefined), name


def test_n3_library_elf():
    filename = os.getenv('N3_ELF_FILE')
    decoder = os.getenv('N3_DECODER_FILE')
    if not filename:
        assert not decoder, 'set N3_ELF_FILE to the codec wrapper when supplying N3_DECODER_FILE'
        pytest.skip('set N3_ELF_FILE to an archived HAL or codec library')
    check_library(Path(filename), decoder=Path(decoder) if decoder else None)


def check_library(path, version=None, decoder=None):
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    assert digest in LIBRARY_HASHES, 'unknown N3 library hash'
    firmware, handle = LIBRARY_HASHES[digest]
    assert version is None or version in firmware.split('/'), 'wrong firmware for this library'
    report, needed, text_hash = _elf(path)
    print(firmware, handle, digest, 'DT_NEEDED', needed, '.text SHA-256', text_hash)
    provider = None
    if decoder is not None:
        assert handle == 'vc', 'expected libduml_vcodec.so as the wrapper'
        decoder_hash = hashlib.sha256(decoder.read_bytes()).hexdigest()
        build = DECODER_HASHES.get(decoder_hash)
        assert build and (version is None or version in build.split('/')), 'unknown or mismatched decoder hash'
        provider, provider_needed, provider_text = _elf(decoder)
        print(build, DECODER, decoder_hash, 'DT_NEEDED', provider_needed, '.text SHA-256', provider_text)
    if handle == 'vc':
        direct, imports, matches = _decoder_link(report, needed, provider)
        print(DECODER, 'direct dependency', direct, 'wrapper function imports', sorted(imports))
        assert direct, 'pinned wrapper must list the decoder in DT_NEEDED'
        if matches is not None:
            print('matching unversioned function names', sorted(matches))
            if build == '0600':
                assert len(matches) == 29
                assert 'libion.so' in provider_needed and 'ion_alloc' in _imports(provider)
                # DWLMallocLinear loads the same heap mask as the HAL (mov w3, #0xff04).
                assert struct.unpack_from('<I', decoder.read_bytes(), 0x7f6f0 - 0x1000) == (0x529fe083,)
                assert {'HevcDecInit', 'HevcDecDecode', 'HevcDecNextPicture', 'HevcDecPictureConsumed',
                        'HevcDecGetBufferInfo', 'HevcDecAddBuffer', 'HevcDecRelease'} <= _exports(provider)
                assert {'DecInit', 'DecDecode', 'DecDMVConsumed', 'DecPictureConsumed',
                        'DecSetPictureBuffers', 'DWLMallocLinear'} <= matches
    lookups, required = _loader()
    exports = _exports(report)
    if handle == 'hal':
        assert {'duss_hal_display_close', 'duss_hal_display_release_plane'} <= exports
        assert {'libduml_osal.so', 'libion.so'} <= set(needed)
        if firmware == '0600':
            assert 'libduml_util.so' in needed and 'duss_hal_mem_get_phys_addr' in exports
            # The event task reads HDMI hot-plug state and EDID and invokes the handler at offset 0x11b0.
            assert data.startswith(b'/proc/hdmi_tx/hpd\0', 0x3063d)
            assert data.startswith(b'/proc/hdmi_tx/edid\0', 0x19e44)
            assert struct.unpack_from('<2I', data, 0xc6488 - 0x1000) == (0xf908daa1, 0xf908dea2)  # handler, context
            assert struct.unpack_from('<I', data, 0xc6b04 - 0x1000) == (0xd63f0260,)  # blr x19 on disconnect
            assert struct.unpack_from('<I', data, 0xc6bf4 - 0x1000) == (0xd63f0100,)  # blr x8 on connect
            # SET_MD copies the timecode into the request at 0x2a before ioctl.
            assert struct.unpack_from('<I', data, 0xcaf3c - 0x1000) == (0x3c82a2e0,)  # stur q0, [x23, #0x2a]
            assert struct.unpack_from('<2I', data, 0xcaf44 - 0x1000) == (0x94005de3, 0x34000260)  # ioctl, cbz
            # QSYNC reads slot 0x40 and takes the null-handler path when it is empty.
            assert struct.unpack_from('<2I', data, 0x64718 - 0x1000) == (0xf9402122, 0xb40000a2)
            assert {'duss_hal_display_port_enable', 'display_port_enable', 'ioctl_disp_port_enable'} <= exports
            # The enable bit selects port control 0xc4204430 or 0xc4204431, separate from plane release.
            assert struct.unpack_from('<3I', data, 0xcb4dc - 0x1000) == (0x52888608, 0x7200027f, 0x72b88408)
            assert struct.unpack_from('<I', data, 0xcb4ec - 0x1000) == (0x32000109,)  # orr w9, w8, #1
            assert struct.unpack_from('<I', data, 0xcb4f4 - 0x1000) == (0x1a891101,)  # csel w1, w8, w9, ne
            assert {'ion_alloc', 'ion_import', 'ion_free'} <= _imports(report)
            # The fd import stores the supplied descriptor directly at handle offset 0x3c.
            assert struct.unpack_from('<I', data, 0x78444 - 0x1000) == (0xb9003c15,)  # str w21, [x0, #60]
            assert {'duss_hal_mem_query_heap_status', 'ion_custom_query_heap_status',
                    'duss_hal_query_ion_heap_addr'} <= exports
            assert b'/sys/kernel/debug/ion/heaps/heap_addr\0' in data
            # Default allocation and status paths both load 0xff04 (mov w25 / w19).
            assert struct.unpack_from('<I', data, 0x770a8 - 0x1000) == (0x529fe099,)
            assert struct.unpack_from('<I', data, 0x78870 - 0x1000) == (0x529fe093,)
            # Shared references skip device close. Even after close and unregister the wrapper returns zero.
            assert struct.unpack_from('<I', data, 0xbcfc8 - 0x1000) == (0x350000a8,)  # cbnz w8, 0xbcfdc
            assert struct.unpack_from('<I', data, 0xbcfec - 0x1000) == (0x2a1f03e0,)  # mov w0, wzr
            assert {'duss_log_gen_head', 'duss_log_print'} <= _imports(report)
            for message in (b'D: [%d-%d]: Userspace pushframe: 0x%lx', b'D: [%d-%d]: Userspace popframe: 0x%lx',
                            b'I: [%d-%d]: Recycle frame: 0x%lx', b'I: [%d-%d]: release recycle %d frames'):
                assert b'DISPSRV' + message + b'\n\0' in data
        symbols = re.findall(r'([0-9a-f]+) +(\d+) FUNC +GLOBAL +DEFAULT +\d+ +(\w+)', report)
        functions = {name: (int(addr, 16), int(size)) for addr, size, name in symbols if name in HAL_FUNCTIONS}
        assert functions == HAL_FUNCTIONS
        # Neither index covers this range. Only compare actual bytes from a pinned ELF.
        base, offset, size = _text_section(report)
        end = functions['display_set_frame_cycle'][0]
        assert base <= WORKER_START < end <= base + size and offset + size <= len(data)
        worker = data[offset + WORKER_START - base:offset + end - base]
        worker_hash = hashlib.sha256(worker).hexdigest()
        if firmware == '0600':
            assert worker_hash == WORKER_SHA256
        print(firmware, 'HAL range', hex(WORKER_START), 'to', hex(end), 'exclusive SHA-256', worker_hash,
              'matches 0600 bytes', worker_hash == WORKER_SHA256)
    requested = {name for _, lib, name in lookups if lib == handle}
    assert len(requested) == (14 if handle == 'hal' else 3)
    print('direct exports', sorted(requested & exports))
    print('missing startup names', sorted(name for slot, lib, name in lookups
                                          if lib == handle and slot in required and name not in exports))
    assert requested <= exports, sorted(requested - exports)


def _inventory(version):
    directory = os.getenv('N3_INVENTORY_DIR')
    if not directory:
        pytest.skip('set N3_INVENTORY_DIR to the pinned system inventories')
    data = (Path(directory) / f'n3-{version}.csv').read_bytes()
    assert hashlib.sha256(data).hexdigest() == INVENTORIES[version], version
    return {r['path']: (int(r['size']), r['sha256']) for r in csv.DictReader(io.StringIO(data.decode()))}


def test_n3_library_sources():
    directory = os.getenv('N3_INVENTORY_DIR')
    if not directory or not (Path(directory) / 'n3-1000.csv').exists():
        pytest.skip('set N3_INVENTORY_DIR to all eight N3 inventories')
    files = {v: _inventory(v) for v in INVENTORIES}
    assert all('etc/omx_comp.txt' not in inventory for inventory in files.values())
    for path in ('etc/omx_config.json', 'etc/rtp_player_pipe_aac.json', 'lib64/librtpts_demuxer.so', 'etc/player_cfg.json'):
        assert len({inventory[path] for inventory in files.values()}) == 1, path
    for path in ('lib64/libOmxCore.so', 'lib64/libOmxRtptsDemuxer.so', 'lib64/libOmxVC8000DCodec.so',
                 'etc/latency_first_lvpipe.json', 'lib64/libOmxWlVdecSource.so'):
        assert files['0600'][path] != files['0900'][path] == files['1000'][path], path
    for inventory in files.values():
        assert inventory['lib64/libduml_osal.so'][1] == OSAL_SHA256
        assert inventory['etc/disp_auto_test.json'] == (24684, DISPLAY_TEST_SHA256)
        assert inventory['lib64/libdcam_media.so'][1] == CAMERA_ENGINE_SHA256
        assert inventory['lib64/libavformat.so'][1] == FILE_FORMAT_SHA256
        assert not any(Path(path).name.startswith('libdcam_disp_') for path in inventory)
    for path in ('bin/setup_usb.sh', 'etc/init/init.e3t.usb.rc', 'bin/vold', 'etc/wlm_cfg.json'):
        assert files['0600'][path] == files['0900'][path] == files['1000'][path], path
    for script in ('simulator_test', 'test_workmode_switch', 'test_scale_percent_switch', 'test_wl_codec',
                   'test_djidss_close_user_app', 'player_test_script', 'zv900_timing_switch_test'):
        path = f'bin/{script}.sh'
        assert files['0600'][path] == files['0900'][path] == files['1000'][path], path
    names = {'hal': 'libduml_hal.so', 'vc': 'libduml_vcodec.so'}
    targets = {digest: (versions, names[role]) for digest, (versions, role) in LIBRARY_HASHES.items()}
    targets.update({digest: (versions, DECODER) for digest, versions in DECODER_HASHES.items()})
    for digest, (versions, library) in targets.items():
        records = {v: rows['lib64/' + library] for v, rows in files.items()}
        assert {v for v, (_, h) in records.items() if h == digest} == set(versions.split('/')), library
        assert records['0900'] == records['1000']
    followup = DIST.parents[1] / 'docs/research/n3/n3-stock-followup-evidence.json'
    selected = json.loads(followup.read_text(encoding='utf-8'))['versions']['1000']['selected_files']
    assert len(selected) == 16
    for row in selected:
        assert files['1000'][row['path'].removeprefix('/system/')] == (row['bytes'], row['sha256'])


def test_n3_video_inventories():
    old, new = _inventory('0600'), _inventory('0900')
    for version, files in [('0600', old), ('0900', new)]:
        assert version in DECODER_HASHES[files['lib64/' + DECODER][1]].split('/')
        assert {'bin/vsi_h264_testdec', 'bin/vsi_jpeg_testdec'} <= files.keys()
    modules = {p for p in old if p.endswith('.ko')}
    assert len(modules) == 54 and modules == {p for p in new if p.endswith('.ko')}
    assert all(old[p][1] != new[p][1] for p in modules)
    assert sum(old[p][0] == new[p][0] for p in modules) == 52
    for path in ('bin/test_vdec', 'lib64/libion.so', 'lib64/libduml_vcodec.so', 'lib64/libdcam_base.so',
                 'lib64/libbufferque.so', 'lib64/libdfb_utils.so', 'lib64/libewbsp_usbeng.so',
                 'lib64/libmirror_control.so', 'lib64/libWorkModeUvcOnly.so'):
        assert old[path] == new[path]
    for path in ('etc/init/init.e3t.rc', 'bin/product_config.sh', 'etc/init/dji_glasses.rc',
                 'bin/dji_crashdump.sh', 'bin/start_dji_system_k2.sh', 'bin/ramdisk_k2.img', 'xbin/dji_update_engine'):
        assert old[path] == new[path]
    for path in ('bin/start_dji_system.sh', 'bin/dji_glasses', 'bin/Image_k2'):
        assert old[path][1] != new[path][1]
    for path, before, after in [('bin/test_disp', 531200, 531200), ('lib/modules/vc_decoder.ko', 516144, 516144),
                                ('lib64/lib_vc_decoder.so', 554048, 554208), ('lib64/libdisp_eng.so', 25704, 25824),
                                ('lib64/libduml_fb.so', 46888, 46888), ('lib64/liblw_compositor.so', 93376, 93376),
                                ('lib64/libmdcbuffer.so', 156080, 156064), ('lib64/libduml_frwk.so', 2566752, 2570512),
                                ('lib64/libmdcclient.so', 136344, 136352), ('lib64/libmdcserver.so', 203560, 203560),
                                ('lib64/libOmxDispSink.so', 101024, 101024),
                                ('lib64/libOmxCamDispEngSink.so', 198384, 198376),
                                ('lib64/libOmxLiveDispSink.so', 178240, 224304),
                                ('etc/display_frame_rate_map.json', 2158, 5122)]:
        assert (old[path][0], new[path][0]) == (before, after) and old[path][1] != new[path][1]


def _check_candidates(rows, data):
    def overlap(source, target):
        short = {n for n, _, _ in rows[source]} - {n for n, s, _ in rows[source] if s not in (1, 16)}
        return short & {n for n, s, _ in rows[target] if s > 16}

    # Controls from the archived 0600 player manifest. A declared dependency can have zero overlaps.
    demuxer = 'libOmxFFNetDemuxer.so'
    assert {'avformat_open_input', 'avformat_find_stream_info', 'av_read_frame'} <= overlap(demuxer, 'libffmpeg4.so')
    for player in (demuxer, 'libOmxPlayer.so', 'libDjiMediaPlayerServer.so'):
        assert not overlap(player, 'libduml_hal.so')

    candidates = overlap('libduml_vcodec.so', DECODER)
    assert len(candidates) == 28
    assert sum(s == 16 and n in candidates for n, s, _ in rows['libduml_vcodec.so']) == 18
    # Check competing names in every binary, including stock test executables.
    providers = {n: set() for n in candidates}
    memory_stubs = set()
    display_stubs = set()
    usb_receivers = []
    frame_clients = {f'duss_hal_display_{op}': set() for op in (
        'push_frame', 'register_frame_cycle_callback', 'release_plane')}
    binaries = set()
    with gzip.open(io.BytesIO(data), 'rt', encoding='utf-8') as stream:
        reader = csv.reader(stream)
        next(reader)
        for binary, _, _, size, _, name in reader:
            binaries.add(binary)
            if name == 'vmem_import_fd_dbg':
                assert (binary, size) == ('libdcam_base.so', '756')
            if name == 'receiveFrame':
                usb_receivers.append((binary, int(size)))
            if name in DISPLAY_CONTROLS and int(size) == 16:
                display_stubs.add((binary, name))
            if name in frame_clients and int(size) == 16 and binary != 'libduml_hal.so':
                frame_clients[name].add(binary)
            if int(size) == 16 and name in ('duss_hal_mem_register_free_cb', 'duss_hal_mem_unregister_free_cb',
                                            'duss_hal_mem_import_fd', 'duss_hal_mem_get_fd',
                                            'duss_hal_mem_dma_request_chan', 'ion_sync_fd'):
                memory_stubs.add((binary, name))
            if name in providers and int(size) > 16:
                providers[name].add(binary)
    assert len(binaries) == 587
    assert usb_receivers == [('libewbsp_usbeng.so', 232)]
    for name, clients in frame_clients.items():
        assert clients == {'test_disp', 'libdisp_eng.so', 'libOmxDispSink.so', 'libOmxLiveDispSink.so',
                           'libOmxPanoVideoSink.so', 'libOmxLcdcWBSource.so'}, name
    assert display_stubs == {('test_disp', name) for name in DISPLAY_CONTROLS} | {
        ('libdisp_eng.so', 'duss_hal_display_output_src_set'),
        ('libOmxDispSink.so', 'duss_hal_display_plane_fcolor_set'),
        ('libOmxLiveDispSink.so', 'duss_hal_display_plane_fcolor_set'),
    }
    assert memory_stubs == {
        ('libdcam_base.so', 'duss_hal_mem_import_fd'),
        ('libduml_frwk.so', 'duss_hal_mem_register_free_cb'),
        ('lib_hal_dji_gdc.so', 'duss_hal_mem_get_fd'), ('test_hal_mem', 'duss_hal_mem_get_fd'),
        ('libOmxFFmuxer.so', 'duss_hal_mem_dma_request_chan'), ('libOmxLastDurRemux.so', 'duss_hal_mem_dma_request_chan'),
        ('libwlm_liveview.so', 'duss_hal_mem_dma_request_chan'),
    }
    assert set.union(*providers.values()) == {DECODER, 'vsi_h264_testdec', 'vsi_jpeg_testdec'}
    assert {n for n, sources in providers.items() if sources == {DECODER}} == {
        'DecEndOfStreamWithMode', 'DecFlush', 'VCDecDumlRegisterLogCallback'}
    print('Candidate decoder names', sorted(candidates))


def _check_decoder_init(old, new):
    # Pair by indexed order only after verifying the names, including duplicates.
    for binary, count, unchanged in [(DECODER, 598, 348), ('vsi_h264_testdec', 514, 270),
                                     ('vsi_jpeg_testdec', 132, 132)]:
        before, after = sorted(old[binary]), sorted(new[binary])
        assert len(before) == count and [r[1] for r in before] == [r[1] for r in after]
        pairs = list(zip(before, after))
        assert sum(a[2:] == b[2:] for a, b in pairs) == unchanged
        if binary == DECODER:
            assert Counter((b[0] - a[0], a[2:] == b[2:]) for a, b in pairs) == {
                (80, True): 154, (80, False): 116, (160, True): 194, (160, False): 134}
        for name, size, same in [('DWLInit', 1644, False), ('DWLMallocLinear', 668, False),
                                 ('DWLFreeLinear', 72, True), ('DWLRelease', 820, False),
                                 ('DecInit', 1460, False), ('DecRelease', 252, True),
                                 ('H264DecInit', 1640, False), ('H264DecGetBufferInfo', 364, False),
                                 ('H264DecAddBuffer', 1720, False), ('H264DecNextPicture', 472, True),
                                 ('HevcDecInit', 1256, False), ('HevcDecDecode', 5004, False),
                                 ('HevcDecGetBufferInfo', 408, False), ('HevcDecAddBuffer', 2060, False),
                                 ('HevcDecNextPicture', 192, True), ('HevcDecPictureConsumed', 296, False),
                                 ('HevcDecRelease', 556, True)]:
            if binary == 'vsi_jpeg_testdec' and not name.startswith('DWL'):
                continue
            (a, b), = [(a, b) for a, b in pairs if a[1] == name]
            assert a[2] == b[2] == size, (binary, name)
            assert (a[3] == b[3]) == (same or binary == 'vsi_jpeg_testdec'), (binary, name)
            print(binary, name, size, 'position change', b[0] - a[0], 'same hash', a[3] == b[3])


def test_n3_hal_function_indexes():
    directory = os.getenv('N3_FUNCTION_INDEX_DIR')
    if not directory:
        pytest.skip('set N3_FUNCTION_INDEX_DIR to the two pinned OpenDJI CSV archives')

    shutdown = {'test_disp': 1382, 'libduml_osal.so': 375, 'libduml_hal.so': 2119, 'libduml_fb.so': 85}

    def read_index(filename, digest):
        data = (Path(directory) / filename).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, filename
        rows = {name: Counter() for name in ('libduml_hal.so', 'libduml_vcodec.so', 'libOmxFFNetDemuxer.so',
                                             'libOmxPanoVideoSink.so', 'libOmxLcdcWBSource.so',
                                             'libOmxCamDispEngSink.so', 'libdcam_media.so',
                                             'libOmxFFDemuxer.so', 'libOmxMultiFileSource.so',
                                             'libOmxFileSource.so', 'libavformat.so',
                                             'libOmxDispSink.so', 'libOmxLiveDispSink.so', 'libOmxVC8000DCodec.so',
                                             'libOmxCore.so', 'libOmxRtptsDemuxer.so', 'libOmxSplitter.so',
                                             'libOmxDuss.so', 'libOmxWlVdecSource.so',
                                             'libewbsp_usbeng.so', 'libmirror_control.so', 'libOmxUvcSink.so',
                                             'librtpts_demuxer.so', 'libWorkModeLocalPlayback.so',
                                             'libOmxPlayer.so', 'libDjiMediaPlayerServer.so', 'libc.so',
                                             'libmdcbuffer.so', 'libmdcclient.so', 'libmdcserver.so', 'libduml_frwk.so',
                                             'libdl.so', 'linker64', 'test_disp', 'test_vdec', 'libion.so',
                                             'libduml_fb.so', 'liblw_compositor.so', 'libdfb_utils.so', 'libbufferque.so',
                                             DECODER, 'libdisp_eng.so', 'libffmpeg4.so', 'libdcam_base.so')}
        large = {name: [] for name in (DECODER, 'vsi_h264_testdec', 'vsi_jpeg_testdec')}
        located = {library: {} for library in shutdown}
        functions = {}
        with gzip.open(io.BytesIO(data), 'rt', encoding='utf-8') as stream:
            reader = csv.reader(stream)
            assert next(reader) == ['binary', 'addr', 'addr_hex', 'size', 'hash', 'name']
            for library, address, address_hex, size, signature, name in reader:
                if library in located:
                    assert int(address) == int(address_hex, 16) and re.fullmatch('[0-9a-f]{16}', signature)
                    va = int(address) - 0x100000
                    assert va not in located[library], (library, hex(va))
                    located[library][va] = name, int(size), signature
                if library == 'libduml_hal.so' and name in HAL_FUNCTIONS and int(size) not in (1, 16):
                    # Exclude import records but keep the 8-byte display_get_plane_order implementation.
                    functions[name] = int(address) - 0x100000, int(size)
                if library in large and int(size) > 16:
                    large[library].append((int(address), name, int(size), signature))
                if library.endswith('.ko') and library not in rows:
                    rows[library] = Counter()
                if library in rows:
                    rows[library][name, int(size), signature] += 1
        assert functions == HAL_FUNCTIONS
        _check_candidates(rows, data)
        return rows, large, located

    old, earlier, before_va = read_index('fw-0600.csv.gz',
                                         'd6e8bb951e0d3e0c96581a465e14295cffbc15f590c1167876e415ead60dd376')
    new, later, after_va = read_index('zv300-0900.csv.gz',
                                      '3c2927d26e92239da7e1f935799adeb3c11375d01df6325b8444ddb83f44af61')
    # Match addresses too. Two disp_auto_test entries and many run methods share names.
    for library, count in shutdown.items():
        assert len(before_va[library]) == count and before_va[library] == after_va[library], library
    assert sum(size > 16 for entries in before_va.values() for _, size, _ in entries.values()) == 1804
    app = before_va['test_disp']
    for va, name in [(0x2d8d0, 'disp_plane_stop_pushing_frames'), (0x2de90, 'disp_disable_port_by_cmd'),
                     (0x2df60, 'disp_close_vop_by_cmd'), (0x2dfb0, 'disp_auto_test'),
                     (0x43d30, 'run'), (0x4f030, 'disp_auto_test')]:
        assert app[va][0] == name, hex(va)
    assert before_va['libduml_osal.so'][0x14ce0][:2] == ('duss_osal_timer_destroy', 504)
    # No indexed function even partially overlaps the 0600 frame-return worker.
    end = HAL_FUNCTIONS['display_set_frame_cycle'][0]
    assert all(va + size <= WORKER_START or va >= end
               for va, (_, size, _) in before_va['libduml_hal.so'].items())
    print(sum(shutdown.values()), 'matching indexed locations. HAL frame-return worker unindexed.')
    _check_decoder_init(earlier, later)
    modules = {k for k in old if k.endswith('.ko')}
    assert len(modules) == 54 and modules == {k for k in new if k.endswith('.ko')}
    assert {k for k in modules if old[k] != new[k]} == {'hdmi_lt9611.ko', 'kheaders.ko'}
    bridge = 'hdmi_lt9611.ko'
    common = old[bridge] & new[bridge]
    assert common.total() == 80
    assert {'lt9611_lcdc_cb_register', 'lt9611_irq_thread_handler', 'lt9611_handle_hpd_event'} <= {
        name for name, _, _ in common}
    for index in (old, new):
        assert [name for name, _, _ in (index[bridge] - common).elements()] == ['lt9611_bind']
    for library, count in [('linker64', 2780), ('libc.so', 2791), ('libdl.so', 57), ('libion.so', 34),
                           ('libOmxCore.so', 772), ('libOmxRtptsDemuxer.so', 129), ('libdcam_base.so', 1935),
                           ('libOmxCamDispEngSink.so', 578), ('libdcam_media.so', 112),
                           ('libOmxFFDemuxer.so', 313), ('libOmxMultiFileSource.so', 251),
                           ('libOmxFileSource.so', 251), ('libavformat.so', 1174),
                           ('libewbsp_usbeng.so', 61), ('libmirror_control.so', 128),
                           ('librtpts_demuxer.so', 443), ('libWorkModeLocalPlayback.so', 27),
                           ('libduml_fb.so', 85), ('liblw_compositor.so', 476), ('libdfb_utils.so', 77), ('libbufferque.so', 90),
                           ('vc_decoder.ko', 118), ('test_vdec', 160), ('test_disp', 1382)]:
        assert sum(old[library].values()) == count and old[library] == new[library]
    uvc = 'libOmxUvcSink.so'
    common = old[uvc] & new[uvc]
    assert common.total() == 136
    for index in (old, new):
        assert [(n, s) for n, s, _ in (index[uvc] - common).elements()] == [('getComponentFactory', 168)]
    symbols, required = _loader()
    for index in (old, new):
        display = {name for name, _, _ in index['test_disp']}
        decoder = {name for name, _, _ in index['test_vdec']}
        assert {name for _, lib, name in symbols if lib == 'hal'} <= display
        assert {name for _, lib, name in symbols if lib == 'vc'} <= decoder
        assert len({name for _, _, name in symbols} & decoder) == 10
        assert {'duss_hal_attach_ion_mem', 'duss_hal_mem_alloc', 'duss_hal_mem_map'} <= decoder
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

    # Same row counts can hide changes.
    for library, count, matches in [('libDjiMediaPlayerServer.so', 532, 532),
                                    ('libmdcbuffer.so', 583, 280), ('libduml_frwk.so', 3826, 1842),
                                    ('libmdcclient.so', 644, 516), ('libmdcserver.so', 999, 579),
                                    ('libOmxVC8000DCodec.so', 495, 194),
                                    ('libOmxFFNetDemuxer.so', 373, 370), ('libOmxPlayer.so', 1122, 388)]:
        assert sum(old[library].values()) == sum(new[library].values()) == count
        assert sum((old[library] & new[library]).values()) == matches

    # Match by name and size to distinguish overloads and exclude Binder thunks.
    for library, same, methods in [
        ('libmdcserver.so', True, [('binderDied', 308), ('binderDied', 356), ('disconnect', 224), ('releaseBuffer', 120)]),
        ('libmdcbuffer.so', False, [('IonBuffer', 348), ('~IonBuffer', 268)]),
        ('libduml_frwk.so', False, [('remote_node_release_callback', 248), ('dsh_channel_remote_shmhandle_add', 1056),
                                    ('dsh_channel_remote_shmhandle_clear', 668)]),
    ]:
        for method, size in methods:
            (a,), (b,) = [[h for n, s, h in index[library].elements() if (n, s) == (method, size)]
                          for index in (old, new)]
            assert (a == b) == same, (library, method, size)

    for library, before, after, matches in [('libdisp_eng.so', 93, 95, 41), ('lib_vc_decoder.so', 1212, 1212, 446),
                                             ('libOmxDispSink.so', 424, 424, 423),
                                             ('libOmxLiveDispSink.so', 614, 714, 245)]:
        assert sum(old[library].values()) == before and sum(new[library].values()) == after
        assert sum((old[library] & new[library]).values()) == matches

    for library, count in [('libOmxPanoVideoSink.so', 413), ('libOmxLcdcWBSource.so', 188)]:
        assert sum(old[library].values()) == sum(new[library].values()) == count
        for a, b in ((old, new), (new, old)):
            changed, = (a[library] - b[library]).elements()
            assert changed[0] == 'getComponentFactory'

    # Compare the stock paths separately from the direct HAL receiver.
    for index, open_size, close_size, destructor_size in [(old, 2464, 300, 36), (new, 2484, 316, 48)]:
        methods = {(n, s) for n, s, _ in index['libdisp_eng.so'] if s > 16}
        assert {('openDisplayEngine', open_size), ('closeDisplayEngine', close_size),
                ('~DisplayEngine', destructor_size)} <= methods
    sink = 'libOmxLiveDispSink.so'
    for method, before, after in [('DisplaySink', 1072, 1704), ('commandHandler', 624, 724),
                                  ('init', 2884, 2912), ('parseConfig', 4288, 5468),
                                  ('processBuffer', 1648, 44), ('deinit', 1036, 1048),
                                  ('getLvmtAndUpdateFrameId', 2844, None), ('displayVsyncCtrl', None, 3244),
                                  ('returnDisplayBuffer', None, 208)]:
        for index, size in ((old, before), (new, after)):
            found = [s for n, s, _ in index[sink].elements() if n == method and s > 16]
            assert found == ([] if size is None else [size]), method

    # Common OMX state checks do not imply matching renderer or decoder behavior.
    lifecycle = {'returnLastHoldBuffer', 'frameReturnCallback', 'processBuffer', 'deinit'}
    for library, methods, same in [
        ('libOmxCore.so', ('canTransitionToIdle', 'canTransitionToLoaded', 'tunnelCompatibleCheck', 'flushPort'), True),
        ('libOmxCore.so', ('getStride', 'getFrameSize', 'getBufferHeader', 'returnBuffer', 'fillWlMetaData'), True),
        ('libOmxCore.so', ('fillThisBuffer', 'run', 'bufferHandler', 'pushBuffer', 'dumpPortInfo'), True),
        ('libOmxCore.so', ('notifyEmptyBufferDone', 'notifyFillBufferDone', 'getConfig'), True),
        ('libOmxCore.so', ('OMXUseBuffer', 'OMXAllocateBuffer', 'setCallbacks', 'portFlush', 'popAndReturnBuffer'), True),
        ('libOmxSplitter.so', ('processBuffer',), True),
        ('libOmxDuss.so', ('initFrameBuffer', 'getDussMemoryHandle'), False),
        ('libduml_hal.so', ('duss_hal_mem_map', 'duss_hal_mem_sync', 'ion_custom_sync', 'duss_hal_attach_ion_mem'), True),
        ('libOmxWlVdecSource.so', ('frameBufferFullDeal',), False),
        ('libOmxDispSink.so', lifecycle | {'stopVideo'}, True),
        (sink, lifecycle | {'_returnLastHoldBuffer', 'DisplaySink', 'commandHandler', 'getParameter', 'setParameter'},
         False),
        ('libOmxVC8000DCodec.so', ('VC8000DVideoDec', 'commandHandler', 'stop'), False),
        ('libOmxVC8000DCodec.so', ('frameBufferFullProcess', 'handleOutPortSettingChange'), False),
        ('libOmxVC8000DCodec.so', ('processBuffer', 'getConfig', 'flush'), False),
    ]:
        for method in methods:
            a, b = [[(s, h) for n, s, h in index[library].elements() if n == method and s > 16]
                    for index in (old, new)]
            assert len(a) == len(b) == 1 and (a == b) == same, (library, method)

    def sizes(index):
        return Counter((name, size) for name, size, _ in index['lib_vc_decoder.so'].elements())

    before, after = sizes(old), sizes(new)
    assert before - after == {('h264bsdCheckGapsInFrameNum', 1340): 1}
    assert after - before == {('h264bsdCheckGapsInFrameNum', 1416): 1}
    # Short records in the wrapper suggest possible imports. Only ELF metadata can verify them.
    for name, same in [('DecDecode', True), ('DecPictureConsumed', True), ('DecSetPictureBuffers', True),
                       ('DecInit', False), ('DWLMallocLinear', False)]:
        short = {s for n, s, _ in old['libduml_vcodec.so'] if n == name}
        assert short and short <= {1, 16}
        records = [Counter((s, h) for n, s, h in index['lib_vc_decoder.so'].elements() if n == name and s > 16)
                   for index in (old, new)]
        assert all(records) and (records[0] == records[1]) == same
