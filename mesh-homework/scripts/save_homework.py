"""Save observed homework as Markdown using only the standard library."""
import argparse
import datetime as dt
import json
from pathlib import Path
import shutil
from urllib.parse import parse_qsl, urlsplit


def cell(value, *, legacy=False):
    text = str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    for symbol in ('|' if legacy else '|[]\\`'):
        text = text.replace(symbol, f'&#{ord(symbol)};')
    return text.replace('\r', '').replace('\n', '<br>')


def sensitive_link(parsed):
    sensitive = {'token', 'accesstoken', 'refreshtoken', 'idtoken', 'sig', 'signature',
                 'key', 'apikey', 'auth', 'authorization', 'password', 'secret', 'code',
                 'xamzcredential', 'xamzsignature', 'xamzsecuritytoken', 'xgoogsignature'}
    for field in (parsed.query, parsed.fragment, parsed.fragment.partition('?')[2]):
        for key, _ in parse_qsl(field, keep_blank_values=True):
            if key.lower().replace('-', '').replace('_', '') in sensitive:
                return True
    return False


def save(data, folder):
    start = dt.date.fromisoformat(data['week_start'])
    if start.weekday() != 0:
        raise ValueError('week_start must be Monday')
    days = {start + dt.timedelta(days=i) for i in range(7)}
    checked = {dt.date.fromisoformat(v) for v in data['checked_days']}
    if not checked.issubset(days):
        raise ValueError('Checked day outside requested week')
    complete = data['complete']
    if not isinstance(complete, bool) or (complete and checked != days):
        raise ValueError('A complete report requires all seven days to be checked')
    child = data['child'].strip()
    if not child:
        raise ValueError('Child profile is required')
    rows = []
    for task in data['tasks']:
        due = dt.date.fromisoformat(task['due'])
        if due not in days or due not in checked:
            raise ValueError('Task date must be in a checked day of the week')
        if not task['subject'].strip() or not task['text'].strip():
            raise ValueError('Subject and assignment text are required')
        materials = []
        for item in task.get('materials', []):
            title, url = item['title'], item.get('url', '')
            if url:
                parsed = urlsplit(url)
                if parsed.scheme not in ('https', 'http') or not parsed.hostname:
                    raise ValueError('Material links must be HTTP(S) URLs')
                if parsed.username is not None or sensitive_link(parsed):
                    materials.append(cell(title))
                    continue
                url = url.replace(' ', '%20').replace('<', '%3C').replace('>', '%3E').replace('|', '%7C').replace('\n', '').replace('\r', '')
                label = cell(title)
                materials.append('[' + label + '](<' + url + '>)')
            else:
                materials.append(cell(title))
        rows.append((due, task['subject'], '| ' + ' | '.join([cell(due.isoformat()), cell(task['subject']), cell(task['text']), cell(task.get('status', 'Не указан')), '<br>'.join(materials) or '—']) + ' |'))
    end = start + dt.timedelta(days=6)
    marker = '<!-- mesh-homework:complete=' + str(complete).lower() + ' -->'
    lines = ['# Домашние задания', '', marker, '', '**Ребёнок:** ' + cell(child), '**Период сдачи:** ' + str(start) + ' — ' + str(end), '**Собрано:** ' + dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), '**Источник:** https://school.mos.ru/diary/homeworks/homeworks', '**Проверено дней:** ' + str(len(checked)) + '/7', '**Заданий:** ' + str(len(rows)), '']
    if not complete:
        missing = ', '.join(map(str, sorted(days - checked)))
        reason = 'Не проверены даты: ' + missing if missing else 'Все даты просмотрены, но полноту заданий подтвердить не удалось.'
        lines += ['> НЕПОЛНЫЙ ОТЧЁТ. ' + reason, '']
    lines += ['| Дата сдачи | Предмет | Задание | Статус | Материалы |', '|---|---|---|---|---|']
    lines += [row[2] for row in sorted(rows, key=lambda r: (r[0], r[1]))]
    if not rows:
        lines += ['', 'На проверенных датах задания не обнаружены.' if checked else 'Задания не проверены.']
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    name = 'Homework_' + str(start) + '_' + str(end)
    target = folder / (name + '.md')
    child_headers = {'**Ребёнок:** ' + cell(child, legacy=old) for old in (True, False)}

    def check_child(path):
        if not path.exists():
            return
        header = path.read_text('utf-8').splitlines()
        if len(header) < 5 or header[4] not in child_headers:
            raise ValueError('This folder already contains a report for another child; select a separate folder')

    check_child(target)
    if target.exists() and not complete and '<!-- mesh-homework:complete=true -->' in target.read_text('utf-8'):
        target = folder / (name + '_partial.md')
        check_child(target)
    if target.exists():
        stamp = dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        shutil.copy2(target, target.with_name(target.name + '.' + stamp + '.bak'))
    import tempfile
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=folder, prefix='homework-', suffix='.tmp', delete=False) as stream:
        stream.write('\n'.join(lines) + '\n')
        temporary = Path(stream.name)
    try:
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    print(save(json.loads(args.input.read_text('utf-8-sig')), args.output_dir))
