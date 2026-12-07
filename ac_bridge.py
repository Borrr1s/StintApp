#!/usr/bin/env python3
"""AC server UDP bridge, stint timer, and the integrated HTTP pit wall."""
import socket, struct, json, time, threading, random, colorsys, os, re, argparse, math
from urllib.parse import urlparse, parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ac_shared_memory

D = os.path.dirname(os.path.abspath(__file__))
ZONE = os.path.join(D, 'pitzone.json')
RACE = os.path.join(D, 'race.json')
ACSP_NEW_SESSION, ACSP_NEW_CONNECTION, ACSP_CONNECTION_CLOSED = 50, 51, 52
ACSP_CAR_UPDATE, ACSP_CAR_INFO, ACSP_END_SESSION = 53, 54, 55
ACSP_SESSION_INFO, ACSP_REALTIMEPOS_INTERVAL = 59, 200
ACSP_GET_CAR_INFO, ACSP_GET_SESSION_INFO = 201, 204
SESSION_RACE = 2
MAX_SESSION_TIME_SECONDS = 24 * 60 * 60
SPECIAL_CAR_NAMES = {
    'RACE CONTROL', 'RACE CONTROL 2', 'RACE CONTROLL', 'RACE CONTROLL 2',
    'TV', 'TV 1', 'TV 2', 'OBSERVER',
    'PIT WALL', 'PITLANE', 'PIT WALL 2', 'REPLAY', 'REMOTE', 'ADMIN'
}
C = dict(T=45, N=3, stops=2, mode='auto', Smin=11, Smax=16,
         windowMin=11, windowMax=16, pen=15, missedPen=30, pit=180, tol=5, pitPen=15, pitStep=10, teams='')
R = dict(base=0.0, t0=0.0, run=False, k=1.0, participants=0, started=False,
         lastPacket=0.0, source='waiting', localSessionStartRemaining=None,
         localPitLane=None, localPitAt=None, localRaceStarted=False,
         localSignalSession=None, localRosterPit={}, localRosterAt={},
         localRosterAtTime=None, localRosterRequests=0, localRosterUpdates=0,
         localTimeLeftScale=None)
T, CARS, AL, L = {}, {}, [], threading.RLock()
SESSION = {}


def norm_name(name):
    return re.sub(r'\s+', ' ', (name or '')).strip()


def is_special_car(name):
    key = norm_name(name).upper()
    if not key:
        return False
    if key in SPECIAL_CAR_NAMES:
        return True
    return any(key.startswith(prefix) for prefix in ('RACE CONTROL', 'TV', 'OBSERVER', 'PIT'))


def live_team_count():
    return sum(1 for car in CARS.values() if car.get('connected') and not car.get('special'))


def participant_count():
    if R['source'] == 'client':
        return R['participants']
    if R['source'] == 'demo':
        return len(T)
    return live_team_count()


def read_string(data, offset, wide=False):
    if offset >= len(data):
        raise ValueError('missing AC string length')
    length = data[offset]
    offset += 1
    byte_length = length * 4 if wide else length
    end = offset + byte_length
    if end > len(data):
        raise ValueError('truncated AC string')
    encoding = 'utf-32-le' if wide else 'utf-8'
    return data[offset:end].decode(encoding, errors='replace'), end


def parse_connection(data):
    name, offset = read_string(data, 1, wide=True)
    guid, offset = read_string(data, offset, wide=True)
    if offset >= len(data):
        raise ValueError('missing AC car ID')
    car_id = data[offset]
    model, offset = read_string(data, offset + 1)
    skin, _ = read_string(data, offset)
    return dict(id=car_id, name=norm_name(name), guid=guid, model=model, skin=skin)


def parse_car_info(data):
    if len(data) < 3:
        raise ValueError('truncated AC car info')
    car_id, connected = data[1], bool(data[2])
    offset = 3
    model, offset = read_string(data, offset, wide=True)
    skin, offset = read_string(data, offset, wide=True)
    name, offset = read_string(data, offset, wide=True)
    team, offset = read_string(data, offset, wide=True)
    guid, _ = read_string(data, offset, wide=True)
    return dict(id=car_id, connected=connected, model=model, skin=skin,
                name=norm_name(name), team=norm_name(team), guid=guid)


def parse_session_info(data):
    offset = 1
    if len(data) < 5:
        raise ValueError('truncated AC session info')
    version, session_index, current_index, session_count = struct.unpack_from('<4B', data, offset)
    offset += 4
    server_name, offset = read_string(data, offset, wide=True)
    track, offset = read_string(data, offset)
    track_config, offset = read_string(data, offset)
    name, offset = read_string(data, offset)
    if offset + 9 > len(data):
        raise ValueError('truncated AC session timing')
    session_type = data[offset]
    duration, laps, wait_time = struct.unpack_from('<3H', data, offset + 1)
    ambient, road = struct.unpack_from('<2B', data, offset + 7)
    offset += 9
    weather, offset = read_string(data, offset)
    if offset + 4 > len(data):
        raise ValueError('missing AC session elapsed time')
    elapsed_ms = struct.unpack_from('<i', data, offset)[0]
    return dict(version=version, sessionIndex=session_index, currentSessionIndex=current_index,
                sessionCount=session_count, server=server_name, track=track, trackConfig=track_config,
                name=name, type=session_type, duration=duration, laps=laps, waitTime=wait_time,
                ambient=ambient, road=road, weather=weather, elapsedMS=elapsed_ms)


def el(): return R['base'] + ((time.monotonic() - R['t0']) * R['k'] if R['run'] else 0)
def fm(s): s = round(abs(s)); return f'{s // 60}:{s % 60:02d}'

def rules_mode():
    mode = C.get('mode', 'auto')
    return SESSION.get('mode', 'timed') if mode == 'auto' else mode


