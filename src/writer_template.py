"""Rule-based report in the agreed style: one-sentence chronicle «на моменте ЧЧ:ММ:СС …»
merged by seconds, then short answers to the six questions of the task.

Every statement cites fact ids; the validator checks times, numbers, causes,
objects, brake types and driver actions against those facts.
"""
from .validator import SECTION_NAMES

MAX_MOMENTS = 12
MAX_TEXT = 320
BRAKE_LABELS = {'is_mechanical_brake_fb': 'механический', 'is_rail_brake_fb': 'рельсовый',
                'is_emergency_brake_fb': 'экстренный', 'is_crash_brake_fb': 'аварийный'}
# Order of clauses inside one moment: detection → warning → control → system → driver → result.
ORDER = {'object': 0, 'warning': 1, 'event_Warn': 1, 'control': 2, 'system_brake': 3, 'overspeed': 3, 'reaction': 4,
         'driver_brake': 5, 'driver_traction': 5, 'pedal': 5, 'sound': 6, 'skid': 6, 'stop': 8, 'move': 9}
ORDER.update({'flag_on_' + k: 8.5 for k in BRAKE_LABELS})
CHRONICLE = set(ORDER)
# Kinds that may be dropped first when there are too many moments.
MINOR = {'driver_traction', 'control', 'sound', 'move', 'pedal'}


def speeds(fact):
    """Sensor speed at the first and last supporting row (average of sensors 1 and 2)."""
    fields = fact.get('fields', {})
    result = []
    for i in (0, 1):
        values = []
        for key in ('m_speeds_values_1', 'm_speeds_values_2'):
            try:
                values.append(float(fields.get(key, [None, None])[i]))
            except (TypeError, ValueError):
                pass
        result.append(sum(values) / len(values) if values else None)
    return result


def kmh(value):
    if value is None:
        return None
    if value < 0.05:
        return '0'
    return str(round(value)) if value >= 10 else f'{value:.1f}'.replace('.', ',')


def span(fact):
    a, b = speeds(fact)
    if a is None or b is None:
        return ''
    a, b = kmh(a), kmh(b)
    return f' ({a} → {b} км/ч)' if a != b else f' (скорость {a} км/ч)'


def cause(fact):
    return 'причина — ' + ', '.join(fact['causes']) if fact.get('causes') else 'причина не установлена'


def interval(fact):
    return fact['t'] if fact['t'] == fact['t_end'] else fact['t'] + '–' + fact['t_end']


def warn_level(fact):
    text = fact['description']
    return text[text.find('(') + 1:text.rfind(')')] if '(' in text else ''


def clause(fact, repeat=False):
    kind = fact['kind']
    if kind == 'object':
        return fact['description'].rstrip('.')[0].lower() + fact['description'].rstrip('.')[1:]
    if kind == 'warning':
        level = warn_level(fact).split(',')[0]
        return 'предупреждение водителю системой' + (f' ({level})' if level else '')
    if kind == 'event_Warn':
        return 'отдельное событие предупреждения водителю'
    if kind == 'control':
        return 'система взяла управление' if 'Система' in fact['description'] else 'управление передано водителю'
    if kind == 'system_brake':
        return ('повторное применение' if repeat else 'применение') + ' торможения системой' + span(fact) + ', ' + cause(fact)
    if kind == 'driver_brake':
        return 'водитель применил торможение рукояткой' + span(fact)
    if kind == 'driver_traction':
        return 'водитель включил тягу рукояткой'
    if kind == 'overspeed':
        return fact['description'].rstrip('.').replace('Превышение', 'превышение')
    if kind == 'reaction':
        return 'первой затормозила система' if 'система' in fact['description'] else 'первым затормозил водитель рукояткой'
    if kind.startswith('flag_on_'):
        return 'включён ' + BRAKE_LABELS[kind[8:]] + ' тормоз'
    if kind == 'stop':
        return 'остановка трамвая'
    if kind == 'move':
        return 'трамвай снова тронулся'
    if kind == 'pedal':
        return fact['description'].rstrip('.').replace('Водитель', 'водитель')
    if kind == 'sound':
        return 'включён звуковой сигнал'
    if kind == 'skid':
        return 'зарегистрирован юз колёс'
    return fact['description'].rstrip('.')


def first(facts, kind, start=None):
    return next((f for f in facts if f['kind'] == kind and (start is None or f['time_ms'] >= start)), None)


