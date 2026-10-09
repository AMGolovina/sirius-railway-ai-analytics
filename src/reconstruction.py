"""Episode telemetry and metric GPS projection for the supplied 2D replayer.

Adapted from recon2d.py: rendering lives in JS, original
observations and timestamps remain unchanged, unknown values stay unknown.
"""
import math
from .facts import canonical, sensor_speed, truth, OBJECTS, BRAKES
from .prepare import number

RECONSTRUCTION_FIELDS = ['geo', 'left_turnsignal_on', 'right_turnsignal_on',
                         'light_status', 'traffic_light_color', 'm_trafficlight_fsm_state',
                         'route_id', 'fsm_state', 'course_reverser_pos']


def coordinate(raw):
    lat, lon = number(raw.get('latitude')), number(raw.get('longitude'))
    if lat is None or lon is None:
        geo = str(raw.get('geo') or '').split(',')
        if len(geo) == 2:
            lat, lon = map(number, geo)
    if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180 or (lat == 0 and lon == 0):
        return None
    return lat, lon


def build_reconstruction(rows, episode):
    frames, events = [], []
    previous = None
    for row in rows:
        raw = canonical({**row.get('raw', {}), **row.get('evidence', {})})
        pos = coordinate(raw)
        brake_flags = [truth(raw.get(key)) for key in BRAKES]
        braking = True if True in brake_flags else False if all(v is False for v in brake_flags) else None
        warn = number(raw.get('m_warn_level'))
        warning = warn > 0 if warn is not None else True if row['event'] == 'Warn' else None
        light = raw.get('traffic_light_color') or raw.get('light_status')
        light = str(light).lower() if light is not None else None
        light_color = light if light in {'red', 'yellow', 'green'} else 'unknown'
        frame = {'t': row['t'], 'source_row_id': row['id'], 'ref': row['ref'], 'event': row['event'],
                 'lat': pos[0] if pos else None, 'lon': pos[1] if pos else None,
                 'position': None, 'localization': truth(raw.get('is_loc_converged')),
                 'speed': sensor_speed(raw), 'gps_speed': number(raw.get('speed')), 'warning': warning,
                 'warn_level': warn, 'braking': braking, 'brakes': [label for key, label in BRAKES.items() if truth(raw.get(key)) is True],
                 'system_brake': (number(raw.get('m_speed_mode')) or 0) < 0 and raw.get('handle') in {'cpilot', 'auto', 'system'},
                 'driver_brake': (number(raw.get('m_speed_mode_driver_fb')) or 0) < 0,
                 'left_turn': truth(raw.get('left_turnsignal_on')), 'right_turn': truth(raw.get('right_turnsignal_on')),
                 'object': ({**OBJECTS, 'Vehicle': 'автомобиль'}).get(raw.get('goal_obj_type')), 'light_color': light_color,
                 'light_status': raw.get('m_trafficlight_status'), 'route': row.get('route') or None,
                 'controller': row.get('controller'), 'goal_speed': number(raw.get('goal_speed')),
                 'object_type': raw.get('goal_obj_type'), 'mode': row.get('mode'),
                 'reverser': raw.get('course_reverser_pos'), 'pedal': truth(raw.get('is_safety_pedal_turned_on_fb')),
                 'horn': truth(raw.get('is_call_turned_on_fb')), 'skid': truth(raw.get('as_is_skid')),
                 'feedback': {key: truth(raw.get(key)) for key in BRAKES},
                 'reactions': {key: {'ActuationAct': 2, 'WarningAct': 1, 'Brake': 2, 'No': 0}.get(raw.get(field))
                               for key, field in [('danger', 'm_danger_obj_act'), ('trafficlight', 'm_trafficlight_act'), ('speedlimit', 'm_speed_limit_act')]},
                 'system_action': command_action(raw.get('m_speed_mode'), raw.get('handle') in {'cpilot', 'auto', 'system'}),
                 'driver_action': command_action(raw.get('m_speed_mode_driver_fb')), 'limit': None}

        key = (frame['event'], frame['warning'], frame['braking'], frame['system_brake'], frame['driver_brake'], frame['object'])
        if key != previous and (row['event'] in {'Brake', 'Warn', 'OverSpeed'} or warning or braking or frame['system_brake'] or frame['driver_brake'] or frame['object']):
            tags = [row['event'] if row['event'] != 'Track' else 'Изменение состояния']
            if braking: tags.append('тормозная обратная связь')
            if warning: tags.append('предупреждение')
            if frame['object']: tags.append(frame['object'])
            events.append({'t': row['t'], 'frame': len(frames), 'label': ' · '.join(tags)})
        previous = key
        frames.append(frame)
    valid = [f for f in frames if f['lat'] is not None]
    if valid:
        lat0, lon0 = valid[0]['lat'], valid[0]['lon']
        for f in valid:
            f['position'] = [(f['lon'] - lon0) * 111320 * math.cos(math.radians(lat0)), (f['lat'] - lat0) * 111320]
        xs, ys = [f['position'][0] for f in valid], [f['position'][1] for f in valid]
        bounds = {'min_x': min(xs), 'max_x': max(xs), 'min_y': min(ys), 'max_y': max(ys)}
    else:
        bounds = None
    paths = prepare_paths(frames)
    over = prepare_limits(frames)
    return {'paths': paths, 'over': over, 'gaps': [{'start': a['t'], 'end': b['t']} for a, b in zip(frames, frames[1:]) if b['t'] - a['t'] > 10000], 'episode': {'id': episode['id'], 'start': episode['start'], 'end': episode['end']},
            'frames': frames, 'events': events, 'bounds': bounds,
            'map_origin': {'lat': valid[0]['lat'], 'lon': valid[0]['lon']} if valid else None,
            'coverage': {'records': len(frames), 'gps_records': len(valid)},
            'notes': ['Рельсы и размеры вагона схематичны. Кривая пути сглажена по GPS; движение привязано к датчикам скорости, если они записаны.',
                      'Положение объектов и зона реакции условные: расстояния до объектов в журнале нет.',
                      'При паузе более 10 с линия и плавное перемещение прерываются. Цвет светофора показан только при явно записанном сигнале.']}


