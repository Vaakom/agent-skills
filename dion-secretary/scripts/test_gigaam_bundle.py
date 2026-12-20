"""Prove that GigaAM processing uses the installed speech library."""
import json
from pathlib import Path
import runpy
import socket
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import secretary


class BundleTests(unittest.TestCase):
    def test_readiness_uses_bundled_worker_and_preserves_custom_override(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            python = work / 'python.exe'
            python.touch()
            for name in ('v4_rnnt.ckpt', 'v4_rnnt_raw_tokenizer.model', 'v4_rnnt_e2e_tokenizer.model'):
                (work / name).touch()
            config = {'speech_engine': 'gigaam-v4', 'gigaam': {'python': str(python), 'ffmpeg': str(python), 'model_root': str(work)}}
            with patch.object(secretary, 'CONFIG', config):
                self.assertTrue(secretary.speech_ready())
                config['gigaam']['worker'] = str(work / 'missing-custom-worker.py')
                self.assertFalse(secretary.speech_ready())
