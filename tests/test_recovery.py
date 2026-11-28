import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('recovery', Path(__file__).resolve().parents[1]/'libexec/workproxy-recovery.py')
m = importlib.util.module_from_spec(spec)
with patch.dict(os.environ, HOME='/nonexistent-swvpn-test-home'):
    spec.loader.exec_module(m)
IP = '8.8.8.8'


class HealthTests(unittest.TestCase):
    def test_error_text_is_never_an_ip_even_with_zero_exit(self):
        run = Mock(return_value=subprocess.CompletedProcess([], 0, 'Failed to launch: exit status 28.', ''))
        with self.assertRaises(RuntimeError): m.probe('/unused', 34223, IP, run)

    def test_nonzero_exit_cannot_be_healthy_even_with_valid_body(self):
        run = Mock(return_value=subprocess.CompletedProcess([], 28, IP, ''))
        with self.assertRaises(RuntimeError): m.probe('/unused', 34223, IP, run)

    def test_timeout_uses_independent_endpoint(self):
        run = Mock(side_effect=[subprocess.TimeoutExpired('ssh', 12),
                               subprocess.CompletedProcess([], 0, f'fl=test\nip={IP}\n', '')])
        self.assertEqual(m.probe('/unused', 34223, IP, run), IP)
        self.assertEqual(run.call_count, 2)

    def test_unexpected_exit_is_a_failure_not_a_fallback_success(self):
        run = Mock(return_value=subprocess.CompletedProcess([], 0, '1.1.1.1', ''))
        with self.assertRaisesRegex(RuntimeError, 'Unexpected exit IP'):
            m.probe('/unused', 34223, IP, run)
        self.assertEqual(run.call_count, 1)

    def test_private_and_malformed_addresses_rejected(self):
        for value in ['127.0.0.1', '192.168.1.1', '999.1.2.3', IP+'\nerror', '']:
            with self.subTest(value=value), self.assertRaises(ValueError): m.parse_ip(value)

    def test_invalid_port_never_reaches_ssh(self):
        run = Mock()
        for value in ['0', '-1', '65536', '34223; touch /tmp/no', '']:
            with self.assertRaises(ValueError): m.probe('/unused', value, IP, run)
        run.assert_not_called()


class SupervisorTests(unittest.TestCase):
    def state(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        p = Path(td.name)
        (p/'remote-port').write_text('34223\n')
        (p/'recovery-enabled').touch()
        return p

    def test_adopts_without_restarting_or_rewriting_port(self):
        p = self.state(); create = Mock()
        ticks = []
        def sleep(_):
            ticks.append(1)
            if len(ticks) == 2: (p/'recovery-enabled').unlink()
        m.Supervisor(p, check=lambda _: True, popen=create, sleeper=sleep).run()
        create.assert_not_called()
        self.assertEqual((p/'remote-port').read_text(), '34223\n')

    def test_two_failures_retry_the_same_forward(self):
        p = self.state(); calls = []; forwards = []; children = []
        def create(args, **kwargs):
            calls.append(args)
            child = Mock(); child.poll.return_value = None; child.returncode = 255
            children.append(child)
            return child
        def forward(control, port):
            forwards.append(port); children[-1].poll.return_value = 255
            if len(forwards)==2:(p/'recovery-enabled').unlink()
            return False
        def check(_):return bool(children and children[-1].poll() is None)
        m.Supervisor(p, check=check, popen=create, sleeper=lambda _: None,forward=forward).run()
        self.assertEqual(len(calls), 2)
        self.assertEqual(forwards,[34223,34223])
        for args in calls:
            self.assertNotIn('-R',args)
            self.assertIn('ExitOnForwardFailure=yes', args)
        self.assertEqual((p/'remote-port').read_text(), '34223\n')

    def test_off_does_not_create_connection(self):
        p = self.state(); (p/'recovery-enabled').unlink(); create = Mock()
        m.Supervisor(p, check=lambda _: False, popen=create).run()
        create.assert_not_called()

    def test_off_stops_only_its_own_child(self):
        p = self.state(); child = Mock(); child.returncode = -15
        child.poll.return_value = None
        child.terminate.side_effect = lambda: setattr(child.poll, 'return_value', -15)
        def sleep(_): (p/'recovery-enabled').unlink(missing_ok=True)
        m.Supervisor(p, check=lambda _: False, popen=lambda *a, **k: child, sleeper=sleep).run()
        child.terminate.assert_called_once()
        child.kill.assert_not_called()


if __name__ == '__main__': unittest.main()
