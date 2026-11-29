"""Write model usage counters without saving prompts or model responses."""
from contextvars import ContextVar
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

ollama_calls = ContextVar('dion_ollama_calls', default=None)


def count(value):
    return value if type(value) is int and value >= 0 else None


def observe_ollama(result):
    calls = ollama_calls.get()
    if calls is not None:
        calls.append({
            'input_tokens': count(result.get('prompt_eval_count')),
            'output_tokens': count(result.get('eval_count')),
        })


def ollama_report(calls, model, completed):
    totals = {}
    for field in ('input_tokens', 'output_tokens'):
        values = [call[field] for call in calls if call[field] is not None]
        totals[field] = sum(values) if values else None
    covered = sum(all(value is not None for value in call.values()) for call in calls)
    return {'provider': 'ollama', 'source': 'ollama_chat', 'model': model,
            'status': ('unavailable' if not any(value is not None for value in totals.values())
                       else 'measured' if completed and covered == len(calls) else 'partial'),
            'completed': completed, 'responses': len(calls), 'responses_with_counts': covered, **totals}


def codex_report(events=None, model=None):
    result = {'provider': 'codex', 'source': 'codex_exec' if events else None, 'model': model,
              'status': 'unavailable', 'input_tokens': None, 'cached_input_tokens': None,
              'output_tokens': None, 'reasoning_output_tokens': None}
    if events is None:
        return result
    completed = []
    with Path(events).open(encoding='utf-8-sig') as stream:
        for line in stream:
            if line.strip():
                event = json.loads(line)
                if isinstance(event, dict) and event.get('type') == 'turn.completed':
                    completed.append(event.get('usage'))
    if len(completed) != 1 or not isinstance(completed[0], dict):
        raise ValueError('Expected one Codex turn.completed event with usage.')
    usage = completed[0]
    for field in ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens'):
        result[field] = count(usage.get(field))
    if result['input_tokens'] is None or result['output_tokens'] is None:
        raise ValueError('Codex usage lacks valid input and output token counts.')
    result['status'] = 'measured'
    return result


def save(session, report):
    path = Path(session) / 'token-usage.json'
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        json.dump({'schema': 1, 'stage': 'minutes', **report}, file, ensure_ascii=False, indent=2)
        file.write('\n')
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return str(path)
