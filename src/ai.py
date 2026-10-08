"""Qwen3 4B CSV analyst via local Ollama, using only the standard library."""
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


class AIError(RuntimeError):
    pass


def load_config(root):
    config = json.loads((Path(root) / 'config/ai.json').read_text(encoding='utf-8'))
    config['base_url'] = os.environ.get('OLLAMA_BASE_URL', config['base_url']).rstrip('/')
    config['model'] = os.environ.get('QWEN_MODEL', config['model'])
    return config


def generation_settings(config, overrides=None):
    settings = dict(config)
    limits = {'temperature': (0.05, 1.5, float), 'top_p': (0.05, 1, float),
              'top_k': (1, 100, int), 'num_predict': (128, 4096, int)}
    for key, original in (overrides or {}).items():
        if key not in limits:
            raise ValueError(f'Неизвестная настройка генерации: {key}')
        low, high, cast = limits[key]
        if isinstance(original, bool):
            raise ValueError(f'Некорректное значение {key}')
        raw = float(original)
        if not math.isfinite(raw) or not low <= raw <= high or (cast is int and not raw.is_integer()):
            raise ValueError(f'{key}: допустимое значение {low}–{high}')
        settings[key] = cast(raw)
    return settings


def request_json(url, payload=None, timeout=5):
    request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None,
                      headers={'Content-Type': 'application/json'})
    try:
        # Keep local CSV data away from environment HTTP proxies.
        with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
            result = json.load(response)
            if result.get('error'):
                raise AIError(str(result['error']))
            return result
    except HTTPError as error:
        raise AIError(f'Ollama вернул HTTP {error.code}. Проверьте модель командой ollama list.') from error
    except (URLError, TimeoutError, OSError) as error:
        raise AIError('Ollama недоступен или истекло время ожидания. Запустите ollama serve и ollama pull qwen3:4b.') from error
    except (ValueError, AttributeError) as error:
        raise AIError('Ollama вернул некорректный ответ.') from error


def connection_status(config):
    try:
        data = request_json(config['base_url'] + '/api/tags', timeout=3)
        models = [item.get('name', item.get('model')) for item in data.get('models', [])]
        ready = config['model'] in models
        return {'ready': ready, 'model': config['model'], 'message': 'Модель готова' if ready else f"Модель не загружена. Выполните ollama pull {config['model']}"}
    except AIError as error:
        return {'ready': False, 'model': config['model'], 'message': str(error)}


def facts_from_csv(csv_path, episode):
    from .facts import extract
    with Path(csv_path).open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    return rows, extract(rows, episode['start'], episode['end'])


def rule_report(fact_set, episode):
    from .writer_template import write, render
    from .validator import validate
    from .facts import RULES_VERSION
    report = write(fact_set)
    validation = validate(report, fact_set)
    if not validation['ok']:
        raise AIError('Не прошёл проверку шаблон правил: ' + str(validation['errors'][:3]))
    return enrich_report(report, fact_set, episode, mode='template', model=None,
                         validation=validation, rules_version=RULES_VERSION)


def enrich_report(report, fact_set, episode, **extra):
    from .writer_template import render
    index = {f['id']: f for f in fact_set['facts']}
    observations = []
    for statement in report['statements']:
        cited = [index[key] for key in statement['facts']]
        fact = cited[0]
        observations.append({'source_row_id': fact['source_row_ids'][0], 'time_ms': fact['time_ms'],
                             'text': statement['text'], 'facts': statement['facts']})
    sections = []
    for section in report['sections']:
        items = []
        for statement in section['statements']:
            fact = index[statement['facts'][0]]
            items.append({**statement, 'time_ms': fact['time_ms'], 'source_row_id': fact['source_row_ids'][0]})
        sections.append({'n': section['n'], 'statements': items})
    limitations = [s['text'] for section in report['sections'] if section['n'] == 6 for s in section['statements']]
    return {'summary': render(report), 'observations': observations, 'sections': sections,
            'limitations': limitations, 'structured_report': report, 'facts': fact_set['facts'],
            'coverage': fact_set['meta'], 'episode_start': episode['start'], 'episode_end': episode['end'],
            'sampling': {'total_rows': fact_set['meta']['processed_rows'], 'sent_rows': fact_set['meta']['processed_rows'], 'sampled': False},
            **extra}


