import importlib.util
import os
import stat
import pathlib
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import json
import shutil
import signal
import sys
import struct
import subprocess
import wave

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('voice', ROOT / 'modules/desktop/_voice_dictation.py')
voice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice)


class Dictation(unittest.TestCase):
    def setUp(self):
        voice.STOP.clear()

    def exercise(self, mode, transcript='Olá mundo', rewrite='Resposta revisada', failure=None, clipboard='Mensagem copiada'):
        calls = []
        with tempfile.TemporaryDirectory() as directory:
            def run(args, **kwargs):
                calls.append((args, kwargs))
                return clipboard if args[0] == 'wl-paste' else ''
            def capture(path, paths):
                calls.append((['capture', str(path)], {}))
                path.write_bytes(b'private audio')
                paths.append(path)
            def transcribe(_audio):
                if failure:
                    raise RuntimeError('transcription failed')
                return transcript, 'test-model', False
            with patch.object(voice, 'run', run), patch.object(voice, 'capture', capture), patch.object(voice, 'transcribe_with_metadata', side_effect=transcribe), patch.object(voice, 'rewrite', return_value=rewrite) as transform:
                try:
                    voice.dictate(mode, pathlib.Path(directory))
                except (RuntimeError, voice.Cancelled):
                    pass
            self.assertFalse(pathlib.Path(directory, 'capture.wav').exists())
            return calls, transform

    def test_plain_copies_transcript_without_reading_clipboard_or_llm(self):
        calls, transform = self.exercise('plain')
        copied = [kw['input'] for a, kw in calls if 'wl-copy' in a]
        self.assertEqual(copied, ['Olá mundo'])
        self.assertFalse(any(a[0] == 'wl-paste' for a, _ in calls))
        transform.assert_not_called()

    def test_context_snapshot_precedes_capture_and_is_bound_to_rewrite(self):
        calls, transform = self.exercise('context')
        read = next(i for i, (a, _) in enumerate(calls) if a[0] == 'wl-paste')
        start = next(i for i, (a, _) in enumerate(calls) if a[0] == 'capture')
        self.assertLess(read, start)
        transform.assert_called_once_with('Olá mundo', 'Mensagem copiada')
        self.assertEqual([kw['input'] for a, kw in calls if 'wl-copy' in a], ['Resposta revisada'])

    def test_no_speech_does_not_replace_clipboard(self):
        calls, _ = self.exercise('plain', transcript='  ')
        self.assertFalse(any('wl-copy' in a for a, _ in calls))

    def test_transcription_failure_does_not_replace_clipboard(self):
        calls, _ = self.exercise('plain', failure=True)
        self.assertFalse(any('wl-copy' in a for a, _ in calls))

    def test_empty_rewrite_does_not_replace_clipboard(self):
        calls, _ = self.exercise('context', rewrite='')
        self.assertFalse(any('wl-copy' in a for a, _ in calls))



    def test_oversize_context_does_not_open_microphone(self):
        calls, transform = self.exercise('context', clipboard='x' * 12001)
        self.assertFalse(any(a[0] == 'capture' for a, _ in calls))
        transform.assert_not_called()

    def test_cancellation_before_commit_does_not_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(voice, 'capture', side_effect=voice.Cancelled), patch.object(voice, 'run') as run:
                with self.assertRaises(voice.Cancelled):
                    voice.dictate('plain', pathlib.Path(directory))
            self.assertFalse(any('wl-copy' in call.args[0] for call in run.call_args_list))

    def test_local_fallback_uses_loopback_json_and_requires_complete_result(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            'done': True, 'done_reason': 'stop', 'message': {'content': 'Texto final'}
        }).encode()
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(voice.urllib.request, 'build_opener', return_value=opener):
            self.assertEqual(voice.rewrite('ditado', 'copiado'), 'Texto final')
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:11435/api/chat')
        body = json.loads(request.data)
        self.assertFalse(body['stream'])
        self.assertEqual(json.loads(body['messages'][1]['content']),
                         {'dictation': 'ditado', 'copied_context': 'copiado'})
        response.__enter__.return_value.read.return_value = b'{"done":false,"message":{"content":"partial"}}'
        with patch.object(voice.urllib.request, 'build_opener', return_value=opener):
            with self.assertRaises(RuntimeError):
                voice.rewrite('ditado', 'copiado')

    def test_length_limited_rewrite_is_rejected(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"done":true,"done_reason":"length","message":{"content":"partial"}}'
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(voice.urllib.request, 'build_opener', return_value=opener):
            with self.assertRaises(RuntimeError):
                voice.rewrite('dictation', 'context')

    def test_cancellation_during_rewrite_does_not_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(voice, 'run', return_value='context') as run, patch.object(voice, 'capture', side_effect=lambda audio, paths: paths.append(audio)), patch.object(voice, 'transcribe_with_metadata', return_value=('dictation', 'test-model', False)), patch.object(voice, 'rewrite', side_effect=voice.Cancelled):
                with self.assertRaises(voice.Cancelled):
                    voice.dictate('context', pathlib.Path(directory))
            self.assertFalse(any('wl-copy' in call.args[0] for call in run.call_args_list))

    def test_notification_does_not_swallow_cancellation(self):
        with patch.object(voice, 'run', side_effect=voice.Cancelled):
            with self.assertRaises(voice.Cancelled):
                voice.notify('Recording', 'test')

    def test_detached_clipboard_owner_does_not_hold_command_output_open(self):
        child = 'import os,time; pid=os.fork(); time.sleep(1) if pid == 0 else None; os._exit(0)'
        try:
            self.assertEqual(voice.run([sys.executable, '-c', child], discard=True, timeout=.3), '')
        except subprocess.TimeoutExpired:
            self.fail('Detached selection owner kept the controller output pipe open')