def command_action(value, controlled=True):
    n = number(value)
    if n is None:
        return None
    if not controlled:
        return 'inactive'
    return 'brake' if n < 0 else 'traction' if n > 0 else 'neutral'


def prepare_paths(frames):
    """Continuous GPS segments; sensor progress mapped onto a smoothed curve.

    Missing GPS, a data gap or changed localization reliability starts a new
    segment. Source coordinates are never replaced by visual smoothing.
    """
    groups = []
    previous = None
    for index, frame in enumerate(frames):
        frame['path_segment'], frame['s'] = None, None
        if frame['position'] is None:
            previous = None
            continue
        if previous is None or frame['t'] - previous['t'] > 10000 or frame['localization'] != previous['localization']:
            groups.append([])
        groups[-1].append((index, frame))
        previous = frame
    paths = []
    for segment, group in enumerate(groups):
        raw = [f['position'] for _, f in group]
        # Three-point smoothing preserves the two anchors and does not change
        # recorded GPS fields. Single/stationary frames work without a path.
        points = [raw[0]] + [[sum(raw[j][axis] for j in range(i - 1, i + 2)) / 3 for axis in (0, 1)] for i in range(1, len(raw) - 1)] + ([raw[-1]] if len(raw) > 1 else [])
        acc = [0.0]
        for a, b in zip(points, points[1:]):
            acc.append(acc[-1] + math.dist(a, b))
        progress = [0.0]
        complete = all(f['speed'] is not None and f['speed'] >= 0 for _, f in group)
        for (_, a), (_, b) in zip(group, group[1:]):
            speed = ((a['speed'] or 0) + (b['speed'] or 0)) / 2 / 3.6
            progress.append(progress[-1] + speed * max(0, b['t'] - a['t']) / 1000)
        sensor = complete and len(group) > 1
        for i, (_, f) in enumerate(group):
            f['path_segment'] = segment
            f['s'] = (progress[i] / progress[-1] * acc[-1] if progress[-1] else 0) if sensor else acc[i]
        paths.append({'points': points, 'acc': acc, 'length': acc[-1], 'motion': 'sensors' if sensor else 'gps', 'reliable': group[0][1]['localization'] is not False})
    return paths


def prepare_limits(frames):
    """Stable object-free goal speeds and sustained >1 km/h overspeed."""
    allowed = {5, 7, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}
    groups = []
    for frame in frames:
        limit = frame['goal_speed']
        if limit not in allowed or frame['object_type'] != 'Unknown' or frame['reactions']['danger'] not in {None, 0} or frame['reactions']['trafficlight'] not in {None, 0}:
            groups.append([])
            continue
        if not groups or not groups[-1] or groups[-1][-1]['goal_speed'] != limit or frame['t'] - groups[-1][-1]['t'] > 10000:
            groups.append([])
        groups[-1].append(frame)
    for group in groups:
        if group and group[-1]['t'] - group[0]['t'] >= 1000:
            for frame in group:
                frame['limit'] = frame['goal_speed']
    over, group = [], []
    def finish():
        if group and group[-1]['t'] - group[0]['t'] >= 1000:
            over.append({'start': group[0]['t'], 'end': group[-1]['t'], 'limit': group[0]['limit']})
    for frame in frames:
        active = frame['limit'] is not None and frame['speed'] is not None and frame['speed'] > frame['limit'] + 1
        if group and (not active or frame['limit'] != group[-1]['limit'] or frame['t'] - group[-1]['t'] > 10000):
            finish(); group = []
        if active:
            group.append(frame)
    finish()
    return over
