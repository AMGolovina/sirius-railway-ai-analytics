"""Programmatic report checks adapted from R1–R6 in the supplied agent.py."""
import re

TIMES = re.compile(r'\b\d{2}:\d{2}:\d{2}\b')
NUMBERS = re.compile(r'(?<![\w])\d+(?:[.,]\d+)?')
SECTION_NAMES = {1: 'Что зарегистрировала система и в какой момент', 2: 'Какие предупреждения были зафиксированы', 3: 'Какие типы торможения применялись',
                 4: 'Как менялись скорость и другие параметры до, во время и после события', 5: 'Чем завершился эпизод', 6: 'Каких сведений не хватает'}


def validate(report, fact_set):
    facts = {f['id']: f for f in fact_set['facts']}
    errors = []
    def error(where, rule, text):
        errors.append({'where': where, 'rule': rule, 'message': text})
    if not isinstance(report, dict) or not isinstance(report.get('statements'), list) or not isinstance(report.get('sections'), list):
        return {'ok': False, 'errors': [{'where': 'всё', 'rule': 'format', 'message': 'Нужны хроника и 6 пунктов'}]}
    if type(report.get('n_moments')) is not int or report['n_moments'] != len(report['statements']):
        error('хроника', 'format', 'n_moments должен совпадать с длиной хроники')
    sections = report['sections']
    if [s.get('n') for s in sections if isinstance(s, dict)] != list(range(1, 7)):
        error('всё', 'format', 'Пункты должны идти от 1 до 6')
    entries = [('момент ' + str(i + 1), s) for i, s in enumerate(report['statements'])]
    for section in sections:
        if not isinstance(section, dict) or not isinstance(section.get('statements'), list) or not section['statements']:
            error('всё', 'format', 'Некорректный пункт')
            continue
        entries.extend((f"пункт {section.get('n')}.{i + 1}", s) for i, s in enumerate(section['statements']))
    if len(report['statements']) > 12 or len(entries) > 26:
        error('всё', 'R6', 'Не больше 12 моментов и 26 утверждений')
    chronology_times = []
    for where, statement in entries:
        if not isinstance(statement, dict) or not isinstance(statement.get('text'), str) or not isinstance(statement.get('facts'), list):
            error(where, 'format', 'Нужны text и facts')
            continue
        text, references = statement['text'], statement['facts']
        if not references or any(not isinstance(ref, str) or ref not in facts for ref in references):
            error(where, 'R1', 'Нет подтверждающих фактов')
            continue
        cited = [facts[ref] for ref in references]
        allowed_times = {t for f in cited for t in [f['t'], f['t_end']]}
        times = TIMES.findall(text)
        if not times or any(t not in allowed_times for t in times):
            error(where, 'R1', 'Время не подтверждено фактами')
        if where.startswith('момент'):
            if not re.match(r'(?i)^на моменте \d{2}:\d{2}:\d{2}', text):
                error(where, 'R1', 'Момент должен начинаться с «на моменте ЧЧ:ММ:СС»')
            chronology_times.append(min(f['time_ms'] for f in cited))
        if len(text) > 330:
            error(where, 'R6', 'Больше 330 символов')
        if re.search(r'\b\w*_(?:\w|\d)+\b', text):
            error(where, 'style', 'Технические имена полей в тексте')
        if re.search(r'[−-]\s*\d|из\s+15|м/с|значени[ея]\s+команд|команд[аы]\s+[+-]?\d', text, re.I):
            error(where, 'R4', 'Значения команд или ускорение запрещены')
        if re.search(r'служебн|стояночн|рекуперац|на рельсовом пути|заметил|растерял|винов|намерен|(?<!без)опасност|столкновение неизбежно', text, re.I):
            error(where, 'R3/R5', 'Утверждение выходит за подтверждаемые сведения')
        permissions = {tag: {v for f in cited for v in f.get(tag, [])} for tag in ['objects', 'causes', 'brakes', 'brakes_neg', 'driver']}
        if re.search(r'причин|из-за|вследствие|по сигналу', text, re.I) and 'причина не установлена' not in text.lower():
            if not permissions['causes'] or not any(c in text.lower() for c in permissions['causes']):
                error(where, 'R2', 'Причина не подтверждена тегами causes')
        for label in ['пешеход', 'автомобиль', '«трамвай»', 'светофор']:
            if label in text.lower() and label not in permissions['objects'] | permissions['causes']:
                error(where, 'R3', 'Объект не подтверждён: ' + label)
        for stem, label in [('механическ', 'механический тормоз'), ('рельсов', 'рельсовый тормоз'), ('экстренн', 'экстренный тормоз'), ('аварийн', 'аварийный тормоз'), ('юз', 'юз')]:
            if stem in text.lower():
                negative = bool(re.search(stem + r'[^.;]*не\s+(?:срабатывал|включ)', text, re.I))
                tag = 'brakes_neg' if negative else 'brakes'
                if label not in permissions[tag]:
                    error(where, 'R3', 'Тип тормоза не подтверждён: ' + label)
        if 'торможение системой' in text.lower() and 'торможение системой' not in permissions['brakes']:
            error(where, 'R3', 'Торможение системой не подтверждено')
        if 'рукояткой водителя' in text.lower() and not permissions['driver']:
            error(where, 'R3', 'Действие водителя не подтверждено')
        if 'педаль безопасности' in text.lower() and 'педаль безопасности' not in permissions['driver']:
            error(where, 'R3', 'Действие с педалью не подтверждено')
        if re.search(r'останов|вагон стоит', text, re.I) and not any(f['kind'] in {'speed', 'outcome', 'stop'} and 0 in f.get('numbers', []) for f in cited):
            error(where, 'R3', 'Остановка не подтверждена скоростью датчиков')
        numbers = [float(n.replace(',', '.')) for n in NUMBERS.findall(TIMES.sub('', text))]
        allowed = {n for f in cited for n in f.get('numbers', [])}
        for a in cited:
            for b in cited:
                allowed.add(round(abs(a['time_ms'] - b['time_ms']) / 1000, 1))
                allowed.add(round(abs(a['end_ms'] - b['time_ms']) / 1000, 1))
        if any(n not in allowed for n in numbers):
            error(where, 'R3', 'Число не подтверждено полями фактов')
    if chronology_times != sorted(chronology_times):
        error('хроника', 'R1', 'Моменты должны идти по времени')
    return {'ok': not errors, 'errors': errors, 'warnings': []}