class Control(unittest.TestCase):
    """Second press must cancel a starting worker, not SIGKILL it."""

    def exercise(self, state, ready):
        calls = []
        with tempfile.TemporaryDirectory() as directory:
            runtime = pathlib.Path(directory, 'voice-dictation')
            runtime.mkdir()
            if ready:
                (runtime / 'ready').touch()
            def run(args, **kwargs):
                calls.append(args)
                return state if 'show' in args else ''
            with patch.dict(voice.os.environ, {'XDG_RUNTIME_DIR': directory}), patch.object(voice, 'run', side_effect=run):
                voice.control('plain')
            self.ready_left = (runtime / 'ready').exists()
        return calls

    def test_active_worker_with_ready_marker_gets_sigusr1(self):
        calls = self.exercise('active', ready=True)
        self.assertTrue(any('kill' in call and '--signal=SIGUSR1' in call for call in calls), calls)
        self.assertFalse(any('stop' in call for call in calls), calls)

    def test_active_worker_without_ready_marker_is_stopped(self):
        calls = self.exercise('active', ready=False)
        self.assertTrue(any('stop' in call for call in calls), calls)
        self.assertFalse(any('kill' in call for call in calls), calls)

    def test_activating_worker_is_stopped_before_it_can_die_on_the_signal(self):
        calls = self.exercise('activating', ready=True)
        self.assertTrue(any('stop' in call for call in calls), calls)
        self.assertFalse(any('kill' in call for call in calls), calls)

    def test_idle_start_clears_stale_ready_marker(self):
        calls = self.exercise('inactive', ready=True)
        self.assertTrue(any('start' in call for call in calls), calls)
        self.assertFalse(self.ready_left)