def normalize_config(config):
    if not isinstance(config, dict):
        raise ValueError('cfg must be a JSON object')
    normalized = {}
    for key in ('T', 'N', 'Smin', 'Smax', 'pen', 'pit', 'tol'):
        try:
            normalized[key] = float(config[key])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f'invalid or missing config value: {key}')
        if not math.isfinite(normalized[key]):
            raise ValueError(f'{key} must be finite')
    for key in ('T', 'N', 'pen', 'pit', 'tol'):
        if not normalized[key].is_integer():
            raise ValueError(f'{key} must be a whole number')
        normalized[key] = int(normalized[key])
    try:
        normalized['stops'] = float(config.get('stops', normalized['N'] - 1))
        normalized['windowMin'] = float(config.get('windowMin', normalized['Smin']))
        normalized['windowMax'] = float(config.get('windowMax', normalized['Smax']))
        normalized['missedPen'] = float(config.get('missedPen', 30))
    except (TypeError, ValueError):
        raise ValueError('stops, pit window, and missed-window penalty must be numbers')
    for key in ('stops', 'missedPen'):
        if not math.isfinite(normalized[key]) or not normalized[key].is_integer():
            raise ValueError(f'{key} must be a whole number')
        normalized[key] = int(normalized[key])
    for key in ('windowMin', 'windowMax'):
        if not math.isfinite(normalized[key]):
            raise ValueError(f'{key} must be finite')
    mode = config.get('mode', 'auto')
    if mode not in ('auto', 'timed', 'laps'):
        raise ValueError('mode must be auto, timed, or laps')
    normalized['mode'] = mode
    for key, default in (('pitPen', 15), ('pitStep', 10)):
        try:
            value = float(config.get(key, default))
        except (TypeError, ValueError):
            raise ValueError(f'{key} must be a number')
        if not math.isfinite(value) or not value.is_integer() or value < 0:
            raise ValueError(f'{key} must be a non-negative whole number')
        normalized[key] = int(value)
    if normalized['pitStep'] <= 0:
        raise ValueError('pitStep must be positive')
    if normalized['T'] <= 0 or normalized['N'] <= 0 or normalized['pit'] <= 0:
        raise ValueError('race time, stint count, and pit duration must be positive')
    if normalized['stops'] < 0 or normalized['missedPen'] < 0:
        raise ValueError('required pit stops and missed-window penalty cannot be negative')
    if normalized['Smin'] <= 0 or normalized['Smax'] < normalized['Smin']:
        raise ValueError('stint limits must be positive and max must not be below min')
    if (normalized['windowMin'] <= 0
            or normalized['windowMax'] < normalized['windowMin']):
        raise ValueError('pit window must be positive and max must not be below min')
    if mode == 'laps' and any(
            not normalized[key].is_integer() for key in ('windowMin', 'windowMax')):
        raise ValueError('lap-based pit-window boundaries must be whole laps')
    if normalized['pen'] < 0 or normalized['tol'] < 0:
        raise ValueError('penalty and tolerance cannot be negative')
    teams = config.get('teams', '')
    if not isinstance(teams, str):
        raise ValueError('teams must be text')
    seen = set()
    for line in teams.splitlines():
        if not line.strip():
            continue
        fields = line.split(';')
        if len(fields) != 3 or not fields[1].strip():
            raise ValueError('each team line must be car_id;team name;driver list')
        try:
            car_id = int(fields[0].strip())
        except ValueError:
            raise ValueError(f'invalid car_id in team line: {line}')
        if car_id < 0 or car_id > 255 or car_id in seen:
            raise ValueError(f'car_id must be unique and in range 0–255: {car_id}')
        seen.add(car_id)
    normalized['teams'] = teams
    return normalized


def replan(t, ss, keep=False):
    """Recalculate remaining stints so track time + pit time = race time."""
    k = C['N'] - t['i']
    if k < 1: return
    rest = C['T'] * 60 - ss - C['pit'] * (k - 1)
    if not keep or k == 1: t['pl'][t['i']] = rest / k
    o = (rest - t['pl'][t['i']]) / (k - 1) if k > 1 else 0
    for j in range(t['i'] + 1, C['N']): t['pl'][j] = o

def build():
    T.clear()
    for l in C['teams'].split('\n'):
        x = l.split(';')
        if len(x) == 3:
            c = x[0].strip()
            t = T[c] = dict(c=c, n=x[1].strip(), source_name='', configured=True,
                            p=[p.strip() for p in x[2].split(',') if p.strip()] or ['Driver'], d=0, i=0, ss=0,
                            pit=False, ps=0, pit_total=0, pen=0, dd=C['pit'], dev=random.random() * 30,
                            tot=[0] * 9, pl=[0] * C['N'], lap=None, stintStartLap=0,
                            completedStops=0, stintWindowMissed=False,
                            pitWindowQualified=False, pitEntryProgress=None)
            replan(t, 0)


def register_car(info):
    with L:
        key = str(info['id'])
        name = norm_name(info.get('name', ''))
        model = norm_name(info.get('model', ''))
        team_name = norm_name(info.get('team', ''))
        special = (is_special_car(name) or is_special_car(model) or is_special_car(team_name))
        if info.get('is_player') and not info.get('exclude_special'):
            special = False
        previous = CARS.get(key, {})
        connected = info.get('connected', previous.get('connected', True))
        if not connected:
            return
        CARS[key] = dict(id=int(info['id']), name=name or previous.get('name', ''),
                         model=model or previous.get('model', ''), skin=info.get('skin', previous.get('skin', '')),
                         team=team_name or previous.get('team', ''), guid=info.get('guid', previous.get('guid', '')),
                         connected=True, special=special, is_player=bool(info.get('is_player')),
                         roster_display_name=(team_name or model or name
                                              if info.get('from_roster')
                                              else previous.get('roster_display_name')))
        if special:
            if key in T:
                T[key]['source_name'] = next(value for value in (name, team_name, model)
                                              if is_special_car(value))
            return
        display_name = team_name or model or name or f'Car {info["id"]}'
        has_roster_name = bool(previous.get('roster_display_name'))
        if key in T:
            if not T[key].get('configured') and (info.get('from_roster') or not has_roster_name):
                T[key]['n'] = display_name
            T[key]['source_name'] = name or display_name
            if T[key]['p'] == ['Driver'] and name:
                T[key]['p'] = [name]
            if not previous.get('connected') and R['run']:
                T[key]['ss'] = el()
                replan(T[key], T[key]['ss'])
        else:
            stint_start = el() if R['run'] else 0
            T[key] = dict(c=key, n=display_name, source_name=name, configured=False,
                          p=[name or 'Driver'], d=0, i=0, ss=stint_start,
                          pit=False, ps=0, pit_total=0, pen=0, dd=C['pit'], dev=0,
                          tot=[0] * 9, pl=[0] * C['N'], lap=None, stintStartLap=0,
                          completedStops=0, stintWindowMissed=False,
                          pitWindowQualified=False, pitEntryProgress=None)
            replan(T[key], stint_start)
        R['participants'] = live_team_count()


def remove_car(car_id):
    with L:
        car = CARS.get(str(car_id))
        if car:
            car['connected'] = False
        R['participants'] = live_team_count()


def reset_session():
    with L:
        CARS.clear()
        R.update(base=0.0, t0=time.monotonic(), run=False, started=False, participants=0,
                 lastPacket=0.0, playerCarId=None, sampleAt=None, source='waiting',
                 localSessionStartRemaining=None, localPitLane=None, localPitAt=None,
                 localRaceStarted=False, localSignalSession=None,
                 localRosterPit={}, localRosterAt={}, localRosterAtTime=None,
                 localRosterRequests=0, localRosterUpdates=0, localTimeLeftScale=None)
        SESSION.clear()
        AL.clear()
        build()


def clear_live_session():
    """Discard telemetry when AC stops updating shared memory or server UDP."""
    reset_session()
    with L:
        T.clear()


def apply_local_pit_state(car_id, in_pit):
    """Apply the local CSP pit-lane/pit-box transition."""
    with L:
        player_car_id = R.get('playerCarId')
        if (R['source'] != 'client' or player_car_id is None
                or (car_id is not None and player_car_id != car_id)):
            return False
        car_id = player_car_id
        pit_state = bool(in_pit)
        previous = R.get('localPitLane')
        R.update(localPitLane=pit_state, localPitAt=time.time())
        team = T.get(str(car_id))
        if previous is None:
            return True
        if previous != pit_state and team and R['run']:
            (pit_in if pit_state else pit_out)(team, el())
        return True


