"""Keep the original audio segments and reconstruct their recording timeline."""
import json
import shutil
import wave


def device_signature(info):
    return tuple(info.get(key) for key in (
        'name', 'hostApi', 'isLoopbackDevice', 'maxInputChannels', 'defaultSampleRate'))


def matching_device(audio, signature):
    matches = [index for index in range(audio.get_device_count())
               if device_signature(audio.get_device_info_by_index(index)) == signature]
    if len(matches) != 1:
        raise RuntimeError('Original loopback endpoint is unavailable or ambiguous.')
    return matches[0]


def record_event(session, event, **fields):
    with (session / 'audio-recovery.jsonl').open('a', encoding='utf-8') as log:
        log.write(json.dumps({'event': event, **fields}, ensure_ascii=False) + '\n')


def assemble_remote(session, segments):
    if not segments:
        return []
    remote = session / 'remote.wav'
    original = session / 'remote-segment-000.wav'
    with original.open('xb') as destination, remote.open('rb') as source:
        shutil.copyfileobj(source, destination)
    temporary = session / 'remote-assembled.tmp'
    gaps = []
    with wave.open(str(original), 'rb') as first, wave.open(str(temporary), 'wb') as output:
        output.setparams(first.getparams())
        frame_bytes = first.getnchannels() * first.getsampwidth()
        rate = first.getframerate()
        cursor = 0
        for source, offset in [(original, 0.0), *segments]:
            if offset is None:
                continue
            with wave.open(str(source), 'rb') as audio:
                if not audio.getnframes():
                    continue
                if audio.getparams()[:3] != first.getparams()[:3]:
                    raise ValueError('Recovered segment has a different WAV format.')
                target = max(cursor, round(offset * rate))
                if target > cursor:
                    gaps.append({'start_seconds': cursor / rate, 'end_seconds': target / rate})
                while cursor < target:
                    count = min(target - cursor, rate)
                    output.writeframesraw(bytes(count * frame_bytes))
                    cursor += count
                while data := audio.readframes(rate):
                    output.writeframesraw(data)
                    cursor += len(data) // frame_bytes
    temporary.replace(remote)
    return gaps


def report_capture_gaps(report, gaps, remote_health):
    if gaps:
        report.update(capture_gaps=gaps, complete_remote=False)
        track = report['tracks']['remote']
        track.update(state='short', captured_audio_seconds=remote_health['audio_seconds'],
                     missing_seconds=remote_health['missing_seconds'])