class Corpus(unittest.TestCase):
    def setUp(self):
        voice.STOP.clear()

    def make_wav(self, path, paths=None):
        with wave.open(str(path), 'wb') as recording:
            recording.setnchannels(1)
            recording.setsampwidth(2)
            recording.setframerate(16000)
            recording.writeframes(b'\x00\x00' * 16000)
        if paths is not None:
            paths.append(path)

    def run_dictation(self, corpus, mode='plain', run=None, transcribe=None, rewrite='reescrito', archive_fails=False, env=None):
        def default_run(args, **kwargs):
            return 'contexto secreto' if args[0] == 'wl-paste' else ''
        def default_transcribe(_audio):
            return 'texto final', 'test-model', False
        environment = {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus), **(env or {})}
        with patch.dict(voice.os.environ, environment), \
                patch.object(voice, 'capture', side_effect=self.make_wav), \
                patch.object(voice, 'transcribe_with_metadata', side_effect=transcribe or default_transcribe), \
                patch.object(voice, 'rewrite', return_value=rewrite), \
                patch.object(voice, 'run', side_effect=run or default_run), \
                patch.object(voice, 'notify'):
            if archive_fails:
                with patch.object(voice, 'archive', side_effect=RuntimeError('disk full')):
                    voice.dictate(mode, pathlib.Path(corpus).parent)
            else:
                voice.dictate(mode, pathlib.Path(corpus).parent)

    def test_plain_archives_audio_and_result(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            self.run_dictation(corpus)
            wavs, metadata = list(corpus.glob('*.wav')), list(corpus.glob('*.json'))
            self.assertEqual((len(wavs), len(metadata)), (1, 1))
            record = json.loads(metadata[0].read_text())
            self.assertEqual(record['mode'], 'plain')
            self.assertEqual(record['status'], 'ok')
            self.assertEqual(record['asr_text'], 'texto final')
            self.assertEqual(record['asr_model'], 'test-model')
            self.assertFalse(record['asr_prompt'])
            self.assertEqual(record['duration_s'], 1.0)
            self.assertNotIn('rewrite_text', record)
            self.assertNotIn('contexto secreto', metadata[0].read_text())

    def test_context_rewrite_is_opt_in(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            self.run_dictation(corpus, mode='context')
            record = json.loads(next(corpus.glob('*.json')).read_text())
            self.assertNotIn('rewrite_text', record)
            self.assertNotIn('contexto secreto', json.dumps(record))

    def test_context_rewrite_opt_in_discloses_clipboard_retention(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            self.run_dictation(corpus, mode='context', rewrite='contexto secreto reescrito',
                               env={'VOICE_CORPUS_REWRITE': '1'})
            record = json.loads(next(corpus.glob('*.json')).read_text())
            self.assertEqual(record['rewrite_text'], 'contexto secreto reescrito')
            self.assertTrue(record['rewrite_may_include_context'])

    def test_permissions_are_private(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            corpus.mkdir()
            corpus.chmod(0o755)
            previous = os.umask(0o022)
            try:
                self.run_dictation(corpus)
            finally:
                os.umask(previous)
            self.assertEqual(stat.S_IMODE(corpus.stat().st_mode), 0o700)
            for path in corpus.iterdir():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_corpus_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            target = pathlib.Path(directory, 'target')
            target.mkdir()
            target.chmod(0o755)
            link = pathlib.Path(directory, 'corpus')
            link.symlink_to(target)
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(link)}):
                with self.assertRaises(OSError):
                    voice.archive(pathlib.Path(directory, 'capture.wav'), {})
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)
            self.assertEqual(list(target.iterdir()), [])

    def zero_rate_wav(self, path):
        data = b'\x00\x00' * 100
        fmt = struct.pack('<HHIIHH', 1, 1, 0, 0, 2, 16)
        chunk = b'WAVE' + b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(data)) + data
        path.write_bytes(b'RIFF' + struct.pack('<I', len(chunk)) + chunk)

    def test_existing_wav_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            corpus.mkdir()
            existing = corpus / 'fixed.wav'
            existing.write_bytes(b'keep')
            audio = pathlib.Path(directory, 'capture.wav')
            self.make_wav(audio)
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}):
                with self.assertRaises(FileExistsError):
                    voice.archive(audio, {'status': 'ok'}, stem='fixed')
            self.assertEqual(existing.read_bytes(), b'keep')
            self.assertFalse((corpus / 'fixed.json').exists())
            self.assertEqual([path.name for path in corpus.iterdir()], ['fixed.wav'])

    def test_existing_json_is_not_replaced_and_wav_is_rolled_back(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            corpus.mkdir()
            existing = corpus / 'fixed.json'
            existing.write_text('keep')
            audio = pathlib.Path(directory, 'capture.wav')
            self.make_wav(audio)
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}):
                with self.assertRaises(FileExistsError):
                    voice.archive(audio, {'status': 'ok'}, stem='fixed')
            self.assertEqual(existing.read_text(), 'keep')
            self.assertFalse((corpus / 'fixed.wav').exists())
            self.assertEqual([path.name for path in corpus.iterdir()], ['fixed.json'])

    def test_failed_temp_unlink_aborts_and_cleans_the_record(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            audio = pathlib.Path(directory, 'capture.wav')
            self.make_wav(audio)
            real_unlink = os.unlink
            failed = [False]
            def unlink(path, *args, **kwargs):
                if not failed[0] and '.tmp' in str(path):
                    failed[0] = True
                    raise OSError('transient')
                return real_unlink(path, *args, **kwargs)
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}), \
                    patch.object(voice.os, 'unlink', side_effect=unlink):
                with self.assertRaises(OSError):
                    voice.archive(audio, {'status': 'ok'}, stem='fixed')
            self.assertTrue(failed[0])
            self.assertEqual(list(corpus.iterdir()), [])

    def test_cancelled_dictation_is_not_archived(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            def run(args, **kwargs):
                return 'contexto secreto' if args[0] == 'wl-paste' else ''
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}), \
                    patch.object(voice, 'capture', side_effect=self.make_wav), \
                    patch.object(voice, 'transcribe_with_metadata', return_value=('texto', 'test-model', False)), \
                    patch.object(voice, 'rewrite', side_effect=voice.Cancelled), \
                    patch.object(voice, 'run', side_effect=run), patch.object(voice, 'notify'):
                with self.assertRaises(voice.Cancelled):
                    voice.dictate('context', pathlib.Path(directory))
            self.assertFalse(corpus.exists())
            self.assertFalse(pathlib.Path(directory, 'capture.wav').exists())

    def test_sigterm_during_copy_rolls_back(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            audio = pathlib.Path(directory, 'capture.wav')
            self.make_wav(audio)
            def handler(*_):
                raise voice.Cancelled()
            def copy(source, target, *args, **kwargs):
                os.kill(os.getpid(), signal.SIGTERM)
                shutil.copyfileobj(source, target)
            previous = signal.signal(signal.SIGTERM, handler)
            try:
                with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}), \
                        patch.object(voice.shutil, 'copyfileobj', side_effect=copy):
                    with self.assertRaises(voice.Cancelled):
                        voice.archive(audio, {'status': 'ok'}, stem='fixed')
            finally:
                signal.signal(signal.SIGTERM, previous)
            self.assertEqual(list(corpus.iterdir()), [])

    def test_publish_blocks_sigterm_between_link_and_registration(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            audio = pathlib.Path(directory, 'capture.wav')
            self.make_wav(audio)
            real_link = os.link
            def link(source, target, **kwargs):
                blocked = signal.pthread_sigmask(signal.SIG_BLOCK, set())
                self.assertIn(signal.SIGTERM, blocked)
                return real_link(source, target, **kwargs)
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}), \
                    patch.object(voice.os, 'link', side_effect=link):
                voice.archive(audio, {'status': 'ok'}, stem='fixed')
            self.assertTrue((corpus / 'fixed.wav').exists())
            self.assertTrue((corpus / 'fixed.json').exists())

    def test_temp_registration_happens_while_sigterm_is_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            audio = pathlib.Path(directory, 'capture.wav')
            self.make_wav(audio)
            real_open = os.open
            def checked_open(path, flags, *args, **kwargs):
                if flags & os.O_EXCL:
                    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, set())
                    self.assertIn(signal.SIGTERM, blocked)
                return real_open(path, flags, *args, **kwargs)
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}), \
                    patch.object(voice.os, 'open', side_effect=checked_open):
                voice.archive(audio, {'status': 'ok'}, stem='fixed')
            self.assertTrue((corpus / 'fixed.wav').exists())
            self.assertTrue((corpus / 'fixed.json').exists())

    def test_stop_during_archive_is_not_a_storage_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            notices = []
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}), \
                    patch.object(voice, 'capture', side_effect=self.make_wav), \
                    patch.object(voice, 'transcribe_with_metadata', return_value=('texto', 'test-model', False)), \
                    patch.object(voice, 'run', return_value=''), \
                    patch.object(voice, 'archive', side_effect=voice.Cancelled), \
                    patch.object(voice, 'notify', side_effect=lambda *args: notices.append(args)):
                voice.dictate('plain', pathlib.Path(directory))
            self.assertFalse(any('Corpus not saved' in call[0] for call in notices), notices)

    def test_zero_rate_wav_keeps_audio_and_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            audio = pathlib.Path(directory, 'capture.wav')
            self.zero_rate_wav(audio)
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}):
                voice.archive(audio, {'status': 'failed'}, stem='zero')
            self.assertTrue((corpus / 'zero.wav').exists())
            record = json.loads((corpus / 'zero.json').read_text())
            self.assertNotIn('duration_s', record)
            self.assertNotIn('sample_rate', record)

    def test_sidecar_failure_leaves_no_record(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            audio = pathlib.Path(directory, 'capture.wav')
            self.make_wav(audio)
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}), \
                    patch.object(voice, 'write_private', side_effect=RuntimeError('disk full')):
                with self.assertRaises(RuntimeError):
                    voice.archive(audio, {'status': 'ok'})
            self.assertEqual(list(corpus.iterdir()), [])

    def test_disabled_keeps_no_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '0', 'VOICE_CORPUS_DIR': str(corpus)}), \
                    patch.object(voice, 'capture', side_effect=self.make_wav), \
                    patch.object(voice, 'transcribe_with_metadata', return_value=('texto', 'test-model', False)), \
                    patch.object(voice, 'run', return_value=''), patch.object(voice, 'notify'):
                voice.dictate('plain', pathlib.Path(directory))
            self.assertFalse(corpus.exists())

    def test_failed_transcription_archives_audio_and_error(self):
        def fail(_audio):
            raise RuntimeError('No speech detected')
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            with self.assertRaises(RuntimeError):
                self.run_dictation(corpus, transcribe=fail)
            record = json.loads(next(corpus.glob('*.json')).read_text())
            self.assertEqual(record['status'], 'failed')
            self.assertEqual(record['error'], 'No speech detected')
            self.assertNotIn('asr_model', record)
            self.assertEqual(len(list(corpus.glob('*.wav'))), 1)

    def test_clipboard_failure_marks_record_failed(self):
        def run(args, **kwargs):
            if 'wl-copy' in args:
                raise RuntimeError('clipboard failed')
            return ''
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            with self.assertRaises(RuntimeError):
                self.run_dictation(corpus, run=run)
            record = json.loads(next(corpus.glob('*.json')).read_text())
            self.assertEqual(record['status'], 'failed')
            self.assertEqual(record['error'], 'clipboard failed')
            self.assertEqual(record['asr_text'], 'texto final')

    def test_archive_failure_warns_and_keeps_clipboard(self):
        with tempfile.TemporaryDirectory() as directory:
            corpus = pathlib.Path(directory, 'corpus')
            copies, notices = [], []
            def run(args, **kwargs):
                copies.append(args)
                return ''
            with patch.dict(voice.os.environ, {'VOICE_CORPUS': '1', 'VOICE_CORPUS_DIR': str(corpus)}), \
                    patch.object(voice, 'capture', side_effect=self.make_wav), \
                    patch.object(voice, 'transcribe_with_metadata', return_value=('texto', 'test-model', False)), \
                    patch.object(voice, 'run', side_effect=run), \
                    patch.object(voice, 'archive', side_effect=RuntimeError('disk full')), \
                    patch.object(voice, 'notify', side_effect=lambda *args: notices.append(args)):
                voice.dictate('plain', pathlib.Path(directory))
            self.assertTrue(any('wl-copy' in call for call in copies))
            self.assertTrue(any('Corpus not saved' in call[0] for call in notices), notices)



