"""Validate Whisper progress before reusing it for a recording."""
import hashlib
import json
import math


def identity(tracks, settings):
    sources = []
    for label, path in tracks:
        with path.open('rb') as source:
            sources.append([label, str(path.resolve()), hashlib.file_digest(source, 'sha256').hexdigest()])
    return {'tracks': sources, 'settings': settings}


def load(path, expected, tracks, *, allow_legacy=False):
    candidates = (path, path.with_suffix(path.suffix + '.tmp'))
    labels = {label for label, _ in tracks}
    valid = []
    for candidate in candidates:
        try:
            modified = candidate.stat().st_mtime_ns
            data = json.loads(candidate.read_text('utf-8'))
            if isinstance(data, dict):
                if data.get('schema') != 1 or data.get('identity') != expected:
                    continue
                rows = data['rows']
            elif allow_legacy and candidate == path and all(
                source.stat().st_mtime_ns <= modified for _, source in tracks
            ):
                rows = data
            else:
                continue
            if not isinstance(rows, list):
                continue
            for row in rows:
                if (row['speaker'] not in labels or not isinstance(row['text'], str)
                        or not all(math.isfinite(row[key]) for key in ('start', 'end'))
                        or not 0 <= row['start'] <= row['end']):
                    raise ValueError('Invalid checkpoint row')
            valid.append((modified, rows))
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            continue
    if not valid:
        raise RuntimeError('No valid Whisper checkpoint matches this recording and recognition settings.')
    return max(valid, key=lambda item: item[0])[1]
