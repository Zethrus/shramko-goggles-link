"""Conservative model identification for the Goggles 3 modification path.

Pure helpers: no USB, ADB, driver setup, or device I/O. AGPL-3.0-or-later.
"""
import re

import duml

GOGGLES3 = 'DJI Goggles 3'
GOGGLES_N3 = 'DJI Goggles N3'


class UnsupportedDevice(RuntimeError):
    """Identification is insufficient to enable or deploy the Goggles 3 receiver."""


def product_model(product):
    """Recognize explicit product names, dropping DJI's serial-number suffix."""
    name = (product or '').split('-', 1)[0].strip()
    compact = re.sub(r'[ _]', '', name).lower()
    if compact.startswith('dji'):
        compact = compact[3:]
    return {
        'goggles3': GOGGLES3,
        'gogglesn3': GOGGLES_N3,
        'goggles2': 'DJI Goggles 2',
        'gogglesintegra': 'DJI Goggles Integra',
    }.get(compact) or duml.model_name(name)


def require_goggles3(model):
    if model != GOGGLES3:
        raise UnsupportedDevice(
            'Goggles 3 service mode and receiver installation require an explicitly identified '
            'DJI Goggles 3. Detected: %s. Refusing service-mode and install commands for this device. '
            'Stock Goggles N3 video input is not implemented.' % (model or 'unknown model'))


def adb_model(description):
    """Use exact product/model/device fields from `adb devices -l`, never the serial."""
    models = set()
    for field in description.split():
        key, sep, value = field.partition(':')
        if sep and key in ('product', 'model', 'device'):
            # USB product strings have a serial suffix; ADB identity fields do not.
            model = product_model(value) if '-' not in value else None
            if model:
                models.add(model)
    # Conflicting identity fields must not be resolved in favour of Goggles 3.
    return next(iter(models)) if len(models) == 1 else None


def select_adb_goggles3(rows, serial=None):
    """Select one identified Goggles 3 without asking any ADB device to run a shell.

    An existing serial stays pinned. Unrelated phones are ignored, but multiple DJI
    candidates (including offline ones) need explicit disconnection before deployment.
    """
    candidates = [row for row in rows if any(
        marker in row[2].lower() for marker in ('dji', 'goggle', 'e3t', 'zv90'))]
    if len(candidates) > 1:
        raise UnsupportedDevice('Multiple DJI ADB candidates are connected. Connect only the intended '
                                'Goggles 3 before using service mode or deployment.')
    if serial:
        selected = [row for row in rows if row[0] == serial]
    else:
        selected = candidates
    if not selected:
        return None
    if len(selected) != 1:
        raise UnsupportedDevice('Ambiguous ADB device selection; deployment stopped.')
    selected_serial, state, description = selected[0]
    if state != 'device':
        return None
    require_goggles3(adb_model(description))
    return selected_serial
