"""Full-row deterministic facts implementing the supplied agent.py rules.

No model sampling is involved in extraction. Grouped facts carry first/last
source IDs, evidence fields, tag permissions and the number of supporting rows.
"""
import math
from datetime import datetime

from .prepare import MOSCOW, number

RULES_VERSION = 'agent-rules-3'
OBJECTS = {'Ped': 'пешеход', 'Pedestrian': 'пешеход', 'Car': 'автомобиль', 'Tram': '«трамвай»', 'TrafficLightSignal': 'светофор'}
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
    return str(round(value)) if value >= 10 else f'{value:.1f}'.replace('.', ',')


def cause_tags(row):
    causes = []
    if row.get('m_danger_obj_act') in {'ActuationAct', 'WarningAct', 'Brake'}:
        causes.append(OBJECTS.get(row.get('goal_obj_type'), 'опасный объект'))
    if row.get('m_trafficlight_act') in {'ActuationAct', 'WarningAct', 'Brake'}:
        causes.append('светофор')
    if row.get('m_speed_limit_act') in {'ActuationAct', 'WarningAct', 'Brake'}:
        causes.append('ограничение скорости')
    target = row.get('event_target')
    targets = {'Ped': 'пешеход', 'Car': 'автомобиль', 'Tram': '«трамвай»', 'TrafficLightSignal': 'светофор', 'TrafficLight': 'светофор', 'SpeedLimit': 'ограничение скорости'}
    if target in targets:
        causes.append(targets[target])
    return sorted(set(causes))


