"""Offline checks using a temporary directory, synthetic frames and a fake API."""
import contextlib
import io
import json
import os
from pathlib import Path
import signal
import ssl
import tempfile
import unittest
from unittest.mock import patch

import render_notice as app

DUMMY = "SPT_" + "dummy_for_tests"


class FrameTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.frames = range(11, 14)
        for n in self.frames:
            (self.out / f"frame_{n:04d}.png").write_bytes(app.sample_png())
        self.first = self.out / "frame_0011.png"

    def inspect(self, status=0):
        return app.inspect_frames(self.out, self.frames, status, 27.5)

    def test_local_check_reads_only_and_never_pushes(self):
        argv = ["check", str(self.out), "--start", "11", "--end", "13"]
        console = io.StringIO()
        with patch.object(app, "push") as sent, patch.object(app, "run_renderer") as run:
            with contextlib.redirect_stdout(console):
                self.assertEqual(app.main(argv), 0)
                before = sorted(self.out.iterdir())
                self.first.write_bytes(b"")
                self.assertEqual(app.main(argv), 3)
                self.assertEqual(before, sorted(self.out.iterdir()))
                self.assertEqual(self.first.stat().st_size, 0)
            sent.assert_not_called()
            run.assert_not_called()
        self.assertIn("3/3", console.getvalue())
        self.assertIn("2/3", console.getvalue())
        self.assertIn("11", console.getvalue())

    def test_offset_range(self):
        data = self.inspect()
        self.assertEqual((data.code, data.found, data.expected, data.suspect), (0, 3, 3, ()))
        self.assertNotIn("27.5", data.message())
        self.assertIn("27.5", data.message(True))

    def test_unrelated_extra_png_cannot_mask_a_gap(self):
        self.first.rename(self.out / "frame_0014.png")
        data = self.inspect()
        self.assertEqual((data.code, data.suspect), (3, (11,)))

    def test_bad_or_partial_file(self):
        good = app.sample_png()
        for raw in (b"", b"not an image" * 32, good[:-3], good[:27] + b"!" + good[28:]):
            with self.subTest(size=len(raw)):
                self.first.write_bytes(raw)
                self.assertEqual(self.inspect().code, 3)

    @unittest.skipIf(os.name == "nt", "symlinks may need elevated permissions")
    def test_symlink_is_not_a_new_frame(self):
        self.first.unlink()
        self.first.symlink_to(self.out / "frame_0012.png")
        self.assertEqual(self.inspect().code, 3)

    def test_cancel_or_nonzero_beats_frame_count(self):
        for value in (130, -signal.SIGINT, 0xC000013A, -1073741510):
            self.assertEqual(self.inspect(value).code, 130)
        for value in (1, -15):
            self.assertEqual(self.inspect(value).code, 1)

    def test_cap_diagnostics(self):
        result = app.inspect_frames(self.out, range(20, 300), 0, 0.1)
        self.assertEqual(result.suspect, tuple(range(20, 30)))
        self.assertEqual(result.found, 0)


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.binary = self.root / ("blender.exe" if os.name == "nt" else "blender")
        self.binary.touch(mode=0o700)
        self.source = self.root / "private project.blend"
        self.source.touch()
        self.out = self.root / "my sequence"
        self.args = ["render", str(self.source), "--blender", str(self.binary),
                     "--start", "1", "--end", "24", "--out", str(self.out)]
        self.console = io.StringIO()
        for manager in (contextlib.redirect_stdout(self.console),
                        contextlib.redirect_stderr(self.console)):
            manager.__enter__()
            self.addCleanup(manager.__exit__, None, None, None)
        self.push = self.replace(app, "push", return_value=True)
        self.popen = self.replace(app.subprocess, "Popen")
        self.process = self.popen.return_value.__enter__.return_value
        self.process.wait.side_effect = self.frames
        env = patch.dict(os.environ, {app.ENV_NAME: DUMMY}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def replace(self, target, name, **kwargs):
        item = patch.object(target, name, **kwargs)
        self.addCleanup(item.stop)
        return item.start()

    def frames(self):
        for n in range(1, 25):
            (self.out / f"frame_{n:04d}.png").write_bytes(app.sample_png())
        return 0

    def test_demo_never_starts_a_process_or_sends(self):
        self.assertEqual(app.main(["demo"]), 0)
        self.popen.assert_not_called()
        self.push.assert_not_called()
        for text in ("24/24", "23/24", "6/24", "130"):
            self.assertIn(text, self.console.getvalue())

    def test_by_default_local_only(self):
        self.assertEqual(app.main(self.args), 0)
        self.push.assert_not_called()
        self.popen.assert_called_once()
        argv = self.popen.call_args.args[0]
        self.assertEqual(argv[-1], "-a")
        self.assertLess(argv.index("--disable-autoexec"), argv.index(str(self.source)))
        self.assertLess(argv.index(str(self.source)), argv.index("-o"))
        self.assertIn("--offline-mode", argv)
        self.assertIn(str(self.out / "frame_####"), argv)
        self.assertNotIn(app.ENV_NAME, self.popen.call_args.kwargs["env"])
        self.assertFalse(self.popen.call_args.kwargs.get("shell", False))

    def test_once_per_job_without_details(self):
        self.assertEqual(app.main(self.args + ["--send"]), 0)
        self.push.assert_called_once_with(DUMMY, app.MESSAGES[0])
        self.assertNotIn(DUMMY, self.console.getvalue())
        self.assertNotIn(DUMMY, repr(self.popen.call_args))

    def test_details_are_limited(self):
        self.assertEqual(app.main(self.args + ["--send", "--details"]), 0)
        text = self.push.call_args.args[1]
        self.assertIn("24/24", text)
        self.assertNotIn("private", text)
        self.assertNotIn(str(self.root), text)

    def test_cancellation(self):
        self.process.wait.side_effect = [KeyboardInterrupt, 130]
        self.assertEqual(app.main(self.args + ["--send"]), 130)
        self.push.assert_called_once_with(DUMMY, app.MESSAGES[130])

    def test_renderer_failure_takes_priority(self):
        self.push.return_value = False
        self.process.wait.side_effect = [1]
        self.assertEqual(app.main(self.args + ["--send"]), 1)
        self.push.assert_called_once_with(DUMMY, app.MESSAGES[1])

    def test_accepted_not_confirmed_after_success(self):
        self.push.return_value = False
        self.assertEqual(app.main(self.args + ["--send"]), 4)
        self.push.assert_called_once()

    def test_existing_output_directory_refused(self):
        self.out.mkdir()
        with self.assertRaises(SystemExit):
            app.main(self.args + ["--send"])
        self.popen.assert_not_called()
        self.push.assert_not_called()

    def test_invalid_parameters_fail_before_render(self):
        for extras in (["--details"], ["--start", "25"], ["--end", "0"],
                       ["--out", str(self.root / "#")], ["--sen"]):
            with self.subTest(extra=extras), self.assertRaises(SystemExit):
                app.main(self.args + extras)
        self.assertFalse(self.out.exists())
        self.popen.assert_not_called()
        self.push.assert_not_called()

    def test_invalid_token_fails_closed(self):
        for value in ("", "SPT_", "AT_example", DUMMY + "\n", DUMMY * 50):
            os.environ[app.ENV_NAME] = value
            with self.assertRaises(SystemExit):
                app.main(self.args + ["--send"])
        self.assertNotIn(DUMMY, self.console.getvalue())
        self.popen.assert_not_called()
        self.push.assert_not_called()


class TransportTests(unittest.TestCase):
    def setUp(self):
        factory = patch.object(app.http.client, "HTTPSConnection")
        self.factory = factory.start()
        self.addCleanup(factory.stop)
        self.conn = self.factory.return_value
        self.reply = self.conn.getresponse.return_value
        self.reply.status = 200
        self.reply.read.return_value = b'{"code":1000,"data":[{"code":1000}]}'

    def test_tls_destination_and_payload(self):
        self.assertTrue(app.push(DUMMY, app.MESSAGES[0]))
        self.assertEqual(self.factory.call_args.args, ("wxpusher.zjiecode.com",))
        opts = self.factory.call_args.kwargs
        self.assertEqual(opts["timeout"], 6)
        self.assertEqual(opts["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(opts["context"].check_hostname)
        method, path, body, _ = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/api/send/message/simple-push"))
        self.assertEqual(json.loads(body), {
            "spt": DUMMY, "contentType": 1, "content": app.MESSAGES[0],
        })
        self.conn.close.assert_called_once()

    def test_bad_responses_are_not_accepted(self):
        for raw in (
            b"{}", b"null", b"invalid", b"0" * 65537,
            b'{"code":1000,"data":[]}',
            b'{"code":1001,"data":[{"code":1000}]}',
            b'{"code":1000,"data":[{"code":1001}]}',
            b'{"code":1000,"data":[{"code":1000},{"code":1000}]}',
            b'{"code":1000,"success":false,"data":[{"code":1000}]}',
            b'{"code":1000,"data":[{"code":1000,"success":false}]}',
            b'{"code":"1000","data":[{"code":1000}]}',
        ):
            with self.subTest(response=raw[:80]):
                self.reply.read.return_value = raw
                self.assertFalse(app.push(DUMMY, app.MESSAGES[0]))

    def test_no_redirect_or_retry(self):
        self.reply.status = 307
        self.assertFalse(app.push(DUMMY, app.MESSAGES[0]))
        self.conn.request.assert_called_once()
        self.reply.read.assert_not_called()

    def test_no_token_or_api_echo_on_transport_error(self):
        self.conn.request.side_effect = TimeoutError(DUMMY)
        console = io.StringIO()
        with contextlib.redirect_stderr(console), contextlib.redirect_stdout(console):
            self.assertFalse(app.push(DUMMY, app.MESSAGES[0]))
        self.assertEqual(console.getvalue(), "")
        self.conn.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