class Polish(unittest.TestCase):
    def test_polish_and_undo(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'XDG_RUNTIME_DIR': directory}):
            runtime = pathlib.Path(directory, 'voice-dictation')
            runtime.mkdir()
            with patch.object(voice, 'run', return_value='inactive') as run, \
                    patch.object(voice, 'capture', side_effect=lambda audio, paths: paths.append(audio)), \
                    patch.object(voice, 'transcribe_with_metadata', return_value=('um, amanhã', 'test', False)), \
                    patch.object(voice, 'rewrite', return_value='Amanhã.') as rewrite, patch.object(voice, 'notify'):
                voice.dictate('polish', runtime)
                self.assertEqual(rewrite.call_args.args[:2], ('um, amanhã', None))
                self.assertEqual(stat.S_IMODE((runtime / 'last-raw').stat().st_mode), 0o600)
                voice.control('undo')
                self.assertFalse((runtime / 'last-raw').exists())
                self.assertFalse(any(c.args[0][0] == 'wl-paste' for c in run.call_args_list))
                self.assertEqual([c.kwargs['input'] for c in run.call_args_list if 'wl-copy' in c.args[0]],
                                 ['Amanhã.', 'um, amanhã'])

    def test_staging_failure_and_cancellation_keep_previous_undo(self):
        for failure in (OSError('disk full'), voice.Cancelled()):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                path = pathlib.Path(directory)
                raw = path / 'last-raw'
                raw.write_text('previous')
                with patch.object(voice, 'run', return_value='clipboard') as run, \
                        patch.object(voice, 'capture', side_effect=lambda audio, paths: paths.append(audio)), \
                        patch.object(voice, 'transcribe_with_metadata', return_value=('new', 'test', False)), \
                        patch.object(voice.os, 'fchmod', side_effect=failure if isinstance(failure, OSError) else None), \
                        patch.object(voice, 'rewrite', side_effect=failure), patch.object(voice, 'notify'):
                    with self.assertRaises(type(failure)):
                        voice.dictate('context', path)
                self.assertEqual(raw.read_text(), 'previous')
                self.assertFalse((path / 'pending-raw').exists())
                self.assertFalse(any('wl-copy' in c.args[0] for c in run.call_args_list))

    def test_failed_edit_leaves_raw_available_without_copying(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory)
            with patch.object(voice, 'run', return_value='clipboard') as run, \
                    patch.object(voice, 'capture', side_effect=lambda audio, paths: paths.append(audio)), \
                    patch.object(voice, 'transcribe_with_metadata', return_value=('new', 'test', False)), \
                    patch.object(voice, 'rewrite', side_effect=RuntimeError('failed')), patch.object(voice, 'notify'):
                with self.assertRaisesRegex(RuntimeError, 'failed'):
                    voice.dictate('context', path)
            self.assertEqual((path / 'last-raw').read_text(), 'new')
            self.assertFalse(any('wl-copy' in c.args[0] for c in run.call_args_list))


if __name__ == '__main__':
    unittest.main()
