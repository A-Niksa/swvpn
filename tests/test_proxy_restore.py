from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).parent
SOURCE = (ROOT.parent/'bin/swvpn').read_text()
BLOCK = SOURCE[SOURCE.index('proxy_value() {'):SOURCE.index('\nhealthcheck() {')]
BLOCK = BLOCK.replace('/usr/bin/sudo /usr/sbin/networksetup', 'mock_networksetup')
assert '/usr/bin/sudo' not in BLOCK
OFF = SOURCE[SOURCE.index('cmd_off() {'):SOURCE.index('\ncmd_status() {')]
OFF = OFF.replace('/usr/bin/sudo -v', 'true')
assert '/usr/bin/sudo' not in OFF

HARNESS = r'''
SOCKS_HOST=127.0.0.1
SOCKS_PORT=9090
NETWORK_SERVICE=Wi-Fi
SWVPN_BACKUP_FILE="$TEST_DIR/backup"
SWVPN_ENABLED_FILE="$TEST_DIR/enabled"
SWVPN_DESIRED_FILE="$TEST_DIR/desired"
SWVPN_ACTIVE_FILE="$TEST_DIR/active"
SWVPN_SSH_PID_FILE="$TEST_DIR/ssh.pid"
SWVPN_SUPERVISOR_PID_FILE="$TEST_DIR/supervisor.pid"
SWVPN_WORKPROXY="$TEST_DIR/workproxy"
proxy_value() {
 case "$1" in Enabled) n=1;; Server) n=2;; Port) n=3;; *) n=4;; esac
 sed -n "${n}p" "$TEST_DIR/state"
}
mock_networksetup() {
 printf '%s\n' "$*" >> "$TEST_DIR/calls"
 [ "${FAIL_SET:-0}" = 0 ] || return 1
 enabled="$(sed -n '1p' "$TEST_DIR/state")"
 server="$(sed -n '2p' "$TEST_DIR/state")"
 port="$(sed -n '3p' "$TEST_DIR/state")"
 case "$1" in
  -setsocksfirewallproxy) server="$3"; port="$4";;
  -setsocksfirewallproxystate) if [ "$3" = on ]; then enabled=Yes; else enabled=No; fi;;
  *) return 9;;
 esac
 printf '%s\n' "$enabled" "$server" "$port" 0 > "$TEST_DIR/state"
}
acquire_lock() { :; }
network_service_exists() { return 0; }
stop_pid_file() {
 [ "$(proxy_value Enabled)" = No ] || { echo 'Tunnel would stop before proxy disabled' >&2; exit 8; }
 printf '%s\n' stopped >> "$TEST_DIR/stops"
}
listener_is_up() { return 1; }
notify() { :; }
log() { :; }
die() { echo "$*" >&2; exit 1; }
'''


class RestoreTests(unittest.TestCase):
    def run_case(self, commands, state='Yes\n127.0.0.1\n9090\n0\n', backup=None,
                 expected_rc=0):
        import os
        with tempfile.TemporaryDirectory() as td:
            p = Path(td); (p/'state').write_text(state)
            if backup is not None: (p/'backup').write_text(backup)
            (p/'workproxy').write_text('#!/bin/bash\nexit 0\n'); (p/'workproxy').chmod(0o700)
            env = dict(os.environ, TEST_DIR=td)
            r = subprocess.run(['/bin/bash','--noprofile','--norc','-c',
                                'set -eu\n'+BLOCK+OFF+HARNESS+'\n'+commands],
                               env=env,capture_output=True,text=True,timeout=5)
            self.assertEqual(r.returncode,expected_rc,r.stdout+r.stderr)
            return {x.name:x.read_text() for x in p.iterdir() if x.is_file()}

    def test_stale_enabled_self_proxy_saved_as_disabled(self):
        d=self.run_case('save_proxy_backup')
        self.assertEqual(d['backup'],'No\n127.0.0.1\n9090\n0\n')

    def test_bad_existing_backup_repaired(self):
        d=self.run_case('save_proxy_backup',backup='Yes\n127.0.0.1\n9090\n0\n')
        self.assertTrue(d['backup'].startswith('No\n'))

    def test_preserves_original_disabled_baseline_on_repeated_start(self):
        old='No\n\n0\n0\n'
        d=self.run_case('save_proxy_backup; save_proxy_backup',backup=old)
        self.assertEqual(d['backup'],old)

    def test_preserves_real_external_baseline_while_self_proxy_active(self):
        old='Yes\nproxy.example\n3128\n0\n'
        d=self.run_case('save_proxy_backup',backup=old)
        self.assertEqual(d['backup'],old)

    def test_saves_new_external_proxy_exactly(self):
        state='Yes\nproxy.example\n3128\n0\n'
        d=self.run_case('save_proxy_backup',state=state)
        self.assertEqual(d['backup'],state)

    def test_old_self_backup_never_restored_enabled(self):
        d=self.run_case('restore_proxy',backup='Yes\n127.0.0.1\n9090\n0\n')
        self.assertTrue(d['state'].startswith('No\n'))
        self.assertNotIn('Wi-Fi on',d['calls'])

    def test_restores_real_external_enabled_proxy(self):
        old='Yes\nproxy.example\n3128\n0\n'
        d=self.run_case('restore_proxy',backup=old)
        self.assertEqual(d['state'],old)

    def test_restores_external_disabled_proxy(self):
        old='No\nproxy.example\n3128\n0\n'
        d=self.run_case('restore_proxy',backup=old)
        self.assertEqual(d['state'],old)

    def test_missing_or_corrupt_backup_disables_only_own_proxy(self):
        for old in (None,'','garbage\n'):
            with self.subTest(old=old):
                d=self.run_case('restore_proxy',backup=old)
                self.assertTrue(d['state'].startswith('No\n'))

    def test_missing_backup_leaves_unrelated_proxy_alone(self):
        state='Yes\nproxy.example\n3128\n0\n'
        d=self.run_case('restore_proxy',state=state)
        self.assertEqual(d['state'],state);self.assertNotIn('calls',d)

    def test_invalid_disabled_backup_is_not_applied(self):
        d=self.run_case('restore_proxy',backup='No\nproxy.example\n99999\n0\n')
        self.assertTrue(d['state'].startswith('No\n'))
        self.assertNotIn('-setsocksfirewallproxy ',d['calls'])

    def test_set_failure_is_reported(self):
        self.run_case('FAIL_SET=1; restore_proxy',backup='Yes\n127.0.0.1\n9090\n0\n',expected_rc=1)

    def test_full_off_disables_proxy_before_tunnel_stop(self):
        d=self.run_case('cmd_off',backup='Yes\n127.0.0.1\n9090\n0\n')
        self.assertTrue(d['state'].startswith('No\n'))
        self.assertEqual(d['stops'],'stopped\nstopped\n')
        self.assertNotIn('backup',d)


if __name__=='__main__':unittest.main()