def extract(raw_rows, start=None, end=None):
    """Read every row, preserving all events/transitions in grouped facts."""
    rows = []
    for i, raw in enumerate(raw_rows):
        row = canonical(raw)
        row['_t'] = timestamp(row)
        row['_id'] = int(row.get('source_row_id', i))
        rows.append(row)
    rows.sort(key=lambda r: (r['_t'], r['_id']))
    if not rows:
        return {'meta': {'processed_rows': 0, 'rules_version': RULES_VERSION}, 'facts': []}
    start = rows[0]['_t'] if start is None else start
    end = rows[-1]['_t'] if end is None else end
    core = [r for r in rows if start <= r['_t'] <= end] or rows
    facts = []

    def add(kind, support, text, fields, priority='primary', **tags):
        first, last = support[0], support[-1]
        numbers = set()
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
        facts.append({'kind': kind, 't': clock(first['_t']), 't_end': clock(last['_t']), 'time_ms': first['_t'], 'end_ms': last['_t'],
                      'description': text, 'fields': {k: [first.get(k), last.get(k)] for k in fields}, 'priority': priority,
                      'source_row_ids': list(dict.fromkeys([r['_id'] for r in support] if len(support) <= 3 else [first['_id'], last['_id']])), 'support_count': len(support),
                      'numbers': sorted(numbers), 'objects': tags.get('objects', []), 'causes': tags.get('causes', []),
                      'brakes': tags.get('brakes', []), 'brakes_neg': tags.get('brakes_neg', []), 'driver': tags.get('driver', [])})

    def runs(predicate, gap=15000):
        group = []
        for row in rows:
            if predicate(row):
                if group and row['_t'] - group[-1]['_t'] > gap:
                    yield group
                    group = []
                group.append(row)
            elif group:
                yield group
                group = []
        if group:
            yield group

    speed_fields = ['m_speeds_values_1', 'm_speeds_values_2']
    for event in ['Brake', 'Warn', 'OverSpeed']:
        # Other event streams do not split runs of this particular event type.
        relevant = [r for r in rows if r.get('event_type') == event]
        groups = []
        for row in relevant:
            if not groups or row['_t'] - groups[-1][-1]['_t'] > (15000 if event == 'Brake' else 2000):
                groups.append([])
            groups[-1].append(row)
        for group in groups:
            descriptions = {'Brake': 'Зарегистрировано событие торможения.', 'Warn': 'Зарегистрировано отдельное предупреждение водителю.', 'OverSpeed': 'Зарегистрировано событие превышения скорости; ограничение требует подтверждения.'}
            add('event_' + event, group, descriptions[event], ['event_type'])

    for kind, predicate, base, tags in [
        ('system_brake', lambda r: (number(r.get('m_speed_mode')) or 0) < 0 and r.get('handle') in {'cpilot', 'auto', 'system'}, 'торможение системой', {'brakes': ['торможение системой']}),
        ('driver_brake', lambda r: (number(r.get('m_speed_mode_driver_fb')) or 0) < 0, 'торможение рукояткой водителя', {'brakes': ['торможение рукояткой водителя'], 'driver': ['торможение рукояткой']}),
        ('driver_traction', lambda r: (number(r.get('m_speed_mode_driver_fb')) or 0) > 0, 'тяга рукояткой водителя', {'driver': ['тяга рукояткой']})]:
        for group in runs(predicate):
            causes = sorted({cause for r in group for cause in cause_tags(r)}) if kind == 'system_brake' else []
            a, b = sensor_speed(group[0]), sensor_speed(group[-1])
            text = base.capitalize()
            if a is not None and b is not None:
                text += f' ({speed_text(a)} → {speed_text(b)} км/ч)'
            if kind == 'system_brake':
                text += ', причина — ' + ', '.join(causes) if causes else ', причина не установлена'
            add(kind, group, text + '.', speed_fields + ['m_speed_mode', 'm_speed_mode_driver_fb', 'handle', 'm_danger_obj_act', 'm_trafficlight_act', 'm_speed_limit_act', 'event_target'], causes=causes, **tags)

    for field, label in BRAKES.items():
        for group in runs(lambda r, field=field: truth(r.get(field)) is True):
            add('flag_on_' + field, group, label.capitalize() + ' включён.', [field], brakes=[label])
        # A negative assertion requires known false in EVERY row, not absence.
        if all(truth(r.get(field)) is False for r in rows):
            add('flag_off_' + field, rows, label.capitalize() + ' не срабатывал в наблюдаемом интервале.', [field], brakes_neg=[label])
    for group in runs(lambda r: (number(r.get('m_warn_level')) or 0) > 0):
        peak = max(group, key=lambda r: number(r.get('m_warn_level')) or 0)
        add('warning', [group[0], peak, group[-1]], f"Предупреждение водителю системой, максимальный уровень {int(number(peak['m_warn_level']))}.", ['m_warn_level'])
    for group in runs(lambda r: r.get('goal_obj_type') in OBJECTS):
        # Distinct objects must never be merged into another object's cause.
        for obj in sorted({r['goal_obj_type'] for r in group}):
            support = [r for r in group if r['goal_obj_type'] == obj]
            label = OBJECTS[obj]
            add('object', support, 'Зарегистрирован целевой объект — ' + label + '.', ['goal_obj_type'], objects=[label])
    for previous, row in zip(rows, rows[1:]):
        if row.get('handle') != previous.get('handle') and row.get('handle') in {'driver', 'cpilot', 'auto', 'system'} and previous.get('handle'):
            who = 'водителю' if row['handle'] == 'driver' else 'системе'
            add('control', [row], 'Управление передано ' + who + '.', ['handle'], driver=['управление'] if who == 'водителю' else [])
        old, new = truth(previous.get('is_safety_pedal_turned_on_fb')), truth(row.get('is_safety_pedal_turned_on_fb'))
        if old is not None and new is not None and old != new:
            add('pedal', [row], 'Водитель ' + ('нажал' if new else 'отпустил') + ' педаль безопасности.', ['is_safety_pedal_turned_on_fb'], driver=['педаль безопасности'])
        if row['_t'] - previous['_t'] > 10000:
            add('limitation', [previous, row], 'Между указанными моментами нет записей; непрерывность наблюдений не подтверждена.', ['timestamp'], priority='secondary')
    for group in runs(lambda r: truth(r.get('as_is_skid')) is True):
        add('skid', group, 'Зарегистрирован юз колёс.', ['as_is_skid'], brakes=['юз'])
    for group in runs(lambda r: truth(r.get('is_call_turned_on_fb')) is True):
        add('sound', group, 'Включён звуковой сигнал.', ['is_call_turned_on_fb'])

    # Route overspeed is accepted only on explicitly known, object-free flat
    # goal-speed values, with a >1 km/h excess lasting at least one second.
    allowed_limits = {5, 7, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}
    def overspeed(row):
        actual, limit = sensor_speed(row), number(row.get('goal_speed'))
        return actual is not None and limit in allowed_limits and row.get('goal_obj_type') == 'Unknown' and not cause_tags(row) and actual > limit + 1
    for group in runs(overspeed, gap=6000):
        if group[-1]['_t'] - group[0]['_t'] >= 1000 and len({r.get('goal_speed') for r in group}) == 1:
            limit = number(group[0]['goal_speed'])
            maximum = max(sensor_speed(r) for r in group)
            add('overspeed', group, f'Превышение ограничения {speed_text(limit)} км/ч (до {speed_text(maximum)} км/ч); реакция требует отдельного подтверждения.', speed_fields + ['goal_speed'], causes=['ограничение скорости'])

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
            label = 'торможение ' + label
            add('reaction', [row], 'Первым в окне реакции на превышение зарегистрировано ' + label + '.', [field, 'handle'],
                brakes=[label], driver=[] if system else ['торможение рукояткой'])

    for endpoint, row in enumerate([core[0], core[-1]]):
        speed = sensor_speed(row)
        text = f'Скорость по датчикам {speed_text(speed)} км/ч.' if speed is not None else 'Скорость по датчикам не записана.'
        if endpoint == 1 and speed is not None:
            text += ' ' + ('На последней записи вагон стоит.' if speed == 0 else 'На последней записи движение продолжается.')
        if endpoint == 1 and row.get('handle') in {'driver', 'cpilot', 'auto', 'system'}:
            text += ' Управление у ' + ('водителя.' if row['handle'] == 'driver' else 'системы.')
        add('speed' if endpoint == 0 else 'outcome', [row], text, speed_fields + ['handle'], driver=['управление'] if row.get('handle') == 'driver' else [])
    if any(sensor_speed(r) is None for r in rows):
        add('limitation', [rows[0]], 'Нет полного подтверждения скорости датчиками; скорость GPS не используется для выводов.', speed_fields, priority='secondary')
    local = [r for r in rows if r.get('timestamp_source') == 'Local']
    if local:
        add('limitation', [local[0], local[-1]], 'Время получено не по GPS; временные метки могут быть сдвинуты.', ['timestamp_source'], priority='secondary')
    mismatched = [r for r in rows if sensor_speed(r) is not None and number(r.get('speed')) is not None and abs(sensor_speed(r) - number(r['speed'])) > 5]
    if mismatched:
        add('limitation', [mismatched[0], mismatched[-1]], 'Скорость GPS расходится с датчиками; для выводов использованы датчики.', ['speed'] + speed_fields, priority='secondary')
    loc = [r for r in rows if truth(r.get('is_loc_converged')) is False]
    if loc:
        add('limitation', [loc[0], loc[-1]], 'Локализация не сошлась; координаты и положение на пути ненадёжны.', ['is_loc_converged'], priority='secondary')
    bad = [r for r in rows if any(r.get(k) not in {None, '', 'ProperlyWork'} for k in ['m_danger_obj_status', 'm_trafficlight_status', 'm_speed_limit_status'])]
    if bad:
        add('limitation', [bad[0], bad[-1]], 'Подсистемы не в штатном режиме; состояние требует проверки.', ['m_danger_obj_status', 'm_trafficlight_status', 'm_speed_limit_status'], priority='secondary')
    add('limitation', [core[0]], 'Расстояние до объекта и время до столкновения в доступных полях не подтверждены.', [], priority='secondary')
    facts.sort(key=lambda f: (f['time_ms'], f['kind'], f['end_ms']))
    for i, fact in enumerate(facts, 1):
        fact['id'] = 'F' + str(i)
    return {'meta': {'processed_rows': len(rows), 'start': start, 'end': end, 'rules_version': RULES_VERSION}, 'facts': facts}