def window(fact_set):
    meta, facts = fact_set.get('meta', {}), fact_set['facts']
    if not facts:
        return 0, 0
    a = meta.get('window_start', meta.get('start', facts[0]['time_ms']))
    b = meta.get('window_end', meta.get('end', facts[-1]['end_ms']))
    return a - 1000, b + 999


def chronicle(facts, a, b):
    chosen = [f for f in facts if f['kind'] in CHRONICLE and a <= f['time_ms'] <= b]
    # Overspeed reaction belongs to the overspeed clause; driver traction is not shown
    # while the system brakes in the same second.
    moments = {}
    for fact in sorted(chosen, key=lambda f: (f['time_ms'], ORDER.get(f['kind'], 7))):
        moments.setdefault(fact['t'], []).append(fact)
    for key in list(moments):
        group = moments[key]
        kinds = {f['kind'] for f in group}
        group = [f for f in group if not (f['kind'] == 'driver_traction' and 'system_brake' in kinds)]
        # Several control switches in one second: keep only the final state.
        controls = [f for f in group if f['kind'] == 'control']
        group = [f for f in group if f['kind'] != 'control'] + controls[-1:]
        moments[key] = sorted(group, key=lambda f: ORDER.get(f['kind'], 7))
    keys = sorted(moments, key=lambda k: moments[k][0]['time_ms'])
    # Too many moments: drop the ones made of minor clauses only, latest first.
    while len(keys) > MAX_MOMENTS:
        minor = [k for k in keys[1:-1] if all(f['kind'] in MINOR for f in moments[k])]
        keys.remove(minor[-1] if minor else keys[-2])
    statements, seen_system = [], False
    for key in keys:
        parts, cited = [], []
        for fact in moments[key]:
            text = clause(fact, repeat=fact['kind'] == 'system_brake' and seen_system)
            seen_system = seen_system or fact['kind'] == 'system_brake'
            if text in parts:
                continue
            candidate = 'на моменте ' + key + ' ' + ', '.join(parts + [text])
            if len(candidate) > MAX_TEXT:
                break
            parts.append(text)
            cited.append(fact['id'])
        if parts:
            statements.append({'text': 'на моменте ' + key + ' ' + ', '.join(parts), 'facts': cited})
    if statements:
        statements[0]['text'] = 'Н' + statements[0]['text'][1:]
    return statements


def item(text, cited):
    text = text[:1].upper() + text[1:]
    return {'text': text, 'facts': list(dict.fromkeys(f['id'] for f in cited if f))}


def section_registered(facts, a, b):
    out = []
    system = first(facts, 'system_brake', a)
    obj = next((f for f in facts if f['kind'] == 'object' and a <= f['time_ms'] <= b), None)
    control = next((f for f in facts if f['kind'] == 'control' and a <= f['time_ms'] <= b and 'Система' in f['description']), None)
    reaction = [f for f in [obj, system, control] if f]
    if reaction:
        t0 = min(f['time_ms'] for f in reaction)
        at = [f for f in reaction if f['time_ms'] == t0]
        parts = []
        lead = at[0]
        o = next((f for f in at if f['kind'] == 'object'), None)
        s = next((f for f in at if f['kind'] == 'system_brake'), None)
        c = next((f for f in at if f['kind'] == 'control'), None)
        v = next((kmh(speeds(f)[0]) for f in [o, s] if f and speeds(f)[0] is not None), None)
        if o:
            parts.append('система распознала ' + o['objects'][0].replace('пешеход', 'пешехода').replace('автомобиль', 'автомобиль').replace('светофор', 'светофор') + (f', скорость {v} км/ч' if v else ''))
        elif s:
            parts.append('первое торможение системой' + (f', скорость {v} км/ч' if v else ''))
        else:
            parts.append('система взяла управление' + (f', скорость {v} км/ч' if v else ''))
        if s:
            parts.append(cause(s))
        if c and (o or s):
            parts.append('управление взяла система')
        out.append(item(lead['t'] + ' — ' + '; '.join(parts) + '.', at))
        backs = [f for f in facts if f['kind'] == 'control' and t0 < f['time_ms'] <= b and 'водителю' in f['description']]
        back = backs[-1] if backs else None
        if back:
            out.append(item(back['t'] + ' — управление вернулось к водителю.', [back]))
    else:
        event = next((f for f in facts if f['kind'].startswith('event_') and f['kind'] != 'event_OverSpeed'), None)
        if event:
            out.append(item(interval(event) + ' — ' + event['description'][0].lower() + event['description'][1:-1] + '; реакции системы (торможение, предупреждение, объект) не зарегистрировано.', [event]))
    return out