def apply_local_session_state(started, paused, session_index=None):
    """Start the local race clock at AC's green-start signal and honor pauses."""
    with L:
        if R['source'] != 'client' or SESSION.get('type') != SESSION_RACE:
            return False
        now = time.monotonic()
        if (session_index is not None and R['localSignalSession'] is not None
                and R['localSignalSession'] != session_index):
            R.update(base=0.0, t0=now, run=False, started=False,
                     localRaceStarted=False, localPitLane=None, localPitAt=None)
            for team in T.values():
                team.update(pit=False, ps=0)
        if session_index is not None:
            R['localSignalSession'] = session_index
        if not started:
            if R['localRaceStarted']:
                R.update(base=0.0, t0=now, run=False, started=False,
                         localRaceStarted=False)
            return True
        if not R['localRaceStarted']:
            R.update(base=0.0, t0=now, run=not paused, started=True,
                     localRaceStarted=True)
        elif paused and R['run']:
            R.update(base=el(), t0=now, run=False)
        elif not paused and not R['run']:
            R.update(t0=now, run=True)
        return True


def claim_client(ip):
    """Данные клиента принимаются только от одного ПК, иначе несколько HUD
    перезаписывают друг друга (машины прыгают, пит-флаги дребезжат, штрафы множатся).
    Приоритет у ПК с мостом (loopback); остальные подхватывают, если он молчит >5 с."""
    loop = ip in ('127.0.0.1', '::1', 'localhost')
    with L:
        now = time.monotonic()
        owner = R.get('clientOwner')
        if (owner is None or owner == ip or now - R.get('clientOwnerAt', 0) > 5
                or (loop and not R.get('clientOwnerLoop'))):
            R.update(clientOwner=ip, clientOwnerAt=now, clientOwnerLoop=loop)
            return True
        return False


def apply_local_roster(cars):
    """Apply the active-car roster and pit flags reported by CSP."""
    if not isinstance(cars, list) or len(cars) > ac_shared_memory.MAX_CARS:
        raise ValueError('cars must be a list of at most 60 entries')
    now = time.time()
    monotonic_now = time.monotonic()
    normalized = {}
    for entry in cars:
        if not isinstance(entry, dict):
            raise ValueError('each car roster entry must be an object')
        car_id = entry.get('id')
        if (not isinstance(car_id, int) or isinstance(car_id, bool)
                or not 0 <= car_id < ac_shared_memory.MAX_CARS):
            raise ValueError('car id must be an integer between 0 and 59')
        if car_id in normalized:
            raise ValueError(f'duplicate car id in roster: {car_id}')
        for key in ('name', 'model'):
            if not isinstance(entry.get(key), str):
                raise ValueError(f'{key} must be text')
        for key in ('inPitLane', 'inPitBox'):
            if not isinstance(entry.get(key), bool):
                raise ValueError(f'{key} must be a boolean')
        lap = entry.get('lap', 0)
        max_laps = min(ac_shared_memory.MAX_LAPS, SESSION.get('laps', 0) + 1
                       if SESSION.get('laps', 0) else ac_shared_memory.MAX_LAPS)
        if not isinstance(lap, int) or isinstance(lap, bool) or not 0 <= lap <= max_laps:
            raise ValueError(f'lap must be an integer between 0 and {max_laps}')
        normalized[car_id] = entry

    with L:
        if R['source'] == 'server' and time.time() - R['lastPacket'] < 5:
            return len(normalized)
        previous_at = R.get('localRosterAt', {})
        previous_pit = R.get('localRosterPit', {})
        present = {str(car_id) for car_id in normalized}
        for key, car in CARS.items():
            if car.get('connected') and key not in present:
                car['connected'] = False
        player_car_id = R.get('playerCarId')
        R.update(source='client', lastPacket=now,
                 participants=sum(car_id == player_car_id or (
                     not is_special_car(entry['name'])
                     and not is_special_car(entry['model']))
                     for car_id, entry in normalized.items()))
        next_pit, next_at = {}, {}
        elapsed = el()

        for car_id, entry in normalized.items():
            is_player = car_id == R.get('playerCarId')
            register_car(dict(id=car_id, name=entry['name'], model=entry['model'],
                              connected=True, is_player=is_player, from_roster=True))
            team = T.get(str(car_id))
            in_pit = entry['inPitLane'] or entry['inPitBox']
            was_in_pit = previous_pit.get(car_id)
            if was_in_pit is not None and was_in_pit != in_pit and team and R['run']:
                (pit_in if in_pit else pit_out)(team, elapsed)
            next_pit[car_id] = in_pit
            next_at[car_id] = monotonic_now
            if team:
                team['lap'] = entry['lap']
                pos = entry.get('pos')
                team['pos'] = pos if isinstance(pos, int) and not isinstance(pos, bool) and pos > 0 else None
                if R['run'] and not in_pit and was_in_pit is not None:
                    delta = max(0.0, min(monotonic_now - previous_at.get(car_id, monotonic_now), 1.0))
                    if SESSION.get('mode') == 'laps':
                        team['tot'][team['d']] += delta
            if is_player:
                R.update(localPitLane=in_pit, localPitAt=now, playerCarId=car_id)

        R.update(localRosterPit=next_pit, localRosterAt=next_at,
                 localRosterAtTime=now, localRosterUpdates=R.get('localRosterUpdates', 0) + 1)
        return len(normalized)


def update_session_clock(info):
    with L:
        SESSION.clear()
        SESSION.update(info)
        SESSION['mode'] = 'laps' if info.get('laps', 0) > 0 else 'timed'
        if info['type'] != SESSION_RACE:
            R.update(base=0.0, t0=time.monotonic(), run=False, started=False)
            return
        if info['duration'] > 0 and info['duration'] != C['T']:
            C['T'] = info['duration']
            for team in T.values():
                replan(team, team['ss'])
        elapsed = info['elapsedMS'] / 1000.0
        if elapsed >= 0:
            R.update(base=elapsed, t0=time.monotonic(), run=True, started=True)
        else:
            R.update(base=0.0, t0=time.monotonic(), run=False, started=False)

def alert(cls, h, s, sec, car):
    AL.append(dict(n=len(AL) + 1, ts=time.time(), cls=cls, h=h, s=s, sec=sec, car=car))

PIT_GLITCH_SECONDS = 4.0


def required_stops():
    return C['stops'] if rules_mode() == 'laps' else max(0, C['N'] - 1)


def stint_progress(t, e):
    if rules_mode() == 'laps':
        if t.get('lap') is None:
            return None
        return max(1, int(t.get('lap', 0)) - int(t.get('stintStartLap', 0)) + 1)
    return max(0.0, (e - t['ss']) / 60.0)


def evaluate_pit_window(t, e):
    progress = stint_progress(t, e)
    stops = required_stops()
    if (progress is None or t['stintWindowMissed'] or t['completedStops'] >= stops
            or t['pitWindowQualified']):
        return
    if progress > C['windowMax']:
        t['stintWindowMissed'] = True
        t['pen'] += C['missedPen']
        unit = 'laps' if rules_mode() == 'laps' else 'min'
        value = int(progress) if rules_mode() == 'laps' else round(progress, 1)
        alert('bad', f"#{t['c']} {t['n']}: PIT WINDOW MISSED",
              f"Stop {t['completedStops'] + 1}/{stops}: {value} {unit}; penalty +{C['missedPen']} s",
              9, t['c'])


