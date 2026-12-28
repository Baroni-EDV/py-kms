"""Local Python compatibility tests. No external service or installation required."""

import contextlib
import io
import logging
import socket
import sys
import threading
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'py-kms'
sys.path.insert(0, str(SOURCE))

import pykms_Client as client
import pykms_Server as server
from Etrigan import Etrigan
from pykms_Filetimes import dt_to_filetime, filetime_to_dt
from pykms_Format import ShellMessage
from pykms_PidGenerator import _random_date


class CompatibilityTests(unittest.TestCase):
        def test_sources_compile(self):
                for path in SOURCE.glob('*.py'):
                        with self.subTest(path=path.name):
                                compile(path.read_bytes(), str(path), 'exec')

        def test_help(self):
                for parse in (server.server_options, client.client_options):
                        with self.subTest(parser=parse.__name__):
                                output = io.StringIO()
                                with patch.object(sys, 'argv', ['pykms', '--help']), contextlib.redirect_stdout(output):
                                        with self.assertRaises(SystemExit) as result:
                                                parse()
                                self.assertEqual(result.exception.code, 0)
                                self.assertIn('--logfile', output.getvalue())

        def test_default_server_options(self):
                with patch.dict(server.srv_config, clear=True), patch.object(sys, 'argv', ['pykms_Server.py']):
                        server.server_options()
                        self.assertEqual(server.srv_config['port'], 1688)
                        self.assertNotIn('operation', server.srv_config)
                        self.assertIsNone(server.serverthread.ident)

        def test_daemon_callbacks(self):
                received = []

                class Worker:
                        def start(self):
                                return 0, 'worker'

                        def join(self, worker):
                                received.append(worker)

                def finish(worker):
                        received.append(worker)

                daemon = Etrigan('unused.pid')
                worker = Worker()
                daemon.execute([worker.start, worker.join, finish])
                self.assertEqual(received, ['worker', 'worker'])

        def test_daemon_start_defers_threads(self):
                args = ['pykms_Server.py', '-F', 'FILEOFF', '-y', 'etrigan', 'start']
                logger = logging.Logger('test')
                with contextlib.ExitStack() as stack:
                        stack.enter_context(patch.dict(server.srv_config, clear=True))
                        stack.enter_context(patch.object(sys, 'argv', args))
                        stack.enter_context(patch.object(server, 'loggersrv', logger))
                        stack.enter_context(patch.object(ShellMessage, 'asyncmsgsrv', False))
                        stack.enter_context(patch.object(ShellMessage, 'viewsrv', True))
                        daemon = stack.enter_context(patch.object(server, 'server_daemon'))
                        start = stack.enter_context(patch.object(threading.Thread, 'start'))
                        server.server_main_terminal()
                        for handler in logger.handlers:
                                stack.callback(handler.close)
                        daemon.assert_called_once_with()
                        start.assert_not_called()

        def test_utc_round_trip(self):
                stamp = datetime(2024, 2, 29, 12, 34, 56, 123456)
                self.assertEqual(filetime_to_dt(dt_to_filetime(stamp.replace(tzinfo=timezone.utc))), stamp)

        def test_integer_date_bounds(self):
                start = date(2000, 1, 1)
                result = _random_date(start)
                self.assertLessEqual(start, result)
                self.assertLessEqual(result, date.today())

        def test_loopback_start_and_stop(self):
                config = dict(ip='127.0.0.1', port=0, hwid=bytes(8), timeoutidle=None)
                with patch.dict(server.srv_config, config, clear=True), server.server_create() as listener:
                        sock = listener.multisock.socks[0]
                        self.assertEqual(sock.getsockname()[0], '127.0.0.1')
                        self.assertTrue(sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN))
                        waiting = threading.Event()

                        class Selector(listener._ServerSelector):
                                def select(self, timeout=None):
                                        waiting.set()
                                        return super().select(timeout)

                        listener._ServerSelector = Selector
                        with patch.object(threading, 'excepthook') as on_error:
                                thread = threading.Thread(target=listener.pykms_serve, daemon=True)
                                thread.start()
                                try:
                                        self.assertTrue(waiting.wait(timeout=3))
                                finally:
                                        listener.shutdown()
                                        thread.join(timeout=3)
                                self.assertFalse(thread.is_alive())
                                on_error.assert_not_called()
                for closed in (sock, listener.r_service, listener.w_service):
                        self.assertEqual(closed.fileno(), -1)


if __name__ == '__main__':
        unittest.main()