def section_warnings(facts, a, b):
    warns = [f for f in facts if f['kind'] == 'warning' and a <= f['time_ms'] <= b]
    events = [f for f in facts if f['kind'] == 'event_Warn' and a - 30000 <= f['time_ms'] <= b + 30000]
    tail = '; отдельное событие предупреждения в ' + events[0]['t'] if events else '; отдельного события предупреждения не было'
    if warns:
        w = warns[0]
        return [item(interval(w) + ' — предупреждение водителю системой (' + warn_level(w) + ')' + tail + '.', [w] + events[:1])]
    edge = [f for f in facts if f['kind'] in {'speed', 'outcome'}]
    if edge:
        when = edge[0]['t'] if edge[0]['t'] == edge[-1]['t'] else f"{edge[0]['t']}–{edge[-1]['t']}"
        return [item(f"{when} — предупреждений водителю на экране не зарегистрировано" + tail + '.', edge[:1] + edge[-1:] + events[:1])]
    return []


def section_brakes(facts, a, b):
    out = []
    systems = [f for f in facts if f['kind'] == 'system_brake' and a <= f['time_ms'] <= b]
    drivers = [f for f in facts if f['kind'] == 'driver_brake' and a <= f['time_ms'] <= b]
    used = set()
    for s in systems[:3]:
        overlap = [d for d in drivers if d['time_ms'] <= s['end_ms'] and d['end_ms'] >= s['time_ms'] and d['id'] not in used]
        text = interval(s) + ' — система тормозила' + span(s) + ', ' + cause(s)
        if overlap:
            text += '; водитель одновременно тормозил рукояткой'
            used.update(d['id'] for d in overlap)
        out.append(item(text + '.', [s] + overlap))
    for d in [d for d in drivers if d['id'] not in used][:max(1, 4 - len(out))]:
        out.append(item(interval(d) + ' — водитель тормозил рукояткой' + span(d) + '.', [d]))
    on = [f for f in facts if f['kind'].startswith('flag_on_') and a <= f['time_ms'] <= b]
    off = [f for f in facts if f['kind'].startswith('flag_off_')]
    parts = []
    for f in on[:2]:
        parts.append(BRAKE_LABELS[f['kind'][8:]].capitalize() + ' тормоз включён в ' + f['t'])
    if off:
        names = [BRAKE_LABELS[f['kind'][9:]] for f in off]
        parts.append(', '.join(names) + (' тормоза не срабатывали' if len(names) > 1 else ' тормоз не срабатывал') + f" ({off[0]['t']}–{off[0]['t_end']})")
    if parts:
        text = '; '.join(parts)
        out.append(item(text[0].upper() + text[1:] + '.', on[:2] + off))
    if not out:
        edge = [f for f in facts if f['kind'] in {'speed', 'outcome'}]
        if edge:
            when = edge[0]['t'] if edge[0]['t'] == edge[-1]['t'] else f"{edge[0]['t']}–{edge[-1]['t']}"
            out.append(item(f"{when} — система и водитель не тормозили.", edge[:1] + edge[-1:]))
    return out


def section_params(facts, a, b):
    points = [f for f in [first(facts, 'speed_before'), first(facts, 'speed'), first(facts, 'outcome')] if f]
    chain, cited = [], []
    values = [(kmh(speeds(f)[0]), f) for f in points if kmh(speeds(f)[0]) is not None]
    # Equal consecutive speeds collapse: keep a value only when it changes (and the last one).
    kept = [p for i, p in enumerate(values) if i == 0 or i == len(values) - 1 or p[0] != values[i - 1][0]]
    if len(kept) == 2 and kept[0][0] == kept[1][0]:
        v, f, g = kept[0][0], kept[0][1], kept[1][1]
        chain.append(f'скорость не менялась: {v} км/ч ({f["t"]}–{g["t"]})' if f['t'] != g['t'] else f'{v} км/ч ({f["t"]})')
        cited += [f, g]
    else:
        for v, f in kept:
            if not chain or not chain[-1].startswith(v + ' км/ч'):
                chain.append(f'{v} км/ч ({f["t"]})')
                cited.append(f)
    distance = next((f for f in facts if f['kind'] == 'distance'), None)
    text = ' → '.join(chain)
    if distance:
        text += ('; ' if text else '') + 'путь ' + distance['description'].split()[-2] + ' м'
        cited.append(distance)
    overs = [f for f in facts if f['kind'] == 'overspeed' and a <= f['time_ms'] <= b]
    if overs:
        text += '; ' + interval(overs[0]) + ' — ' + overs[0]['description'].rstrip('.').lower()
        cited.append(overs[0])
    if not cited:
        return []
    if not chain and not overs:
        text = (distance['t'] + ' — ' if distance else '') + text
    return [item(text + '.', cited)]