def pit_in(t, e):
    if t['pit']: return
    evaluate_pit_window(t, e)
    progress = stint_progress(t, e)
    early = progress is not None and progress < C['windowMin']
    qualified = (progress is not None and progress >= C['windowMin']
                 and t['completedStops'] < required_stops())
    stint_time = max(0.0, e - t['ss'])
    t['tot'][t['d']] += stint_time
    entry_penalty = 0
    if not early and (stint_time < C['Smin'] * 60 or stint_time > C['Smax'] * 60):
        entry_penalty = C['pen']
    t['pitUndo'] = dict(ss=t['ss'], stint_time=stint_time, d=t['d'], penalty=entry_penalty,
                        qualified=t['pitWindowQualified'], missed=t['stintWindowMissed'])
    t.update(pit=True, ps=e, pitWindowQualified=qualified,
             pitEntryProgress=progress, dd=C['pit'] - 15 + random.random() * 40)
    if entry_penalty:
        t['pen'] += entry_penalty
        alert('bad', f"#{t['c']} {t['n']}: PENALTY +{C['pen']} s",
              f"Stint {fm(stint_time)} — allowed {C['Smin']:g}–{C['Smax']:g} min", 9, t['c'])

def pit_out(t, e):
    if not t['pit']: return
    d = max(0.0, e - t['ps'])
    undo = t.get('pitUndo')
    if undo and d < PIT_GLITCH_SECONDS:
        # Дребезг флага пит-лейна: отменяем визит, штрафы и сброс стинта не нужны.
        t['tot'][undo['d']] -= undo['stint_time']
        t['pen'] -= undo['penalty']
        t.update(pit=False, ps=0, pitWindowQualified=undo['qualified'],
                 pitEntryProgress=None, pitUndo=None)
        if undo['penalty'] and AL and AL[-1].get('car') == t['c']:
            AL.pop()
        return
    t['pitUndo'] = None
    x = d - C['pit']; h = f"#{t['c']} {t['n']}"
    t['pit_total'] = t.get('pit_total', 0) + max(0, d)
    if d < C['pit']:
        short = C['pit'] - d
        pit_penalty = math.ceil(short / C['pitStep']) * C['pitPen']
        t['pen'] += pit_penalty
        alert('bad', h + f": PENALTY +{pit_penalty} s",
              f"Pit in → out {fm(d)}, {fm(short)} short of the minimum", 9, t['c'])
    else:
        alert('ok', h + ': pit stop OK', fm(d), 3, t['c'])
    if t['pitWindowQualified'] and t['completedStops'] < required_stops():
        t['completedStops'] += 1
    if rules_mode() != 'laps':
        t.update(d=(t['d'] + 1) % len(t['p']), i=t['i'] + 1,
                 dev=240 if random.random() < .25 else random.random() * 30)
        replan(t, e)
    t.update(pit=False, ps=0, ss=e, stintStartLap=t.get('lap') or 0,
             stintWindowMissed=False, pitWindowQualified=False, pitEntryProgress=None)

def view(t, e):
    mode = rules_mode()
    progress = stint_progress(t, e)
    stops = required_stops()
    window_start, window_end = C['windowMin'], C['windowMax']
    window_unit = 'stint lap' if mode == 'laps' else 'stint min'
    stop_status = f"pit stops {t['completedStops']}/{stops}"
    if mode == 'laps':
        elapsed = max(0, e)
        pit_time = t.get('pit_total', 0) + (max(0, e - t['ps']) if t['pit'] else 0)
        pit_state = 'IN PIT' if t['pit'] else (
            'WINDOW MISSED' if t['stintWindowMissed'] else
            'STOPS COMPLETE' if t['completedStops'] >= stops else
            'NO LAP DATA' if progress is None else
            'TOO EARLY TO PIT' if progress < window_start else
            'PIT WINDOW OPEN' if progress is not None and progress <= window_end else
            'PENALTY: WINDOW MISSED')
        return dict(c=t['c'], n=t['n'], p=t['p'], d=t['d'], pilot=t['p'][t['d']],
                    next=t['p'][(t['d'] + 1) % len(t['p'])], st=pit_state,
                    cls='pit' if t['pit'] else ('late' if t['stintWindowMissed'] else ''),
                    big=(C['pit'] - (e - t['ps']) if t['pit'] else
                         max(0, (window_start - progress) * (60 if mode == 'timed' else 1))
                         if progress is not None and progress < window_start else
                         max(0, (window_end - progress) * (60 if mode == 'timed' else 1))
                         if progress is not None and progress <= window_end and t['completedStops'] < stops
                         else elapsed),
                    lbl=('left to stand' if t['pit'] else
                         f'to window · {window_unit}' if progress is not None and progress < window_start else
                         f'to penalty · {window_unit}' if progress is not None and progress <= window_end
                         and t['completedStops'] < stops else stop_status),
                    fr=1, col=(47, 211, 107),
                    mk=None, pit=t['pit'], last=False, pen=t['pen'], i=min(t['i'] + 1, C['N']),
                    N=C['N'], win=[0, 0], tgt=0, out=0, pl=[], tot=t['tot'],
                    bad=False, lap=t.get('lap') if R['source'] == 'client' else None,
                    totalLaps=SESSION.get('laps', 0),
                    trackTime=max(0, elapsed - pit_time), pitTime=pit_time,
                    stintLap=progress, completedStops=t['completedStops'], requiredStops=stops,
                    window=[window_start, window_end], windowUnit=window_unit,
                    stintTime=max(0, e - t['ss']))
    Ln, Lx, N = C['Smin'] * 60, C['Smax'] * 60, C['N']
    session_time_left = SESSION.get('timeLeft')
    if (R['source'] == 'client' and mode == 'timed'
            and isinstance(session_time_left, (int, float))
            and math.isfinite(session_time_left) and session_time_left >= 0):
        rem = session_time_left
    else:
        rem = max(0, C['T'] * 60 - e)
    last, tot = t['completedStops'] >= stops, t['tot'][:]
    run = max(0, e - t['ss'])
    cur = t['pl'][min(t['i'], N - 1)]; mk = None
    window_min_seconds = window_start * 60
    window_max_seconds = window_end * 60
    if t['pit']:
        w = C['pit'] - (e - t['ps']); fr = min(1, (e - t['ps']) / C['pit'])
        if w > 0: st, cls, big, lbl, col = 'IN PIT', 'pit', w, 'left to stand', (255, 176, 32)
        elif -w <= C['tol']: st, cls, big, lbl, col = 'GO GO GO', '', 0, 'release allowed', (47, 211, 107)
        else: st, cls, big, lbl, col = 'OVER TIME', 'late', w, 'over minimum', (255, 59, 48)
    else:
        run = e - t['ss']; left = Lx - run; tot[t['d']] += run; fr = max(0, left / Lx); cls = ''
        window_elapsed = progress if progress is not None else 0
        mk = [max(0, min(1, 1 - window_min_seconds / Lx)),
              max(0, min(1, 1 - window_max_seconds / Lx))]
        if last:
            st, big, lbl, col, fr, mk = 'STOPS COMPLETE', rem, 'to finish', (47, 211, 107), min(1, rem / Lx), None
        elif t['stintWindowMissed']:
            st, cls, big, lbl, col = 'PENALTY: WINDOW MISSED', 'late', C['missedPen'], 'penalty seconds', (255, 59, 48)
        elif window_elapsed < window_start:
            st, big, lbl, col = 'TOO EARLY TO PIT', window_min_seconds - run, 'to window', (74, 144, 226)
        elif window_elapsed <= window_end:
            seconds_left = max(0, Lx - run)
            st = 'PIT NOW' if max(0, window_max_seconds - run) < 60 else 'PIT WINDOW OPEN'
            big, lbl = seconds_left, 'to penalty (max stint)'
            col = tuple(int(v * 255) for v in colorsys.hsv_to_rgb(
                seconds_left / max(1, Lx - Ln) / 3 if Lx > Ln else 0, .85, .9))
        else:
            evaluate_pit_window(t, e)
            st, cls, big, lbl, col = 'PENALTY: WINDOW MISSED', 'late', C['missedPen'], 'penalty seconds', (255, 59, 48)
    return dict(c=t['c'], n=t['n'], p=t['p'], d=t['d'], pilot=t['p'][t['d']], next=t['p'][(t['d'] + 1) % len(t['p'])],
                st=st, cls=cls, big=big, lbl=lbl, fr=fr, col=col, mk=mk, pit=t['pit'], last=last, pen=t['pen'],
                i=min(t['i'] + 1, N), N=N, win=[t['ss'] + window_min_seconds, t['ss'] + window_max_seconds], tgt=t['ss'] + cur, out=t['ps'] + C['pit'],
                pl=t['pl'][t['i']:], tot=tot[:len(t['p'])],
                bad=any(s < Ln - 1 or s > Lx + 1 for s in t['pl'][t['i']:]),
                stintLap=progress, completedStops=t['completedStops'], requiredStops=stops,
                window=[window_start, window_end], windowUnit=window_unit,
                stintTime=max(0, run))