def analyze_csv(csv_path, episode, config):
    """Full-row rules → bounded fact pages → Qwen → validation → fallback.

    Every fact is considered; long intervals are analysed in parts instead of
    silently truncating the data to 80 sampled rows.
    """
    from .facts import RULES_VERSION
    from .validator import validate
    from .writer_template import write
    rows, fact_set = facts_from_csv(csv_path, episode)
    if not rows:
        raise AIError('CSV не содержит записей для разбора')
    source_prompt = (Path(__file__).resolve().parents[1] / 'config/agent_system.txt').read_text(encoding='utf-8')
    source_prompt += '\nФакты извлечены программой из ВСЕХ строк CSV эпизода. Верни только JSON с полями statements, n_moments, sections (пункты 1–6).'
    schema = {
        'type': 'object', 'required': ['statements', 'n_moments', 'sections'],
        'properties': {
            'statements': {'type': 'array', 'items': {'type': 'object', 'required': ['text', 'facts'], 'properties': {'text': {'type': 'string'}, 'facts': {'type': 'array', 'items': {'type': 'string'}}}}},
            'n_moments': {'type': 'integer'},
            'sections': {'type': 'array', 'items': {'type': 'object', 'required': ['n', 'statements'], 'properties': {'n': {'type': 'integer'}, 'statements': {'type': 'array', 'items': {'type': 'object', 'required': ['text', 'facts'], 'properties': {'text': {'type': 'string'}, 'facts': {'type': 'array', 'items': {'type': 'string'}}}}}}}}
        }
    }
    pages, current = [], []
    for fact in fact_set['facts']:
        trial = current + [fact]
        if current and len(json.dumps(trial, ensure_ascii=False)) > config.get('max_fact_chars', 6000):
            pages.append(current)
            current = []
        current.append(fact)
    if current:
        pages.append(current)
    parts, model_unavailable = [], None
    # Original agent.py permits raw rows only in addition to facts. Here the CSV
    # file is read by the analyst, with full facts acting as its evidence index.
    for page_index, facts in enumerate(pages):
        scope = {'meta': fact_set['meta'], 'facts': facts}
        fallback_facts = [next(f for f in fact_set['facts'] if f['kind'] == kind) for kind in ['limitation', 'speed', 'outcome']]
        for fact in fallback_facts:
            if fact['id'] not in {f['id'] for f in scope['facts']}:
                scope['facts'] = scope['facts'] + [fact]
        template = write(scope)
        # The rule draft already passes validation; the model polishes it instead of
        # writing from scratch, so the output keeps the agreed style.
        prompt = ('ЧЕРНОВИК по правилам — сохрани структуру и ссылки на факты, исправь только неточности:\n' + json.dumps(template, ensure_ascii=False)
                  + '\nФайл CSV: ' + Path(csv_path).name + '\nФакты из CSV (часть ' + str(page_index + 1) + ' из ' + str(len(pages)) + '):\n' + json.dumps(scope, ensure_ascii=False))
        messages = [{'role': 'system', 'content': source_prompt}, {'role': 'user', 'content': prompt + '\n/no_think'}]
        accepted, failures, mode = None, [], 'template'
        if model_unavailable is None:
            for _ in range(config.get('max_validation_attempts', 3)):
                payload = {'model': config['model'], 'think': config['think'], 'stream': False, 'format': schema, 'keep_alive': '5m',
                           'options': {key: config[key] for key in ['temperature', 'top_p', 'top_k', 'min_p', 'num_ctx', 'num_predict', 'seed']}, 'messages': messages}
                try:
                    response = request_json(config['base_url'] + '/api/chat', payload, config['timeout_seconds'])
                    content = response.get('message', {}).get('content', '')
                    candidate = json.loads(content)
                    result = validate(candidate, scope)
                    if response.get('done_reason') == 'length':
                        result = {'ok': False, 'errors': [{'rule': 'format', 'message': 'Ответ обрезан лимитом токенов'}]}
                    if result['ok']:
                        accepted, mode = candidate, 'model'
                        break
                    failures.extend(result['errors'])
                    messages = messages[:2] + [{'role': 'assistant', 'content': content},
                                     {'role': 'user', 'content': 'Ошибки проверки: ' + json.dumps(result['errors'][:12], ensure_ascii=False) + '. Исправь и снова сдай отчёт.'}]
                except (ValueError, KeyError, TypeError) as error:
                    failures.append({'rule': 'format', 'message': str(error)})
                    messages.append({'role': 'user', 'content': 'Верни корректный JSON требуемой схемы.'})
                except AIError as error:
                    model_unavailable = str(error)
                    break
        accepted = accepted or template
        validation = validate(accepted, scope)
        if not validation['ok']:
            raise AIError('Ошибка проверки шаблона: ' + str(validation['errors'][:3]))
        part = enrich_report(accepted, scope, episode, mode=mode, model=config['model'] if mode == 'model' else None,
                             validation=validation, replaced_by_template=failures,
                             part=page_index + 1, parts_count=len(pages), rules_version=RULES_VERSION)
        parts.append(part)
    result = rule_report(fact_set, episode)
    result.update({'mode': 'model' if all(p['mode'] == 'model' for p in parts) else 'model+template' if any(p['mode'] == 'model' for p in parts) else 'template',
                   'model': config['model'], 'parts': parts, 'rules_version': RULES_VERSION,
                   'csv_sha256': hashlib.sha256(Path(csv_path).read_bytes()).hexdigest(),
                   'settings': {key: config[key] for key in ['temperature', 'top_p', 'top_k', 'num_predict', 'num_ctx', 'think']}})
    if len(parts) == 1:
        result.update({key: parts[0][key] for key in ['summary', 'observations', 'sections', 'limitations', 'structured_report']})
    if model_unavailable:
        result['model_error'] = model_unavailable
    return result
