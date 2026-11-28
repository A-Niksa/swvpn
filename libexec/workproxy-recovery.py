#!/usr/bin/env python3
"""Recover only the work-server SSH forward. Never manage the Mac network."""
import fcntl
import ipaddress
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

# The same literal .env parser is shared by both shell controllers.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from swvpn_config import load
HOST = load(Path.home() / '.config/swvpn/.env')['WORK_SSH_HOST']


def clean_env():
    return {k: v for k, v in os.environ.items()
            if k.lower() not in {'http_proxy', 'https_proxy', 'all_proxy'}}


def port_number(value):
    if not str(value).isdigit() or not 1024 <= int(value) <= 65535:
        raise ValueError('Invalid saved remote port; refusing to change it')
    return int(value)


def ssh_args(control):
    return ['/usr/bin/ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8',
            '-S', str(control)]


def master_up(control):
    if not Path(control).exists():
        return False
    try:
        r = subprocess.run(ssh_args(control) + ['-O', 'check', HOST],
                           env=clean_env(), capture_output=True, timeout=4)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def attach_forward(control, port):
    port = port_number(port)
    try:
        r = subprocess.run(ssh_args(control) + ['-O', 'forward', '-R',
                           f'127.0.0.1:{port}:127.0.0.1:8118', HOST],
                           env=clean_env(), capture_output=True, text=True, timeout=12)
        if r.returncode:
            print('Forward failed: ' + r.stderr.strip(), file=sys.stderr, flush=True)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def parse_ip(body, trace=False):
    value = body.strip()
    if trace:
        matches = [s[3:] for s in value.splitlines() if s.startswith('ip=')]
        if len(matches) != 1:
            raise ValueError('No unique IP address in response')
        value = matches[0]
    ip = ipaddress.ip_address(value)
    if ip.version != 4 or not ip.is_global:
        raise ValueError('Response is not a public IPv4 address')
    return str(ip)


def probe(control, port, expected, runner=subprocess.run):
    port = port_number(port)
    errors = []
    for url, trace in [('https://api.ipify.org', False),
                       ('https://www.cloudflare.com/cdn-cgi/trace', True)]:
        # The only interpolated value is a validated integer. No remote writes.
        command = ("curl -q --noproxy '' -4 -fsS --connect-timeout 4 --max-time 8 "
                   f"-x http://127.0.0.1:{port} {url}")
        try:
            r = runner(ssh_args(control) + [HOST, command], env=clean_env(),
                       capture_output=True, text=True, timeout=12)
            if r.returncode:
                errors.append(f'{url}: SSH/curl exit {r.returncode}')
                continue
            actual = parse_ip(r.stdout, trace)
            if expected and actual != expected:
                raise RuntimeError(f'Unexpected exit IP {actual}; expected {expected}')
            return actual
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            errors.append(f'{url}: {type(exc).__name__}')
    raise RuntimeError('Health check failed: ' + '; '.join(errors))


class Supervisor:
    def __init__(self, state, check=master_up, popen=subprocess.Popen, sleeper=time.sleep,
                 forward=attach_forward):
        self.state = Path(state)
        self.control = self.state / 'master.sock'
        self.desired = self.state / 'recovery-enabled'
        self.check = check
        self.popen = popen
        self.sleeper = sleeper
        self.forward = forward
        self.stopping = False
        self.child = None
        self.announced = False

    def log(self, text):
        print(time.strftime('[%Y-%m-%d %H:%M:%S] ') + text, flush=True)

    def pause(self, seconds):
        for _ in range(seconds):
            if self.stopping or not self.desired.exists():
                return
            self.sleeper(1)

    def command(self):
        return ssh_args(self.control) + [
            '-M', '-N', '-T', '-o', 'ControlPersist=no',
            '-o', 'ExitOnForwardFailure=yes',
            '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3', HOST]

    def run(self):
        delay = 3
        try:
            while self.desired.exists() and not self.stopping:
                if self.check(self.control):
                    if not self.announced:
                        self.log('Monitoring existing work tunnel; no connection restarted')
                        self.announced = True
                    delay = 3
                    self.pause(5)
                    continue
                self.announced = False
                port = port_number((self.state / 'remote-port').read_text().strip())
                # Do not unlink a live or unfamiliar control socket.
                if self.control.exists():
                    try:
                        owner = subprocess.run(['/usr/sbin/lsof', '-t', str(self.control)],
                                               capture_output=True, timeout=4)
                    except (OSError, subprocess.TimeoutExpired):
                        self.log('Cannot verify control socket ownership; leaving it untouched')
                        self.pause(5)
                        continue
                    if owner.returncode == 0 or owner.stdout.strip():
                        self.log('Control socket still has an owner; waiting for SSH to exit')
                        self.pause(5)
                        continue
                    st = self.control.lstat()
                    import stat
                    if st.st_uid != os.getuid() or not stat.S_ISSOCK(st.st_mode):
                        raise RuntimeError('Refusing to remove an unfamiliar control path')
                    self.control.unlink()
                self.log(f'Reconnecting work SSH on the same remote port {port}')
                started = time.monotonic()
                try:
                    self.child = self.popen(self.command(), env=clean_env())
                except OSError as exc:
                    self.log(f'Cannot start work SSH: {exc}')
                    self.pause(delay)
                    delay = min(delay * 2, 30)
                    continue
                # Teleport accepts this forward after the control session is ready.
                # Requesting -R during initial SSH startup fails on this server.
                ready = False
                for _ in range(15):
                    if self.child.poll() is not None or self.stopping or not self.desired.exists():
                        break
                    if self.check(self.control):
                        ready = self.forward(self.control, port)
                        break
                    self.sleeper(1)
                if ready:
                    self.log(f'Restored work forward on stable port {port}')
                    while self.child.poll() is None and self.desired.exists() and not self.stopping:
                        self.sleeper(1)
                if self.child.poll() is None:
                    self.child.terminate()
                    try:
                        self.child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.child.kill()
                        self.child.wait(timeout=3)
                rc = self.child.returncode
                self.child = None
                self.log(f'Work SSH exited with status {rc}')
                if time.monotonic() - started >= 60:
                    delay = 3
                self.pause(delay)
                delay = min(delay * 2, 30)
        finally:
            if self.child is not None and self.child.poll() is None:
                self.child.terminate()
                try:
                    self.child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.child.kill()
                    self.child.wait(timeout=3)
            self.log('Work recovery monitor stopped')


def main():
    state = Path.home() / '.swvpn/workproxy'
    if len(sys.argv) > 1 and sys.argv[1] == 'probe':
        print(probe(state / 'master.sock', sys.argv[2], sys.argv[3]))
        return
    if sys.argv[1:] != ['supervise']:
        raise ValueError('Usage: workproxy-recovery.py supervise | probe PORT EXPECTED_IP')
    state.mkdir(exist_ok=True)
    with (state / 'recovery.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        supervisor = Supervisor(state)
        def stop(*_):
            supervisor.stopping = True
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        supervisor.run()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'Workproxy: {exc}', file=sys.stderr, flush=True)
        sys.exit(1)