def visible_teams(e):
    """Cars shown on the board: entry list (if set) minus manually hidden cars."""
    hidden = R.get('hidden', set())
    entry_list = any(t.get('configured') for t in T.values())
    out = []
    for t in T.values():
        key = str(t['c'])
        if key in hidden:
            continue
        car = CARS.get(key, {})
        if R['source'] == 'client':
            ok = car.get('connected') and (t.get('configured') if entry_list
                                          else not car.get('special'))
        else:
            ok = (t.get('configured') if entry_list else
                  car.get('is_player')
                  or not is_special_car(t.get('source_name', t.get('n', ''))))
        if ok:
            v = view(t, e)
            v['pos'] = t.get('pos')
            out.append(v)
    return out


def state():
    with L:
        e, now = el(), time.time()
        for team in T.values():
            evaluate_pit_window(team, e)
        return dict(e=e, run=R['run'], cfg=C, participants=participant_count(),
                    acOnline=bool(R['lastPacket'] and now - R['lastPacket'] < 5), session=dict(SESSION),
                    source=R['source'], mode=rules_mode(), sessionMode=SESSION.get('mode', 'timed'),
                    playerCarId=R.get('playerCarId'),
                    rosterCars=(len(R.get('localRosterPit', {}))
                                if R.get('localRosterAtTime') is not None
                                and time.time() - R['localRosterAtTime'] < 5 else 0),
                    rosterRequests=R.get('localRosterRequests', 0),
                    rosterUpdates=R.get('localRosterUpdates', 0),
                    teams=sorted(visible_teams(e), key=lambda v: (v['pos'] is None, v['pos'] or 0, int(v['c'])))
                           if R['source'] != 'waiting' else [],
                    hidden=sorted(R.get('hidden', set()), key=int),
                    al=[dict(a, age=now - a['ts']) for a in AL[-6:]], alMax=len(AL))

def cmd(d):
    with L:
        a, t = d.get('a'), T.get(str(d.get('c')))
        if a == 'start' and not R['run']: R.update(t0=time.monotonic(), run=True, started=True)
        elif a == 'pause' and R['run']: R.update(base=el(), run=False)
        elif a == 'reset':
            R.update(base=0.0, t0=time.monotonic(), run=False, started=False)
            AL.clear()
            build()
            for car in CARS.values():
                if car.get('connected') and not car.get('special'):
                    register_car(car)
        elif a == 'cfg':
            C.update(normalize_config(d.get('cfg')))
            R.update(base=0.0, t0=time.monotonic(), run=False, started=False)
            AL.clear()
            build()
            for car in CARS.values():
                if car.get('connected') and not car.get('special'):
                    register_car(car)
            with open(RACE, 'w', encoding='utf-8') as f:
                json.dump(C, f, ensure_ascii=False)
        elif a == 'pit_in' and t: pit_in(t, el())
        elif a == 'pit_out' and t: pit_out(t, el())
        elif a == 'pen_clear' and t: t['pen'] = 0
        elif a in ('hide', 'unhide'):
            hidden = R.setdefault('hidden', set())
            (hidden.add if a == 'hide' else hidden.discard)(str(d.get('c')))
        elif a == 'driver' and t: t['d'] = int(d['d']) % len(t['p'])
        elif a == 'plan' and t and t['i'] < C['N']:
            seconds = float(d['sec'])
            if not math.isfinite(seconds) or seconds <= 0:
                raise ValueError('planned stint duration must be positive and finite')
            t['pl'][t['i']] = seconds
            replan(t, t['ss'], True)
        elif a not in ('start', 'pause', 'reset'):
            raise ValueError(f'unknown command: {a}')

