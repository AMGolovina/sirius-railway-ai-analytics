"""Full-row deterministic facts implementing the supplied agent.py rules.

No model sampling is involved in extraction. Grouped facts carry first/last
source IDs, evidence fields, tag permissions and the number of supporting rows.
"""
import math
from datetime import datetime

from .prepare import MOSCOW, number

RULES_VERSION = 'agent-rules-4'
OBJECTS = {'Ped': 'пешеход', 'Pedestrian': 'пешеход', 'Car': 'автомобиль', 'Vehicle': 'автомобиль', 'Tram': '«трамвай»', 'TrafficLightSignal': 'светофор'}
BRAKES = {'is_mechanical_brake_fb': 'механический тормоз', 'is_rail_brake_fb': 'рельсовый тормоз',
          'is_emergency_brake_fb': 'экстренный тормоз', 'is_crash_brake_fb': 'аварийный тормоз'}
ALIASES = {'accelAssistant': 'm_speed_mode', 'accelDriver': 'm_speed_mode_driver_fb', 'controller': 'handle',
           'brakeMech': 'is_mechanical_brake_fb', 'brakeRail': 'is_rail_brake_fb', 'brakeEmergency': 'is_emergency_brake_fb',
           'brakeCrash': 'is_crash_brake_fb', 'pathPos': 'path_pos', 'locConverged': 'is_loc_converged', 'route': 'm_current_route_name'}
ANALYSIS_FIELDS = ['timestamp', 'timestamp_source', 'event_type', 'event_target', 'latitude', 'longitude',
                   'm_speeds_values_1', 'm_speeds_values_2', 'speed', 'course_reverser_pos',
                   *BRAKES, 'is_call_turned_on_fb', 'is_safety_pedal_turned_on_fb', 'goal_speed', 'goal_obj_type',
                   'm_warn_level', 'm_speed_mode', 'm_speed_mode_driver_fb', 'm_danger_obj_act',
                   'm_trafficlight_act', 'm_speed_limit_act', 'handle', 'path_pos', 'm_current_route_name',
                   'is_loc_converged', 'as_is_skid', 'm_danger_obj_status', 'm_trafficlight_status', 'm_speed_limit_status']


def truth(value):
    if value is None or value == '':
        return None
    text = str(value).lower()
    return True if text in {'true', '1'} else False if text in {'false', '0'} else None


def canonical(raw):
    row = dict(raw)
    for old, new in ALIASES.items():
        if new not in row and old in row:
            row[new] = row[old]
    for prefix, field in [('dangObj', 'm_danger_obj_act'), ('trafLight', 'm_trafficlight_act'), ('speedLimit', 'm_speed_limit_act')]:
        if field not in row and prefix + 'RealAct' in row:
            row[field] = 'ActuationAct' if truth(row[prefix + 'RealAct']) else 'No'
    return row


def timestamp(row):
    if '_t' in row:
        return row['_t']
    value = row.get('timestamp') or row.get('date')
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        dt = datetime.strptime(value, '%m/%d/%Y %H:%M:%S')
    return (dt if dt.tzinfo else dt.replace(tzinfo=MOSCOW)).timestamp() * 1000


def clock(t):
    return datetime.fromtimestamp(t / 1000, MOSCOW).strftime('%H:%M:%S')


def sensor_speed(row):
    speeds = [number(row.get(key)) for key in ['m_speeds_values_1', 'm_speeds_values_2']]
    values = [v for v in speeds if v is not None]
    return sum(values) / len(values) if values else None


def speed_text(value):
    if value is None:
        return None
    if value < 0.05:
        return '0'
    return str(round(value)) if value >= 10 else f'{value:.1f}'.replace('.', ',')


def cause_tags(row):
    causes = []
    if row.get('m_danger_obj_act') in {'ActuationAct', 'WarningAct', 'Brake'}:
        obj = row.get('goal_obj_type')
        causes.append(OBJECTS[obj] if obj in OBJECTS and obj != 'TrafficLightSignal' else 'опасный объект')
    if row.get('m_trafficlight_act') in {'ActuationAct', 'WarningAct', 'Brake'}:
        causes.append('светофор')
    if row.get('m_speed_limit_act') in {'ActuationAct', 'WarningAct', 'Brake'}:
        causes.append('ограничение скорости')
    target = row.get('event_target')
    targets = {'Ped': 'пешеход', 'Pedestrian': 'пешеход', 'Car': 'автомобиль', 'Vehicle': 'автомобиль', 'Tram': '«трамвай»', 'TrafficLightSignal': 'светофор', 'TrafficLight': 'светофор', 'SpeedLimit': 'ограничение скорости', 'ZoneSpeedLimit': 'ограничение скорости', 'Obstacle': 'препятствие'}
    if target in targets:
        causes.append(targets[target])
    return sorted(set(causes))


