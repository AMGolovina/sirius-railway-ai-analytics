"""Episode telemetry and metric GPS projection for the supplied 2D replayer.

Adapted from gemini-code-1791465971044.py: rendering lives in JS, original
observations and timestamps remain unchanged, unknown values stay unknown.
"""
import math
from .facts import canonical, sensor_speed, truth, OBJECTS, BRAKES
from .prepare import number

RECONSTRUCTION_FIELDS = ['geo', 'left_turnsignal_on', 'right_turnsignal_on',
                         'light_status', 'traffic_light_color', 'm_trafficlight_fsm_state',
                         'route_id']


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
                 'object': OBJECTS.get(raw.get('goal_obj_type')), 'light_color': light_color,
                 'light_status': raw.get('m_trafficlight_status'), 'route': row.get('route') or None,
                 'controller': row.get('controller')}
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
    return {'episode': {'id': episode['id'], 'start': episode['start'], 'end': episode['end']},
            'frames': frames, 'events': events, 'bounds': bounds,
            'coverage': {'records': len(frames), 'gps_records': len(valid)},
            'notes': ['Траектория построена по записанным GPS-координатам, без карты местности.',
                      'Положение обнаруженного объекта не записано: значок показан отдельно от траектории.',
                      'При паузе более 10 с линия и плавное перемещение прерываются. Цвет светофора показан только при явно записанном сигнале.']}