class H(BaseHTTPRequestHandler):
    def _s(self, body, content_type='application/json; charset=utf-8', status=200):
        payload = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/':
            try:
                page_path = os.path.join(D, 'pitwall.html')
                if not os.path.isfile(page_path):
                    page_path = os.path.join(D, 'pitwallv3.html')
                with open(page_path, 'rb') as page:
                    self._s(page.read(), 'text/html; charset=utf-8')
            except OSError as ex:
                self._s({'error': f'pitwall.html unavailable: {ex}'}, status=500)
            return
        if u.path == '/health':
            return self._s({'ok': True, 'acOnline': bool(R['lastPacket'] and time.time() - R['lastPacket'] < 5),
                            'run': R['run'], 'participants': participant_count(), 'source': R['source'],
                            'rosterCars': (len(R.get('localRosterPit', {}))
                                           if R.get('localRosterAtTime') is not None
                                           and time.time() - R['localRosterAtTime'] < 5 else 0),
                            'rosterRequests': R.get('localRosterRequests', 0),
                            'rosterUpdates': R.get('localRosterUpdates', 0),
                            'mode': SESSION.get('mode', 'timed'), 'laps': SESSION.get('laps', 0),
                            'session': SESSION.get('name', ''), 'track': SESSION.get('track', '')})
        if u.path == '/state':
            return self._s(state())
        if u.path == '/local/signal':
            q = {key: values[0] for key, values in parse_qs(u.query).items()}
            try:
                flag_keys = ('lane', 'box', 'started', 'paused')
                if any(q[key] not in ('0', '1') for key in flag_keys):
                    raise ValueError('lane, box, started, and paused must be 0 or 1')
                flags = {key: q[key] == '1' for key in flag_keys}
                session_index = int(q.get('session', '-1'))
                if not -1 <= session_index < 256:
                    raise ValueError('session index is outside the supported range')
            except (KeyError, ValueError) as ex:
                return self._s({'error': str(ex)}, status=400)
            if not claim_client(self.client_address[0]):
                return self._s({'ok': True, 'ignored': True})
            if not apply_local_session_state(flags['started'], flags['paused'], session_index):
                return self._s({'error': 'local race session is not connected'}, status=409)
            if not apply_local_pit_state(None, flags['lane'] or flags['box']):
                return self._s({'error': 'local player session is not connected'}, status=409)
            return self._s({'ok': True})
        if u.path == '/local/roster':
            with L:
                R['localRosterRequests'] = R.get('localRosterRequests', 0) + 1
            q = parse_qs(u.query)
            try:
                if len(q.get('data', [])) != 1:
                    raise ValueError('data query parameter is required')
                payload = json.loads(q['data'][0])
                if not isinstance(payload, dict) or not isinstance(payload.get('cars'), list):
                    raise ValueError('data must contain a cars array')
                if not claim_client(self.client_address[0]):
                    return self._s({'ok': True, 'ignored': True})
                count = apply_local_roster(payload['cars'])
            except (json.JSONDecodeError, TypeError, ValueError) as ex:
                return self._s({'error': str(ex)}, status=400)
            return self._s({'ok': True, 'cars': count})
        if u.path == '/ev':
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if q.get('t') in ('pit_in', 'pit_out') and R['run']: cmd({'a': q['t'], 'c': q.get('c')})
            return self._s({'ok': 1})
        self._s({'error': 'not found'}, status=404)

    def do_OPTIONS(self):
        return self._s({})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ('/cmd', '/local/pit', '/local/roster'):
            return self._s({'error': 'not found'}, status=404)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length < 0 or length > 65536:
                raise ValueError('request body must not exceed 65536 bytes')
            raw_request = self.rfile.read(length)
            request = json.loads(raw_request or b'{}')
        except (ValueError, json.JSONDecodeError) as ex:
            return self._s({'error': f'invalid request: {ex}'}, status=400)
        if not isinstance(request, dict):
            return self._s({'error': 'request must be a JSON object'}, status=400)
        if path == '/local/roster':
            with L:
                R['localRosterRequests'] = R.get('localRosterRequests', 0) + 1
            try:
                if not isinstance(request.get('cars'), list):
                    raise ValueError('data must contain a cars array')
                if not claim_client(self.client_address[0]):
                    return self._s({'ok': True, 'ignored': True})
                count = apply_local_roster(request['cars'])
            except (TypeError, ValueError) as ex:
                return self._s({'error': str(ex)}, status=400)
            return self._s({'ok': True, 'cars': count})
        if path == '/local/pit':
            try:
                car_id = request.get('carId')
                in_pit = request.get('inPit')
                in_pit_lane = request.get('inPitLane')
                in_pit_box = request.get('inPitBox')
                if car_id is not None and (
                        not isinstance(car_id, int) or isinstance(car_id, bool)
                        or not 0 <= car_id < ac_shared_memory.MAX_CARS):
                    raise ValueError('carId must be an AC car ID between 0 and 59')
                if 'inPitLane' in request or 'inPitBox' in request:
                    if not isinstance(in_pit_lane, bool) or not isinstance(in_pit_box, bool):
                        raise ValueError('inPitLane and inPitBox must both be booleans')
                    in_pit = in_pit_lane or in_pit_box
                elif not isinstance(in_pit, bool):
                    raise ValueError('inPit must be a boolean')
            except ValueError as ex:
                return self._s({'error': str(ex)}, status=400)
            if not apply_local_pit_state(car_id, in_pit):
                return self._s({'error': 'local player does not match the active client session'}, status=409)
            return self._s({'ok': True})
        try:
            cmd(request)
        except (KeyError, TypeError, ValueError, OverflowError) as ex:
            return self._s({'error': str(ex)}, status=400)
        self._s({'ok': 1})

    def log_message(self, *a): pass

def demo():
    while True:
        time.sleep(.25)
        with L:
            if not R['run']: continue
            e = el()
            for t in T.values():
                if not t['pit'] and t['i'] < C['N'] - 1 and e - t['ss'] >= t['pl'][t['i']] + t['dev']: pit_in(t, e)
                elif t['pit'] and e - t['ps'] >= t['dd']: pit_out(t, e)

def circle_contains(point, circle):
    dx, dz = point[0] - circle['x'], point[1] - circle['z']
    return dx * dx + dz * dz <= circle['r'] * circle['r']


def process_car_update(car_id, x, z, zone, inside):
    with L:
        car = CARS.get(str(car_id))
        if not car or car.get('special') or not zone:
            return
        previous = inside.setdefault(car_id, {'entry': False, 'exit': False})
        team = T.get(str(car_id))
        if 'in' in zone and 'out' in zone:
            point = (x, z)
            entry_now = circle_contains(point, zone['in'])
            exit_now = circle_contains(point, zone['out'])
            if entry_now and not previous['entry'] and team and R['run']:
                pit_in(team, el())
            if exit_now and not previous['exit'] and team and R['run']:
                pit_out(team, el())
            previous['entry'], previous['exit'] = entry_now, exit_now
        elif all(key in zone for key in ('x0', 'x1', 'z0', 'z1')):
            inside_now = zone['x0'] <= x <= zone['x1'] and zone['z0'] <= z <= zone['z1']
            if inside_now != previous.get('legacy', False):
                if team and R['run']:
                    (pit_in if inside_now else pit_out)(team, el())
                previous['legacy'] = inside_now


def handle_packet(data, zone, inside, latest_positions):
    if not data:
        return
    packet_type = data[0]
    if packet_type == ACSP_NEW_SESSION:
        info = parse_session_info(data)
        reset_session()
        update_session_clock(info)
    elif packet_type == ACSP_SESSION_INFO:
        update_session_clock(parse_session_info(data))
    elif packet_type == ACSP_NEW_CONNECTION:
        register_car(dict(parse_connection(data), connected=True))
    elif packet_type == ACSP_CONNECTION_CLOSED:
        remove_car(parse_connection(data)['id'])
    elif packet_type == ACSP_CAR_INFO:
        register_car(parse_car_info(data))
    elif packet_type == ACSP_END_SESSION:
        with L:
            R.update(base=el(), run=False)
    elif packet_type == ACSP_CAR_UPDATE:
        if len(data) < 33:
            raise ValueError('truncated AC car update')
        car_id = data[1]
        x, _, z = struct.unpack_from('<3f', data, 2)
        latest_positions[car_id] = (x, z, time.monotonic())
        process_car_update(car_id, x, z, zone, inside)


