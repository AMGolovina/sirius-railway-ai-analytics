"""JSONSEQ → CSV, adapted from the user's Downloads/parser.py.

Expands events packets, preserves late columns, excludes the documentation
preamble and respects // inside strings. Public function names are retained.
"""
import argparse
import csv
import json
from pathlib import Path
from tempfile import SpooledTemporaryFile


def _has_separator(path):
    with Path(path).open('rb') as stream:
        return any(b'\x1e' in chunk for chunk in iter(lambda: stream.read(65536), b''))


def stream_json_objects(file_path):
    """Stream objects/packets; malformed telemetry raises instead of vanishing."""
    started = not _has_separator(file_path)
    in_string = escaped = comment = slash = False
    depth, buffer = 0, []
    with Path(file_path).open('r', encoding='utf-8-sig') as stream:
        for chunk in iter(lambda: stream.read(65536), ''):
            for char in chunk:
                if not started:
                    if char == '\x1e':
                        started = True
                    continue
                if comment:
                    if char in '\r\n':
                        comment = False
                        if depth:
                            buffer.append(char)
                    continue
                if in_string:
                    buffer.append(char)
                    if escaped:
                        escaped = False
                    elif char == '\\':
                        escaped = True
                    elif char == '"':
                        in_string = False
                    continue
                if slash:
                    slash = False
                    if char == '/':
                        comment = True
                        continue
                    raise ValueError('Некорректный символ / вне JSON-строки')
                if char == '/':
                    slash = True
                    continue
                if depth == 0:
                    if char in ' \t\r\n\x1e':
                        continue
                    if char != '{':
                        raise ValueError('Ожидался JSON-объект')
                buffer.append(char)
                if char == '"':
                    in_string = True
                elif char in '{[':
                    depth += 1
                elif char in '}]':
                    depth -= 1
                    if depth == 0:
                        yield json.loads(''.join(buffer))
                        buffer = []
    if depth or in_string or slash:
        raise ValueError('JSONSEQ заканчивается незавершённым объектом')


def flatten_record(record, prefix=''):
    """Flatten dictionaries recursively; retain lists as JSON cell values."""
    flat = {}
    for key, value in record.items():
        name = f'{prefix}.{key}' if prefix else key
        if isinstance(value, dict):
            flat.update(flatten_record(value, name))
        elif isinstance(value, list):
            flat[name] = json.dumps(value, ensure_ascii=False)
        else:
            flat[name] = value
    return flat


def telemetry_records(file_path):
    row_id = 0
    for packet_index, packet in enumerate(stream_json_objects(file_path), 1):
        records = packet.get('events', [packet])
        if not isinstance(records, list):
            raise ValueError('Поле events должно быть списком')
        for event_index, record in enumerate(records):
            if not isinstance(record, dict):
                raise ValueError('Событие должно быть JSON-объектом')
            yield {**record, 'source_row_id': row_id, 'source_file': Path(file_path).name,
                   'source_record': packet_index, 'source_event_index': event_index if 'events' in packet else None}
            row_id += 1


def write_records_csv(records, output_path):
    """Shared CLI/dashboard writer: include late fields without holding a log in RAM."""
    headers, known, count = [], set(), 0
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with SpooledTemporaryFile(max_size=2 * 1024 * 1024, mode='w+', encoding='utf-8') as spool:
        for record in records:
            flat = flatten_record(record)
            for key in flat:
                if key not in known:
                    headers.append(key)
                    known.add(key)
            spool.write(json.dumps(flat, ensure_ascii=False) + '\n')
            count += 1
        spool.seek(0)
        temporary = output_path.with_suffix(output_path.suffix + '.tmp')
        try:
            with temporary.open('w', newline='', encoding='utf-8-sig') as stream:
                writer = csv.DictWriter(stream, fieldnames=headers)
                writer.writeheader()
                for line in spool:
                    writer.writerow(json.loads(line))
            temporary.replace(output_path)
        finally:
            temporary.unlink(missing_ok=True)
    return {'path': str(output_path), 'records': count, 'columns': len(headers)}


def convert_to_csv(input_path, output_path, header_scan_limit=50):
    """Compatibility argument retained; scan every row to avoid lost columns."""
    return write_records_csv(telemetry_records(input_path), output_path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Конвертация JSONSEQ в CSV для ИИ-аналитика')
    parser.add_argument('input_path')
    parser.add_argument('output_path')
    args = parser.parse_args()
    result = convert_to_csv(args.input_path, args.output_path)
    print(f"CSV: {result['path']} · {result['records']} записей · {result['columns']} полей")
