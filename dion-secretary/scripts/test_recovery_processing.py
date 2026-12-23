"""Synthetic regressions for partial sessions, Whisper checkpoints and minutes."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import minutes_handoff
import secretary
from vaakom_speech import whisper_checkpoint


class RecoveryProcessingTests(unittest.TestCase):
    def test_register_matches_stages_and_never_queues_existing_work(self):
        from meeting_register import refresh, TITLE
        from meeting_autostop import room_name
        self.assertIsNone(room_name('room?token=hidden'))
        with TemporaryDirectory() as work:
            root = Path(work)
            notes = root/'notes'
            notes.mkdir()
            keys = [f'2026-12-22_11-00-0{i}_Тест' for i in range(6)]
            for i,key in enumerate(keys):
                folder = root/key
                folder.mkdir()
                (folder/'meta.json').write_text(json.dumps(dict(title='Test',created='date',room='room')), 'utf-8')
                state = ['stopped','recording','error','stopped','stopped','stopped'][i]
                (folder/'status.json').write_text(json.dumps(dict(state=state)), 'utf-8')
                with wave.open(str(folder/'remote.wav'),'wb') as audio:
                    audio.setparams((1,2,8000,0,'NONE','none'))
                    audio.writeframes(bytes(80))
            (root/keys[3]/'transcript.json').write_text('[]')
            for key in keys[4:]:
                (notes/(key+' — стенограмма.md')).write_text('Done')
            (notes/(keys[5]+'.md')).write_text('Minutes')
            (root/keys[0]/'status.json').write_text(json.dumps(
                dict(state='stopped', recording_report=dict(capture_gaps=[{'seconds':14}]))))
            rows = refresh(root,notes)
            self.assertEqual(next(r['warning'] for r in rows if r['pending']), 'Неполный звук')
            self.assertEqual([r['key'] for r in rows if r['pending']],keys[:1])
            self.assertEqual([r['key'] for r in rows if r['transcript'] and not r['minutes']],[keys[4]])
            self.assertEqual(rows, refresh(root,notes))
            self.assertEqual(len(rows),6)
            (notes/(TITLE+'.md')).write_text('Personal')
            with self.assertRaises(ValueError):
                refresh(root,notes)

    def test_whisper_uses_valid_checkpoint_and_rejects_changed_source_or_settings(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'source.wav'
            source.write_bytes(b'fixture')
            tracks = [('remote', source)]
            options = {'beam_size': 5}
            identity = whisper_checkpoint.identity(tracks, options)
            rows = [{'speaker': 'remote', 'start': 0, 'end': 1, 'text': 'Example'}]
            path = Path(folder) / 'transcript.partial.json'
            path.write_text(json.dumps({'schema': 1, 'identity': identity, 'rows': rows}), 'utf-8')
            broken = path.with_suffix('.json.tmp')
            broken.write_text('{"schema":', 'utf-8')
            newer = path.stat().st_mtime_ns + 1_000_000
            os.utime(broken, ns=(newer, newer))
            self.assertEqual(whisper_checkpoint.load(path, identity, tracks), rows)
            different = whisper_checkpoint.identity(tracks, {'beam_size': 2})
            with self.assertRaises(RuntimeError):
                whisper_checkpoint.load(path, different, tracks)
            source.write_bytes(b'replaced')
            with self.assertRaises(RuntimeError):
                whisper_checkpoint.load(path, whisper_checkpoint.identity(tracks, options), tracks)

    def test_partial_processing_checks_worker_and_uses_readable_tracks(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            session = root / 'session'
            session.mkdir()
            (session / 'meta.json').write_text('{"title":"Test","created":"today"}', 'utf-8')
            (session / 'status.json').write_text('{"state":"error"}', 'utf-8')
            (session / 'microphone.wav').write_bytes(b'truncated')
            with wave.open(str(session / 'remote.wav'), 'wb') as remote:
                remote.setparams((1, 2, 10, 0, 'NONE', 'not compressed'))
                remote.writeframes(bytes(20))
            model = root / 'model'
            model.mkdir()
            (model / 'model.bin').touch()
            (model / 'tokenizer.json').touch()
            (model / 'config.json').touch()
            active = root / 'active.json'
            active.write_text(json.dumps({'session': str(session), 'pid': 123}), 'utf-8')
            args = SimpleNamespace(file=None, session=str(session), resume=None, allow_partial=True,
                                   speaker_mode='browser', meeting_journal=None, no_diarization=False,
                                   num_speakers=None, minutes_provider='codex')
            cfg = {**secretary.CONFIG, 'speech_engine': 'whisper', 'notes': str(root / 'notes')}
            segment = SimpleNamespace(words=[], start=0, end=0.5, text='Example')
            transcribe = unittest.mock.Mock(return_value=(iter([segment]), None))
            with patch.object(secretary, 'CONFIG', cfg), patch.object(secretary, 'ACTIVE', active), \
                    patch.object(secretary, 'alive', return_value=True) as live, \
                    patch.object(secretary, 'model_path', return_value=model), \
                    patch.object(secretary, 'output'), patch('auto_journals.prepare_journal') as journal, \
                    patch('faster_whisper.WhisperModel', return_value=SimpleNamespace(transcribe=transcribe)):
                with self.assertRaisesRegex(RuntimeError, 'still running'):
                    secretary.process(args)
                live.return_value = False
                secretary.process(args)
            journal.assert_called_once()
            self.assertEqual(Path(transcribe.call_args.args[0]).name, 'remote.wav')
            exported = next((root / 'notes').glob('*.md')).read_text('utf-8')
            self.assertIn('Полнота записи', exported)
            self.assertNotIn('Я —', exported)

    def test_codex_minutes_flag_missing_evidence_and_copy_completeness(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            transcript = root / 'transcript.md'
            transcript.write_text('> **Полнота записи.** Частичная запись.\n\n[00:00:04] Анна: Сделаю.\n', 'utf-8')
            note = root / 'minutes.md'
            handoff, _ = minutes_handoff.prepare(transcript, note, 'Example', 'today', root)
            draft = root / 'draft.md'
            draft.write_text('## Решения\n- Есть ссылка [00:00:04].\n- Нет реплики [00:00:05].\n\n'
                             '## Задачи\n| Поручение | Срок |\n| --- | --- |\n| Нет ссылки | завтра |\n', 'utf-8')
            minutes_handoff.finalize(handoff, draft, lambda *_: None)
            result = note.read_text('utf-8')
            self.assertIn('^t-00-00-04', result)
            self.assertIn('Нет реплики [00:00:05]. **Требует сверки', result)
            self.assertIn('| Нет ссылки | завтра **Требует сверки с записью.** |', result)
            self.assertIn('Полнота записи', result)