def apply_local_sample(sample, inside):
    """Update the pit wall from the local player's AC shared-memory telemetry."""
    car_id = sample['player_car_id']
    if not isinstance(car_id, int) or not 0 <= car_id < ac_shared_memory.MAX_CARS:
        return
    now = time.time()
    monotonic_now = time.monotonic()
    track = sample['track']
    laps = max(0, sample.get('number_of_laps', 0))
    session_type = sample['session']
    previous_elapsed = SESSION.get('elapsedMS')
    session_changed = (
        (SESSION.get('track') and track and SESSION['track'] != track)
        or (SESSION and SESSION.get('type') != session_type)
        or (SESSION and SESSION.get('laps', 0) != laps)
        or (SESSION and SESSION.get('source') != 'Local Assetto Corsa')
    )
    if session_changed:
        reset_session()
        inside.clear()

    raw_remaining = sample.get('session_time_left')
    try:
        raw_remaining = float(raw_remaining)
    except (TypeError, ValueError):
        raw_remaining = float('nan')
    if not math.isfinite(raw_remaining) or raw_remaining < 0:
        remaining = None
    else:
        scale = R.get('localTimeLeftScale')
        if raw_remaining > MAX_SESSION_TIME_SECONDS:
            scale = 0.001
        elif scale is None:
            scale = 1.0
        remaining = raw_remaining * scale
        if remaining > MAX_SESSION_TIME_SECONDS:
            remaining = None
        elif raw_remaining > 0:
            R['localTimeLeftScale'] = scale
    is_lap_session = laps > 0
    elapsed = el() if R['localRaceStarted'] else 0.0
    if (SESSION.get('track') and track and SESSION['track'] != track) or (
            previous_elapsed is not None and elapsed + 5 < previous_elapsed / 1000
            and remaining is not None and remaining > 0):
        reset_session()
        inside.clear()

    session_names = {0: 'Practice', 1: 'Qualifying', 2: 'Race'}
    elapsed_ms = -1 if not R['localRaceStarted'] else int(elapsed * 1000)
    info = dict(version=0, sessionIndex=0, currentSessionIndex=0, sessionCount=1,
                server='Local Assetto Corsa', track=track, trackConfig=sample['track_config'],
                name=session_names.get(session_type, 'Session'), type=session_type,
                duration=C['T'] if remaining is not None and remaining > 0 else 0,
                laps=laps, waitTime=0, ambient=0, road=0,
                weather='', elapsedMS=elapsed_ms,
                timeLeft=None if is_lap_session else remaining)
    info['source'] = 'Local Assetto Corsa'
    previous_sample = R.get('sampleAt')
    delta = max(0.0, min(monotonic_now - previous_sample, 1.0)) if previous_sample else 0.0
    with L:
        SESSION.clear()
        SESSION.update(info)
        SESSION['mode'] = 'laps' if is_lap_session else 'timed'

    register_car(dict(id=car_id, name=sample['player_name'], model=sample['car_model'],
                      connected=True, is_player=True))
    with L:
        player_name = norm_name(sample['player_name'])
        players = sample['active_cars']
        if not isinstance(players, int) or not 1 <= players <= ac_shared_memory.MAX_CARS:
            players = 1
        roster_is_fresh = (R.get('localRosterAtTime') is not None
                           and now - R['localRosterAtTime'] < 5)
        if roster_is_fresh:
            players = R['participants']
        R.update(source='client', lastPacket=now,
                 participants=players, playerCarId=car_id, sampleAt=monotonic_now)
        in_lane = bool(sample.get('in_pit_lane') or sample.get('in_pit'))
        has_fresh_pit_signal = (R.get('localPitAt') is not None
                                and now - R['localPitAt'] <= 2)
        if has_fresh_pit_signal:
            in_lane = bool(R['localPitLane'])
        team = T.get(str(car_id))
        if team:
            completed_laps = sample.get('completed_laps', 0)
            max_completed_laps = min(ac_shared_memory.MAX_LAPS, laps + 1 if laps else
                                     ac_shared_memory.MAX_LAPS)
            if (not isinstance(completed_laps, int) or isinstance(completed_laps, bool)
                    or not 0 <= completed_laps <= max_completed_laps):
                completed_laps = 0
            team['lap'] = completed_laps
            if is_lap_session and R['run']:
                if not in_lane:
                    team['tot'][team['d']] += delta
        if has_fresh_pit_signal:
            inside[car_id] = in_lane
        elif car_id not in inside:
            inside[car_id] = in_lane
        elif inside[car_id] != in_lane:
            if team and R['run']:
                (pit_in if in_lane else pit_out)(team, el())
            inside[car_id] = in_lane


