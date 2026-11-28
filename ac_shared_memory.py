"""Read local Assetto Corsa telemetry from its Windows shared-memory pages."""
import ctypes
import math
import mmap


MAX_CARS = 60
MAX_LAPS = 5000


class Graphics(ctypes.Structure):
    _pack_ = 4
    _fields_ = [
        ('packet_id', ctypes.c_int),
        ('status', ctypes.c_int),
        ('session', ctypes.c_int),
        ('current_time', ctypes.c_wchar * 15),
        ('last_time', ctypes.c_wchar * 15),
        ('best_time', ctypes.c_wchar * 15),
        ('split', ctypes.c_wchar * 15),
        ('completed_laps', ctypes.c_int),
        ('position', ctypes.c_int),
        ('current_time_ms', ctypes.c_int),
        ('last_time_ms', ctypes.c_int),
        ('best_time_ms', ctypes.c_int),
        ('session_time_left', ctypes.c_float),
        ('distance_traveled', ctypes.c_float),
        ('is_in_pit', ctypes.c_int),
        ('current_sector', ctypes.c_int),
        ('last_sector_time', ctypes.c_int),
        ('number_of_laps', ctypes.c_int),
        ('tyre_compound', ctypes.c_wchar * 33),
        ('replay_time_multiplier', ctypes.c_float),
        ('normalized_car_position', ctypes.c_float),
        ('active_cars', ctypes.c_int),
        ('car_coordinates', (ctypes.c_float * 3) * 60),
        ('car_id', ctypes.c_int),
        ('player_car_id', ctypes.c_int),
        ('penalty_time', ctypes.c_float),
        ('flag', ctypes.c_int),
        ('penalty', ctypes.c_int),
        ('ideal_line_on', ctypes.c_int),
        ('is_in_pit_lane', ctypes.c_int),
        ('surface_grip', ctypes.c_float),
    ]


class Static(ctypes.Structure):
    _pack_ = 4
    _fields_ = [
        ('shared_memory_version', ctypes.c_wchar * 15),
        ('ac_version', ctypes.c_wchar * 15),
        ('number_of_sessions', ctypes.c_int),
        ('num_cars', ctypes.c_int),
        ('car_model', ctypes.c_wchar * 33),
        ('track', ctypes.c_wchar * 33),
        ('player_name', ctypes.c_wchar * 33),
        ('player_surname', ctypes.c_wchar * 33),
        ('player_nick', ctypes.c_wchar * 33),
        ('sector_count', ctypes.c_int),
        ('max_torque', ctypes.c_float),
        ('max_power', ctypes.c_float),
        ('max_rpm', ctypes.c_int),
        ('max_fuel', ctypes.c_float),
        ('suspension_max_travel', ctypes.c_float * 4),
        ('tyre_radius', ctypes.c_float * 4),
        ('max_turbo_boost', ctypes.c_float),
        ('deprecated_1', ctypes.c_float),
        ('deprecated_2', ctypes.c_float),
        ('penalties_enabled', ctypes.c_int),
        ('aid_fuel_rate', ctypes.c_float),
        ('aid_tire_rate', ctypes.c_float),
        ('aid_mechanical_damage', ctypes.c_float),
        ('aid_allow_tyre_blankets', ctypes.c_int),
        ('aid_stability', ctypes.c_float),
        ('aid_auto_clutch', ctypes.c_int),
        ('aid_auto_blip', ctypes.c_int),
        ('has_drs', ctypes.c_int),
        ('has_ers', ctypes.c_int),
        ('has_kers', ctypes.c_int),
        ('kers_max_j', ctypes.c_float),
        ('engine_brake_settings_count', ctypes.c_int),
        ('ers_power_controller_count', ctypes.c_int),
        ('track_spline_length', ctypes.c_float),
        ('track_configuration', ctypes.c_wchar * 33),
    ]


def _read_page(name, page_type):
    try:
        with mmap.mmap(-1, ctypes.sizeof(page_type), tagname='Local\\acpmf_' + name,
                       access=mmap.ACCESS_READ) as page:
            return page_type.from_buffer_copy(page[:ctypes.sizeof(page_type)])
    except (OSError, ValueError):
        return None


def read():
    """Return the current local player's session and pit-lane telemetry, or None."""
    graphics = _read_page('graphics', Graphics)
    static = _read_page('static', Static)
    if graphics is None or static is None:
        return None
    if graphics.status not in (1, 2):
        return None
    track = static.track.strip('\x00 ')
    car_model = static.car_model.strip('\x00 ')
    if not track or not car_model:
        return None

    car_ids = (graphics.player_car_id, graphics.car_id)
    player_car_id = next((car_id for car_id in car_ids if 0 <= car_id < MAX_CARS), None)
    if player_car_id is None:
        return None

    active_cars = static.num_cars
    if not 1 <= active_cars <= MAX_CARS:
        active_cars = graphics.active_cars
    if not 1 <= active_cars <= MAX_CARS:
        active_cars = 1

    session_time_left = graphics.session_time_left
    if not math.isfinite(session_time_left) or session_time_left < 0:
        session_time_left = 0.0
    total_laps = graphics.number_of_laps
    if not 0 <= total_laps <= MAX_LAPS:
        total_laps = 0
    completed_laps = graphics.completed_laps
    max_completed_laps = min(MAX_LAPS, total_laps + 1 if total_laps else MAX_LAPS)
    if not 0 <= completed_laps <= max_completed_laps:
        completed_laps = 0

    return {
        'status': graphics.status,
        'packet_id': graphics.packet_id,
        'session': graphics.session,
        'session_time_left': session_time_left,
        'in_pit': bool(graphics.is_in_pit),
        'in_pit_lane': bool(graphics.is_in_pit_lane),
        'active_cars': active_cars,
        'player_car_id': player_car_id,
        'completed_laps': completed_laps,
        'number_of_laps': total_laps,
        'current_time_ms': max(0, graphics.current_time_ms),
        'car_model': car_model,
        'player_name': (static.player_nick or
                        (static.player_name + ' ' + static.player_surname)).strip('\x00 '),
        'track': track,
        'track_config': static.track_configuration.strip('\x00 '),
    }