def section_result(facts, a, b):
    stop = next((f for f in facts if f['kind'] == 'stop' and a <= f['time_ms'] <= b), None)
    end = first(facts, 'outcome')
    off = [f for f in facts if f['kind'] in {'flag_off_is_emergency_brake_fb', 'flag_off_is_crash_brake_fb'}]
    on = [f for f in facts if f['kind'] in {'flag_on_is_emergency_brake_fb', 'flag_on_is_crash_brake_fb'} and a <= f['time_ms'] <= b]
    if stop:
        who = '; управлял водитель' if 'водитель' in stop['description'] else '; управляла система' if 'система' in stop['description'] else ''
        text, cited = stop['t'] + ' — остановка' + who, [stop]
        move = next((f for f in facts if f['kind'] == 'move' and f['time_ms'] > stop['time_ms']), None)
        if move:
            text += '; снова тронулся в ' + move['t']
            cited.append(move)
    elif end:
        v = kmh(speeds(end)[0])
        who = ', управляет водитель' if 'водителя' in end['description'] else ', управляет система' if 'системы' in end['description'] else ''
        state = 'трамвай стоит' if v == '0' else 'движение продолжается'
        text, cited = end['t'] + ' — ' + state + (f' ({v} км/ч)' if v else '') + who, [end]
    else:
        return []
    if on:
        text += '; ' + ', '.join(BRAKE_LABELS[f['kind'][8:]] for f in on) + ' тормоз включался'
        cited += on
    elif len(off) == 2:
        text += '; экстренный и аварийный тормоз не срабатывали'
        cited += off
    return [item(text + '.', cited)]


TOPICS = ['gap_before', 'distance', 'event_gap', 'time', 'gps', 'loc', 'subsystems', 'sensors', 'gap']


def section_limits(facts, a, b):
    limits = [f for f in facts if f['kind'] == 'limitation']
    rank = lambda f: (TOPICS.index(f.get('topic')) if f.get('topic') in TOPICS else len(TOPICS), f['time_ms'])
    limits.sort(key=rank)
    out = []
    pair = [f for f in limits if f.get('topic') in {'gap_before', 'distance'}]
    if len(pair) == 2:
        g, d = sorted(pair, key=lambda f: TOPICS.index(f['topic']))
        out.append(item(interval(g) + ' — ' + g['description'].rstrip('.').split('; ')[0].replace('Перед первой реакцией данных', 'данных')
                        + ', момент появления объекта неизвестен; ' + d['description'][0].lower() + d['description'][1:], [g, d]))
        limits = [f for f in limits if f not in pair]
    for f in limits[:2 - len(out)]:
        out.append(item(interval(f) + ' — ' + f['description'][0].lower() + f['description'][1:], [f]))
    return out


def write(fact_set):
    facts = fact_set['facts']
    a, b = window(fact_set)
    statements = chronicle(facts, a, b)
    builders = {1: section_registered, 2: section_warnings, 3: section_brakes, 4: section_params, 5: section_result, 6: section_limits}
    sections = []
    budget = 26 - len(statements)
    for n in range(1, 7):
        items = builders[n](facts, a, b)
        items = items[:max(1, min(len(items), budget - (6 - n)))]
        if not items:
            fallback = next((f for f in facts if f['kind'] == 'limitation'), facts[0] if facts else None)
            if fallback is None:
                continue
            items = [item(interval(fallback) + ' — ' + fallback['description'][0].lower() + fallback['description'][1:], [fallback])]
        budget -= len(items)
        sections.append({'n': n, 'statements': items})
    return {'statements': statements, 'n_moments': len(statements), 'sections': sections}


def render(report):
    """Plain-text summary: chronicle in one sentence, then the six answers."""
    chronology = '; '.join(s['text'] for s in report['statements'])
    if chronology and not chronology.endswith('.'):
        chronology += '.'
    lines = [chronology] if chronology else []
    for section in report['sections']:
        texts = [s['text'] for s in section['statements']]
        lines.append(f"{section['n']}. {SECTION_NAMES.get(section['n'], '')}? " + ' '.join(texts))
    return '\n'.join(lines)