def load_zone():
    try:
        with open(ZONE, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def wait_for_position(car_id, latest_positions, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        position = latest_positions.get(car_id)
        if position and time.monotonic() - position[2] < 2:
            return position[:2]
        time.sleep(0.05)
    raise RuntimeError(
        'AC не прислал свежие координаты этой машины. Для калибровки нужен '
        'Assetto dedicated server с настроенным UDP_PLUGIN_ADDRESS.'
    )


def save_calibration(car_id, radius, latest_positions, done):
    try:
        input(f'Поставьте машину #{car_id} в точку PIT-IN и нажмите Enter... ')
        pit_in_pos = wait_for_position(car_id, latest_positions)
        print(f'PIT-IN записан: x={pit_in_pos[0]:.2f}, z={pit_in_pos[1]:.2f}')
        input(f'Поставьте машину #{car_id} в точку PIT-OUT и нажмите Enter... ')
        pit_out_pos = wait_for_position(car_id, latest_positions)
        zone = {
            'in': {'x': pit_in_pos[0], 'z': pit_in_pos[1], 'r': radius},
            'out': {'x': pit_out_pos[0], 'z': pit_out_pos[1], 'r': radius},
        }
        with open(ZONE, 'w', encoding='utf-8') as f:
            json.dump(zone, f, indent=2)
        print(f'Калибровка записана: {ZONE}')
    except (EOFError, OSError, RuntimeError) as ex:
        print(f'Ошибка калибровки: {ex}')
    finally:
        done.set()


def build_parser():
    parser = argparse.ArgumentParser(description='Assetto Corsa stint timing bridge and pit wall')
    parser.add_argument('--mode', choices=('auto', 'server', 'client'), default='auto',
                        help='auto: server UDP with local shared-memory fallback; client: local player only')
    parser.add_argument('--listen-host', default='0.0.0.0', help='UDP address for server plugin packets')
    parser.add_argument('--listen-port', type=int, default=12000)
    parser.add_argument('--server-host', default='127.0.0.1', help='Assetto server plugin UDP host')
    parser.add_argument('--server-port', type=int, default=11000)
    parser.add_argument('--http-host', default='0.0.0.0')
    parser.add_argument('--http-port', type=int, default=8765)
    parser.add_argument('--calibrate', type=int, metavar='CAR_ID', help='capture PIT-IN and PIT-OUT points')
    parser.add_argument('--pit-radius', type=float, default=5.0)
    parser.add_argument('--demo', action='store_true', help='run the UI without Assetto server data')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.calibrate is not None and args.mode == 'client':
        print('Калибровка доступна только в режиме server: нужны координаты UDP dedicated server.')
        return 2
    if args.calibrate is not None and args.mode == 'auto':
        args.mode = 'server'
    try:
        with open(RACE, encoding='utf-8') as f:
            C.update(normalize_config(json.load(f)))
    except FileNotFoundError:
        pass
    if args.demo and not C['teams'].strip():
        C['teams'] = '0;Demo Team A;Driver A,Driver B\n1;Demo Team B;Driver C,Driver D'
    build()

    udp = None
    if not args.demo and args.mode != 'client':
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            udp.bind((args.listen_host, args.listen_port))
        except OSError as ex:
            udp.close()
            if args.mode == 'auto':
                args.mode = 'client'
                print(f'UDP {args.listen_host}:{args.listen_port} занят ({ex}); продолжаю с локальной телеметрией AC.')
            else:
                print(f'Не удалось занять UDP {args.listen_host}:{args.listen_port}: {ex}')
                print('Проверьте UDP_PLUGIN_ADDRESS в server_cfg.ini и не запущен ли другой UDP-плагин на этом порту.')
                return 2
        else:
            udp.settimeout(0.25)

    try:
        httpd = ThreadingHTTPServer((args.http_host, args.http_port), H)
    except OSError as ex:
        if udp:
            udp.close()
        print(f'Не удалось запустить HTTP на {args.http_host}:{args.http_port}: {ex}')
        print('Возможно, уже запущен старый relay.py. Завершите его и запускайте только run_stintapp.bat.')
        return 2

    http_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    http_thread.start()
    print(f'Pit Wall: http://localhost:{args.http_port}/')
    print(f'Health:   http://localhost:{args.http_port}/health')
    if args.demo:
        R['k'] = 20.0
        R['source'] = 'demo'
        threading.Thread(target=demo, daemon=True).start()
        print('DEMO: симуляция включена; это не данные Assetto Corsa.')
    elif args.calibrate is not None:
        print(f'Калибровка для машины #{args.calibrate}; подключитесь к серверу AC и следуйте подсказкам.')
    elif args.mode == 'client':
        print('AC shared memory: режим локального пилота; серверный UDP не используется.')
    else:
        print(f'AC UDP: слушаю {args.listen_host}:{args.listen_port}, сервер {args.server_host}:{args.server_port}')
        print('Режим auto: если UDP-сервер не отвечает, использую shared memory локальной игры.')
        print('Для остановки нажмите Ctrl+C.')

    zone = None if args.calibrate is not None else load_zone()
    if not args.demo and args.calibrate is None and zone is None:
        print('Автоматический пит-детект не настроен. Запустите run_stintapp.bat --calibrate CAR_ID.')

    inside, latest_positions = {}, {}
    calibration_done = threading.Event()
    if args.calibrate is not None:
        threading.Thread(target=save_calibration,
                         args=(args.calibrate, args.pit_radius, latest_positions, calibration_done),
                         daemon=True).start()

    next_probe, next_car_probe, probe_car_id = 0.0, 0.0, 0
    last_reset_log = 0.0
    last_source_message = None
    server_seen = False
    client_packet_id = None
    client_packet_changed = 0.0
    try:
        while True:
            if args.demo:
                time.sleep(0.25)
                continue
            if server_seen and R['source'] == 'server' and time.time() - R['lastPacket'] > 5:
                print('AC dedicated server UDP отключён; удаляю устаревшее состояние и жду новую сессию.')
                clear_live_session()
                server_seen = False
                inside.clear()
                client_packet_id = None
                client_packet_changed = 0.0
                last_source_message = None
            if args.mode in ('auto', 'client') and not server_seen:
                sample = ac_shared_memory.read()
                if sample:
                    if sample['packet_id'] != client_packet_id:
                        client_packet_id = sample['packet_id']
                        client_packet_changed = time.monotonic()
                    elif sample['status'] == 1:
                        client_packet_changed = time.monotonic()
                    elif sample['status'] == 2 and time.monotonic() - client_packet_changed > 2.5:
                        sample = None
                if sample:
                    apply_local_sample(sample, inside)
                    if last_source_message != 'client':
                        print('AC shared memory подключена: локальный игрок и пит-лейн читаются из игры.')
                        last_source_message = 'client'
                elif last_source_message == 'client':
                    print('AC shared memory отключена или устарела; удаляю данные завершившейся сессии.')
                    clear_live_session()
                    inside.clear()
                    client_packet_id = None
                    client_packet_changed = 0.0
                    last_source_message = None
            if args.mode == 'client':
                time.sleep(0.05)
                continue
            now = time.monotonic()
            if now >= next_probe:
                try:
                    udp.sendto(bytes((ACSP_REALTIMEPOS_INTERVAL,)) + struct.pack('<H', 100),
                               (args.server_host, args.server_port))
                    udp.sendto(bytes((ACSP_GET_SESSION_INFO,)), (args.server_host, args.server_port))
                except OSError as ex:
                    if args.mode == 'server' and time.monotonic() - last_reset_log >= 5:
                        print(f'Нет ответа UDP dedicated server ({ex}); проверяю адрес и порты сервера.')
                        last_reset_log = time.monotonic()
                next_probe = now + 0.25
            if now >= next_car_probe:
                try:
                    udp.sendto(bytes((ACSP_GET_CAR_INFO, probe_car_id)),
                               (args.server_host, args.server_port))
                except OSError as ex:
                    if args.mode == 'server' and time.monotonic() - last_reset_log >= 5:
                        print(f'Не удалось запросить данные машины UDP ({ex}).')
                        last_reset_log = time.monotonic()
                probe_car_id = (probe_car_id + 1) % 32
                next_car_probe = now + 0.1
            try:
                packet, _ = udp.recvfrom(4096)
            except socket.timeout:
                if calibration_done.is_set():
                    break
                continue
            except ConnectionResetError as ex:
                if args.mode == 'server' and time.monotonic() - last_reset_log >= 5:
                    print(f'UDP reset от Windows ({ex}); проверьте, что dedicated server запущен и UDP-порт открыт.')
                    last_reset_log = time.monotonic()
                continue
            try:
                R['lastPacket'] = time.time()
                if args.calibrate is not None and packet[0] == ACSP_CAR_UPDATE and len(packet) >= 14:
                    car_id = packet[1]
                    if car_id == args.calibrate:
                        x, _, z = struct.unpack_from('<3f', packet, 2)
                        latest_positions[car_id] = (x, z, time.monotonic())
                    continue
                handle_packet(packet, zone, inside, latest_positions)
                if packet[0] in (50, 51, 52, 53, 54, 55, 59):
                    R['source'] = 'server'
                    server_seen = True
                    if last_source_message != 'server':
                        print('Получены данные UDP dedicated server: доступны участники сессии.')
                        last_source_message = 'server'
            except (ValueError, struct.error, UnicodeDecodeError) as ex:
                print(f'Пропущен некорректный UDP-пакет {packet[0]}: {ex}')
    except KeyboardInterrupt:
        print('\nОстановка StintAPP...')
    finally:
        if udp:
            udp.close()
        httpd.shutdown()
        httpd.server_close()
        http_thread.join(timeout=2)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