CONTROLLERS = {'driver', 'cpilot', 'auto', 'system'}


def extract(raw_rows, start=None, end=None):
    """Read every row, preserving all events/transitions in grouped facts.

    Track telemetry is written with a delay; next to events (±3 s) it repeats an
    older state, so near events the state is taken from event rows only.
    """
    all_rows = []
    for i, raw in enumerate(raw_rows):
        row = canonical(raw)
        row['_t'] = timestamp(row)
        row['_id'] = int(row.get('source_row_id', i))
        all_rows.append(row)
    all_rows.sort(key=lambda r: (r['_t'], r['_id']))
    if not all_rows:
        return {'meta': {'processed_rows': 0, 'rules_version': RULES_VERSION}, 'facts': []}
    start = all_rows[0]['_t'] if start is None else start
    end = all_rows[-1]['_t'] if end is None else end
    event_times = [r['_t'] for r in all_rows if r.get('event_type') not in {None, '', 'Track'}]
    rows, top, top_t = [], None, None
    for r in all_rows:
        pos = number(r.get('path_pos'))
        if r.get('event_type') == 'Track' and pos is not None and top is not None and r['_t'] - top_t < 10000 and pos < top - 0.5:
            continue  # stale Track record: position behind the already observed one
        if pos is not None and (top is None or pos >= top or r['_t'] - top_t >= 10000):
            top, top_t = pos, r['_t']
        rows.append(r)
    core = [r for r in rows if start <= r['_t'] <= end] or [r for r in all_rows if start <= r['_t'] <= end] or rows
    facts = []

    def add(kind, support, text, fields, priority='primary', topic=None, **tags):
        first, last = support[0], support[-1]
        numbers = set(tags.pop('extra_numbers', []))
        number_rows = support if len(support) <= 3 else [first, last]
        for row in number_rows:
            for key in fields:
                if key not in {'m_speed_mode', 'm_speed_mode_driver_fb'}:
                    n = number(row.get(key))
                    if n is not None:
                        numbers.update([round(n), round(n, 1)])
            s = sensor_speed(row)
            if s is not None:
                numbers.update([round(s), round(s, 1)])
        speeds = [sensor_speed(r) for r in support]
        speeds = [s for s in speeds if s is not None]
        if speeds:
            for s in [min(speeds), max(speeds)]:
                numbers.update([round(s), round(s, 1)])
        fact = {'kind': kind, 't': clock(first['_t']), 't_end': clock(last['_t']), 'time_ms': first['_t'], 'end_ms': last['_t'],
                'description': text, 'fields': {k: [first.get(k), last.get(k)] for k in fields}, 'priority': priority,
                'source_row_ids': list(dict.fromkeys([r['_id'] for r in support] if len(support) <= 3 else [first['_id'], last['_id']])), 'support_count': len(support),
                'numbers': sorted(numbers), 'objects': tags.get('objects', []), 'causes': tags.get('causes', []),
                'brakes': tags.get('brakes', []), 'brakes_neg': tags.get('brakes_neg', []), 'driver': tags.get('driver', [])}
        if topic:
            fact['topic'] = topic
        facts.append(fact)

    def runs(predicate, gap=15000, key=None, tolerate=1200):
        """Continuous runs; short (<= tolerate ms) interruptions do not split a run,
        a change of a non-empty key (e.g. cause) does."""
        group, group_key, miss = [], None, None
        for row in rows:
            if predicate(row):
                k = key(row) if key else None
                if group and (row['_t'] - group[-1]['_t'] > gap or (miss is not None and row['_t'] - miss > tolerate)
                              or (k and group_key and not set(k) & set(group_key))):
                    yield group
                    group, group_key = [], None
                group.append(row)
                group_key = k or group_key
                miss = None
            elif group and miss is None:
                miss = row['_t']
        if group:
            yield group

    def speed_span(group):
        a, b = sensor_speed(group[0]), sensor_speed(group[-1])
        return f' ({speed_text(a)} → {speed_text(b)} км/ч)' if a is not None and b is not None else ''

    speed_fields = ['m_speeds_values_1', 'm_speeds_values_2']
    for event in ['Brake', 'Warn', 'OverSpeed']:
        # Other event streams do not split runs of this particular event type.
        relevant = [r for r in all_rows if r.get('event_type') == event]
        groups = []
        for row in relevant:
            if not groups or row['_t'] - groups[-1][-1]['_t'] > (15000 if event == 'Brake' else 2000):
                groups.append([])
            groups[-1].append(row)
        for group in groups:
            descriptions = {'Brake': 'Зарегистрировано событие торможения.', 'Warn': 'Зарегистрировано отдельное событие предупреждения водителю.', 'OverSpeed': 'Зарегистрировано событие превышения скорости; ограничение требует подтверждения.'}
            add('event_' + event, group, descriptions[event], ['event_type'], priority='primary' if event != 'OverSpeed' else 'secondary')

    system_rows = lambda r: (number(r.get('m_speed_mode')) or 0) < 0 and r.get('handle') in {'cpilot', 'auto', 'system'}
    for group in runs(system_rows, key=lambda r: tuple(cause_tags(r))):
        counts = {}
        for r in group:
            for cause in cause_tags(r):
                counts[cause] = counts.get(cause, 0) + 1
        # Dominant causes only: a single row with a side signal is not a cause of the whole run.
        causes = sorted(c for c, n in counts.items() if n >= max(1, 0.3 * len(group)) or n == max(counts.values()))
        text = 'Торможение системой' + speed_span(group) + (', причина — ' + ', '.join(causes) if causes else ', причина не установлена') + '.'
        add('system_brake', group, text, speed_fields + ['handle', 'm_danger_obj_act', 'm_trafficlight_act', 'm_speed_limit_act', 'event_target'],
            causes=causes, brakes=['торможение системой'])
    for kind, predicate, base, tags in [
            ('driver_brake', lambda r: (number(r.get('m_speed_mode_driver_fb')) or 0) < 0, 'Торможение рукояткой водителя', {'brakes': ['торможение рукояткой водителя'], 'driver': ['торможение рукояткой']}),
            ('driver_traction', lambda r: (number(r.get('m_speed_mode_driver_fb')) or 0) > 0, 'Тяга рукояткой водителя', {'driver': ['тяга рукояткой']})]:
        for group in runs(predicate):
            add(kind, group, base + speed_span(group) + '.', speed_fields + ['handle'], **tags)

    for field, label in BRAKES.items():
        for group in runs(lambda r, field=field: truth(r.get(field)) is True):
            add('flag_on_' + field, group, label.capitalize() + ' включён.', [field], brakes=[label])
        # A negative assertion requires known false in EVERY row, not absence.
        if all(truth(r.get(field)) is False for r in all_rows):
            add('flag_off_' + field, all_rows, label.capitalize() + ' не срабатывал в наблюдаемом интервале.', [field], brakes_neg=[label])
    for group in runs(lambda r: (number(r.get('m_warn_level')) or 0) > 0):
        peak = max(group, key=lambda r: number(r.get('m_warn_level')) or 0)
        first_level, top = int(number(group[0]['m_warn_level'])), int(number(peak['m_warn_level']))
        level = f'уровень {first_level}' + (f', максимум {top}' if top != first_level else '')
        add('warning', [group[0], peak, group[-1]], f'Предупреждение водителю системой ({level}).', ['m_warn_level'])
    for group in runs(lambda r: r.get('goal_obj_type') in OBJECTS, key=lambda r: r.get('goal_obj_type')):
        obj = group[0]['goal_obj_type']
        label = OBJECTS[obj]
        speed = sensor_speed(group[0])
        at = f' (скорость {speed_text(speed)} км/ч)' if speed is not None else ''
        text = ('Обнаружен светофор' if obj == 'TrafficLightSignal' else 'Обнаружен опасный объект — ' + label) + at + '.'
        add('object', group, text, speed_fields + ['goal_obj_type'], objects=[label])

    known = None
    for previous, row in zip(rows, rows[1:]):
        if row.get('handle') in CONTROLLERS:
            if known is not None and row['handle'] != known and (row['handle'] == 'driver') != (known == 'driver'):
                text = 'Управление передано водителю.' if row['handle'] == 'driver' else 'Система взяла управление.'
                add('control', [row], text, ['handle'], driver=['управление'] if row['handle'] == 'driver' else [])
            known = row['handle']
        old, new = truth(previous.get('is_safety_pedal_turned_on_fb')), truth(row.get('is_safety_pedal_turned_on_fb'))
        if old is not None and new is not None and old != new:
            add('pedal', [row], 'Водитель ' + ('нажал' if new else 'отпустил') + ' педаль безопасности.', ['is_safety_pedal_turned_on_fb'], driver=['педаль безопасности'])
    for previous, row in zip(all_rows, all_rows[1:]):
        if row['_t'] - previous['_t'] > 10000:
            add('limitation', [previous, row], 'Между указанными моментами нет записей; непрерывность наблюдений не подтверждена.', ['timestamp'], priority='secondary', topic='gap')
    for group in runs(lambda r: truth(r.get('as_is_skid')) is True):
        add('skid', group, 'Зарегистрирован юз колёс.', ['as_is_skid'], brakes=['юз'], priority='secondary')
    for group in runs(lambda r: truth(r.get('is_call_turned_on_fb')) is True):
        add('sound', group, 'Включён звуковой сигнал.', ['is_call_turned_on_fb'])

    # Stops and moving off: sensor speed reaches zero after movement and back.
    moving = None
    for row in rows:
        speed = sensor_speed(row)
        if speed is None:
            continue
        if speed < 0.05 and moving:
            who = {'driver': '; управлял водитель', 'cpilot': '; управляла система', 'auto': '; управляла система', 'system': '; управляла система'}.get(row.get('handle'), '')
            add('stop', [row], 'Остановка трамвая (скорость 0 км/ч)' + who + '.', speed_fields + ['handle'], driver=['управление'] if row.get('handle') == 'driver' else [])
        elif speed >= 0.5 and moving is False:
            add('move', [row], f'Трамвай снова тронулся ({speed_text(speed)} км/ч).', speed_fields)
        moving = speed >= 0.5 if speed >= 0.5 or speed < 0.05 else moving
    # The episode lasts while braking that overlaps it continues, and up to a stop
    # that follows within 30 s.
    last = core[-1]['_t']
    for f in sorted([f for f in facts if f['kind'] in {'system_brake', 'driver_brake'}], key=lambda f: f['time_ms']):
        if f['time_ms'] <= last + 1000 and f['end_ms'] > last:
            last = f['end_ms']
    stops_after = [f for f in facts if f['kind'] == 'stop' and f['time_ms'] >= core[0]['_t']]
    window_end = stops_after[0]['time_ms'] if stops_after and stops_after[0]['time_ms'] <= last + 30000 else last
    window = [r for r in rows if core[0]['_t'] <= r['_t'] <= window_end] or core

    # Route overspeed is accepted only on explicitly known, object-free flat
    # goal-speed values, with a >1 km/h excess lasting at least one second.
    allowed_limits = {5, 7, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}
    def overspeed(row):
        actual, limit = sensor_speed(row), number(row.get('goal_speed'))
        return actual is not None and limit in allowed_limits and row.get('goal_obj_type') in {None, '', 'Unknown'} and not cause_tags(row) and actual > limit + 1
    for group in runs(overspeed, gap=6000):
        if group[-1]['_t'] - group[0]['_t'] >= 1000 and len({r.get('goal_speed') for r in group}) == 1:
            limit = number(group[0]['goal_speed'])
            maximum = max(sensor_speed(r) for r in group)
            add('overspeed', group, f'Превышение ограничения {speed_text(limit)} км/ч (до {speed_text(maximum)} км/ч).', speed_fields + ['goal_speed'], causes=['ограничение скорости'])

    # First observed braking onset during overspeed and the following 3 s.
    for over in [f for f in facts if f['kind'] == 'overspeed']:
        candidates = []
        for previous, row in zip(rows, rows[1:]):
            if not over['time_ms'] <= row['_t'] <= over['end_ms'] + 3000:
                continue
            for field, label, system in [('m_speed_mode', 'системой', True), ('m_speed_mode_driver_fb', 'рукояткой водителя', False)]:
                before, now = number(previous.get(field)), number(row.get(field))
                if before is not None and now is not None and before >= 0 > now and (not system or row.get('handle') in {'cpilot', 'auto', 'system'}):
                    candidates.append((row, field, label, system))
        if candidates:
            row, field, label, system = min(candidates, key=lambda item: item[0]['_t'])
            text = 'На превышение первой затормозила система.' if system else 'На превышение первым затормозил водитель рукояткой.'
            add('reaction', [row], text, [field, 'handle'], brakes=['торможение ' + label], driver=[] if system else ['торможение рукояткой'])

    lead = min(core[0]['_t'], start) - 2000
    before = [r for r in rows if r['_t'] < lead and sensor_speed(r) is not None]
    if before:
        add('speed_before', [before[-1]], f'Скорость до эпизода {speed_text(sensor_speed(before[-1]))} км/ч.', speed_fields)
    previous_state = [r for r in rows if r['_t'] < lead]
    if previous_state and core[0]['_t'] - previous_state[-1]['_t'] > 3000:
        pause = (core[0]['_t'] - previous_state[-1]['_t']) / 1000
        add('limitation', [previous_state[-1], core[0]], f'Перед первой реакцией данных нет {pause:.1f} с; момент появления объекта неизвестен.'.replace('.', ',', 1),
            ['timestamp'], priority='secondary', topic='gap_before', extra_numbers=[round(pause, 1)])
    if len(event_times) >= 2:
        state = [r for r in rows if core[0]['_t'] <= r['_t'] <= window[-1]['_t'] + 10000 and r.get('event_type') not in {None, '', 'Track'}]
        state = state[:next((i + 1 for i, r in enumerate(state) if r['_t'] > window[-1]['_t']), len(state))]
        for previous, row in zip(state, state[1:]):
            if 5000 < row['_t'] - previous['_t'] <= 10000:
                pause = (row['_t'] - previous['_t']) / 1000
                add('limitation', [previous, row], f'{pause:.1f} с без событий; есть только редкие записи движения.'.replace('.', ',', 1),
                    ['timestamp'], priority='secondary', topic='event_gap', extra_numbers=[round(pause, 1)])

    for endpoint, row in enumerate([core[0], window[-1]]):
        speed = sensor_speed(row)
        text = f'Скорость по датчикам {speed_text(speed)} км/ч.' if speed is not None else 'Скорость по датчикам не записана.'
        if endpoint == 1 and speed is not None:
            text += ' ' + ('Трамвай стоит.' if speed < 0.05 else 'Движение продолжается.')
        if endpoint == 1 and row.get('handle') in CONTROLLERS:
            text += ' Управление у ' + ('водителя.' if row['handle'] == 'driver' else 'системы.')
        add('speed' if endpoint == 0 else 'outcome', [row], text, speed_fields + ['handle'], driver=['управление'] if row.get('handle') == 'driver' else [])
    path = [(r['_t'], number(r.get('path_pos'))) for r in window if number(r.get('path_pos')) is not None]
    if len(path) > 1 and all(b[1] >= a[1] for a, b in zip(path, path[1:])) and path[-1][1] > path[0][1]:
        meters = round(path[-1][1] - path[0][1])
        support = [r for r in window if number(r.get('path_pos')) is not None]
        add('distance', [support[0], support[-1]], f'Пройденный путь {meters} м.', [], priority='secondary', extra_numbers=[meters])
    if any(sensor_speed(r) is None for r in all_rows):
        add('limitation', [all_rows[0]], 'Нет полного подтверждения скорости датчиками; скорость GPS не используется для выводов.', speed_fields, priority='secondary', topic='sensors')
    local = [r for r in all_rows if r.get('timestamp_source') == 'Local']
    if local:
        add('limitation', [local[0], local[-1]], 'Время получено не по GPS; временные метки могут быть сдвинуты.', ['timestamp_source'], priority='secondary', topic='time')
    mismatched = [r for r in all_rows if sensor_speed(r) is not None and number(r.get('speed')) is not None and abs(sensor_speed(r) - number(r['speed'])) > 5]
    if mismatched:
        add('limitation', [mismatched[0], mismatched[-1]], 'Скорость GPS расходится с датчиками; для выводов использованы датчики.', ['speed'] + speed_fields, priority='secondary', topic='gps')
    loc = [r for r in all_rows if truth(r.get('is_loc_converged')) is False]
    if loc:
        add('limitation', [loc[0], loc[-1]], 'Локализация не сошлась; координаты и положение на пути ненадёжны.', ['is_loc_converged'], priority='secondary', topic='loc')
    bad = [r for r in all_rows if any(r.get(k) not in {None, '', 'ProperlyWork'} for k in ['m_danger_obj_status', 'm_trafficlight_status', 'm_speed_limit_status'])]
    if bad:
        add('limitation', [bad[0], bad[-1]], 'Подсистемы не в штатном режиме; состояние требует проверки.', ['m_danger_obj_status', 'm_trafficlight_status', 'm_speed_limit_status'], priority='secondary', topic='subsystems')
    add('limitation', [core[0]], 'Нет расстояния до объекта и времени до столкновения.', [], priority='secondary', topic='distance')
    facts.sort(key=lambda f: (f['time_ms'], f['kind'], f['end_ms']))
    for i, fact in enumerate(facts, 1):
        fact['id'] = 'F' + str(i)
    return {'meta': {'processed_rows': len(all_rows), 'start': start, 'end': end, 'window_start': core[0]['_t'], 'window_end': window[-1]['_t'],
                     'rules_version': RULES_VERSION}, 'facts': facts}
