"""Synthetic recording startup checks; never opens a physical audio device."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import secretary


class FakeStream:
    def is_active(self): return True
    def stop_stream(self): pass
    def close(self): pass


class FakeAudio:
    def __enter__(self): return self
    def __exit__(self, *_): pass
    def get_device_info_by_index(self, index):
        return {'maxInputChannels': 1, 'defaultSampleRate': 48000}
    def open(self, *, input_device_index, **_):
        if input_device_index == 2:
            raise OSError('synthetic microphone failure')
        return FakeStream()


class StartTests(unittest.TestCase):
    def test_loopback_retry_preserves_timeline_and_honors_stop(self):
        for recover, count, mic in ((True, 1, False), (False, 1, False), (True, 20, False), (True, 20, True)):
            with self.subTest(recover=recover, count=count, mic=mic), tempfile.TemporaryDirectory() as folder:
                import wave
                session = Path(folder)
                (session / 'meta.json').write_text('{"title":"Synthetic"}', 'utf-8')
                clock = [100.0]
                opened = []
                notices = []
                class RecoveryAudio(FakeAudio):
                    def get_device_count(self): return 1
                    def get_device_info_by_index(self, index):
                        return {'name': 'Loopback', 'maxInputChannels': 1, 'defaultSampleRate': 10}
                    def open(self, *, stream_callback, input_device_index, **_):
                        if input_device_index == 2:
                            stream = FakeStream()
                            stream.is_active = lambda: clock[0] < 112
                            return stream
                        opened.append(clock[0])
                        if len(opened) > 1 and not recover:
                            raise OSError('endpoint unavailable')
                        stream_callback(b'\x01\x00' * 10, 10, {}, 0)
                        return FakeStream()
                pa = types.SimpleNamespace(PyAudio=RecoveryAudio, paInt16=8, paContinue=0, paAbort=2)
                monitor = types.SimpleNamespace(MeetingMonitor=lambda _: types.SimpleNamespace(poll=lambda: None),
                                                REASONS={'manual_stop': 'Stopped'}, AUTO_STOP_REASONS=set())
                reminders = types.SimpleNamespace(
                    RecordingReminders=lambda *_: types.SimpleNamespace(start=lambda: None, close=lambda: None),
                    launch_notification=lambda *_, **kw: notices.append(kw["result_name"]))
                levels = types.SimpleNamespace(int16=0, float32=0,
                    frombuffer=lambda *_args, **_kwargs: types.SimpleNamespace(astype=lambda _: []))
                def next_tick(_):
                    if clock[0] < 100 + 6 * count:
                        clock[0] += 6
                    else:
                        (session / 'stop.flag').touch()
                args = argparse.Namespace(session=str(session), speaker=0, mic=2 if mic else None, no_mic=not mic)
                with patch.dict(sys.modules, {'numpy': levels, 'pyaudiowpatch': pa, 'meeting_autostop': monitor,
                                              'recording_reminders': reminders}), \
                        patch.object(secretary.time, 'monotonic', side_effect=lambda: clock[0]), \
                        patch.object(secretary.time, 'sleep', side_effect=next_tick):
                    secretary.record(args)
                self.assertEqual(opened, [100 + 6*i for i in range(count+1)])
                expected = ['audio-recovery-warning.json']
                if mic:
                    expected.append('audio-health-microphone-no_data.json')
                self.assertEqual(notices, expected)
                events = (session / 'audio-recovery.jsonl').read_text('utf-8').splitlines()
                self.assertEqual(sum(json.loads(e)['event'] == 'interrupted' for e in events), count)
                report = json.loads((session / 'recording-report.json').read_text('utf-8'))
                self.assertEqual(json.loads((session / 'status.json').read_text('utf-8'))['state'], 'stopped')
                with wave.open(str(session / 'remote.wav')) as wav:
                    self.assertEqual(wav.getnframes(), 60 * count + 10 if recover else 10)
                    if recover:
                        self.assertEqual(wav.readframes(70)[20:120], bytes(100))
                if recover:
                    self.assertEqual(report['capture_gaps'], [{'start_seconds': 1+6*i, 'end_seconds': 6+6*i} for i in range(count)])
                    self.assertFalse(report['complete_remote'])

    def test_capture_warning_scope_and_failed_delivery(self):
        with patch('recording_reminders.launch_notification', side_effect=OSError('blocked')) as send:
            for n in (1, 2):
                errors = []
                alerts = secretary.CaptureAlerts(Path(str(n)), errors)
                alerts.warn('remote', 'duration_gap', 'health.json')
                alerts.warn('remote', 'stream_inactive', 'recovery.json')
                alerts.warn('microphone', 'no_data', 'mic.json')
                alerts.warn('microphone', 'stopped', 'stop.json', mic_failure=True)
                self.assertEqual(send.call_count, n*2)
                self.assertEqual(errors, ['remote notification: blocked', 'microphone notification: blocked'])

    def test_missing_microphone_starts_remote_only(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = argparse.Namespace(title='Synthetic', mic=None, speaker=None, no_mic=False,
                                      meeting_journal=None)
            available = [{'index': 1, 'name': 'Synthetic output', 'loopback': True,
                          'default_output': True, 'default_mic': False}]
            commands = []
            def fake_popen(command, **_):
                commands.append(command)
                session = Path(command[command.index('--session') + 1])
                (session / 'status.json').write_text(json.dumps({'state': 'recording',
                    'microphone': 'unavailable', 'warnings': ['Microphone unavailable']}), 'utf-8')
                return types.SimpleNamespace(pid=1234, poll=lambda: None)
            with patch.object(secretary, 'SESSIONS', root), patch.object(secretary, 'ACTIVE', root / 'active.json'), \
                 patch.object(secretary, 'devices', return_value=available), \
                 patch.object(secretary, 'live_journals', return_value=[]), \
                 patch('meeting_autostop.select_binding', return_value=None), \
                 patch.object(secretary.subprocess, 'Popen', side_effect=fake_popen), \
                 patch.object(secretary, 'output') as output:
                secretary.start(args)
            self.assertIn('--no-mic', commands[0])
            self.assertTrue(args.no_mic)
            self.assertEqual(output.call_args.args[0]['microphone'], 'unavailable')
            session = next(root.iterdir())
            if session.name == 'active.json':
                session = next(path for path in root.iterdir() if path.is_dir())
            meta = json.loads((session / 'meta.json').read_text('utf-8'))
            self.assertIsNone(meta['mic'])
            self.assertIn('Microphone unavailable', meta['microphone_warning'])

    def test_microphone_open_failure_keeps_remote_recording(self):
        with tempfile.TemporaryDirectory() as folder:
            session = Path(folder)
            (session / 'meta.json').write_text(json.dumps({'title': 'Synthetic'}), 'utf-8')
            pa = types.ModuleType('pyaudiowpatch')
            pa.PyAudio = FakeAudio
            pa.paInt16 = 8
            pa.paContinue = 0
            pa.paAbort = 2
            monitor = types.ModuleType('meeting_autostop')
            monitor.MeetingMonitor = lambda _: types.SimpleNamespace(poll=lambda: None)
            monitor.REASONS = {'manual_stop': 'Stopped'}
            monitor.AUTO_STOP_REASONS = set()
            reminders = types.ModuleType('recording_reminders')
            reminders.RecordingReminders = lambda *_: types.SimpleNamespace(start=lambda: None, close=lambda: None)
            args = argparse.Namespace(session=str(session), speaker=1, mic=2, no_mic=False)
            def stop_after_tick(_): (session / 'stop.flag').touch()
            with patch.dict(sys.modules, {'numpy': types.ModuleType('numpy'), 'pyaudiowpatch': pa, 'meeting_autostop': monitor,
                                          'recording_reminders': reminders}), \
                 patch.object(reminders, 'launch_notification', create=True) as notice, \
                 patch.object(secretary.time, 'sleep', side_effect=stop_after_tick):
                secretary.record(args)
            state = json.loads((session / 'status.json').read_text('utf-8'))
            self.assertEqual(state['state'], 'stopped')
            report = json.loads((session / 'recording-report.json').read_text('utf-8'))
            self.assertFalse(report['complete_remote'])
            self.assertEqual(report['tracks']['remote']['state'], 'empty')
            self.assertEqual(state['microphone'], 'unavailable')
            self.assertTrue((session / 'remote.wav').is_file())
            self.assertFalse((session / 'microphone.wav').exists())
            notice.assert_called_once()

    def test_doctor_isolates_failures_and_does_not_start_optional_service(self):
        with patch.object(secretary, 'CONFIG', {'minutes_provider': 'codex'}), \
             patch.object(secretary, 'devices', side_effect=OSError('synthetic device error')), \
             patch.object(secretary, 'speech_ready', return_value=False), \
             patch.object(secretary, 'live_journals', return_value={'count': 0}), \
             patch.object(secretary, 'status', return_value={'state': 'idle'}), \
             patch.object(secretary, 'ensure_ollama') as start_service, \
             patch.object(secretary, 'api') as api, \
             patch.object(secretary, 'output') as output:
            secretary.doctor()
        checks = output.call_args.args[0]['checks']
        self.assertEqual(checks['audio_devices']['state'], 'unavailable')
        self.assertEqual(checks['recording']['result']['state'], 'idle')
        self.assertFalse(checks['speech_model']['result']['ready'])
        self.assertEqual(checks['minutes_models']['state'], 'not_required')
        start_service.assert_not_called()
        api.assert_not_called()

    def test_failed_start_requests_prominent_alert(self):
        args = argparse.Namespace(title='Synthetic')
        with patch.object(secretary, 'start', side_effect=RuntimeError('synthetic failure')), \
             patch.object(secretary, 'alert_start_failure') as alert:
            with self.assertRaisesRegex(RuntimeError, 'synthetic failure'):
                secretary.start_with_alert(args)
            alert.assert_called_once()

    def test_alert_uses_persistent_dialog(self):
        with patch('recording_reminders.launch_notification') as launch:
            secretary.alert_start_failure('Synthetic', RuntimeError('synthetic failure'))
        self.assertTrue(launch.call_args.kwargs['prominent'])
        self.assertIn('не началась', launch.call_args.args[1])


if __name__ == '__main__':
    unittest.main()
