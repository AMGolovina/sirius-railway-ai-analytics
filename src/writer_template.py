"""Evidence-based fallback with an explicit template provenance."""
from .validator import SECTION_NAMES


def statement(fact, chronology=False):
    time = fact['t'] if fact['t'] == fact['t_end'] else fact['t'] + '–' + fact['t_end']
    prefix = 'На моменте ' + fact['t'] if chronology else time
    text = prefix + ' — ' + fact['description']
    return {'text': text, 'facts': [fact['id']]}


def write(fact_set):
    facts = fact_set['facts']
    chronology = [f for f in facts if f['kind'] in {'object', 'warning', 'control', 'system_brake', 'driver_brake', 'pedal', 'event_Brake', 'event_Warn', 'overspeed', 'reaction'}]
    order = {'object': 0, 'warning': 1, 'event_Warn': 1, 'control': 2, 'event_Brake': 3, 'system_brake': 3, 'driver_brake': 4, 'pedal': 4}
    chronology = sorted(chronology, key=lambda f: (f['time_ms'], order.get(f['kind'], 5)))[:12]
    categories = {1: {'object', 'control', 'event_Brake'}, 2: {'warning', 'event_Warn'},
                  3: {'system_brake', 'driver_brake', *[f['kind'] for f in facts if f['kind'].startswith('flag_')]},
                  4: {'speed', 'outcome', 'overspeed'}, 5: {'outcome', 'reaction'}, 6: {'limitation'}}
    sections = []
    for n in range(1, 7):
        chosen = [f for f in facts if f['kind'] in categories[n]]
        # 12 chronology + at most 14 section assertions = the source limit of 26.
        limit = 4 if n == 3 else 2
        if not chosen:
            chosen = [next(f for f in facts if f['kind'] == 'limitation')]
        sections.append({'n': n, 'statements': [statement(f) for f in chosen[:limit]]})
    return {'statements': [statement(f, True) for f in chronology], 'n_moments': len(chronology), 'sections': sections}


def render(report):
    chronology = '; '.join(s['text'] for s in report['statements'])
    return chronology or '; '.join(s['text'] for section in report['sections'] for s in section['statements'])
