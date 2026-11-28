#!/usr/bin/env python3
"""Copy files and render user LaunchAgents. Never load jobs or change networking."""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import sys

ROOT = Path(__file__).resolve().parent


def plan(home):
    programs = {
        home / '.local/bin/swvpn': ROOT / 'bin/swvpn',
        **{home / '.swvpn/bin' / name: ROOT / 'libexec' / name for name in (
            'workproxy', 'workproxy-recovery.py', 'workproxy-session', 'swvpn_config.py')},
    }
    state = home / 'Library/Application Support/SWVPN'
    work = home / '.swvpn/workproxy'
    bridge = home / '.swvpn/http-bridge'
    jobs = {
        'local.swvpn': ([str(home / '.local/bin/swvpn'), '_supervise'], state / 'launchd.log'),
        'local.swvpn-http-bridge': ([str(bridge / 'venv/bin/pproxy'), '-l',
            'http://127.0.0.1:8118', '-r', 'socks5://127.0.0.1:9090'], bridge / 'bridge.log'),
        'local.workproxy': (['/bin/zsh', str(home / '.swvpn/bin/workproxy-session')], work / 'ssh.log'),
        'local.workproxy-recovery': ([sys.executable,
            str(home / '.swvpn/bin/workproxy-recovery.py'), 'supervise'], work / 'recovery.log'),
    }
    files = {dst: (src.read_bytes(), 0o700) for dst, src in programs.items()}
    for label, (argv, logfile) in jobs.items():
        job = {'Label': label, 'ProgramArguments': argv, 'RunAtLoad': False,
               'StandardOutPath': str(logfile), 'StandardErrorPath': str(logfile),
               'EnvironmentVariables': {'HOME': str(home), 'PATH':
                   f'{Path(sys.executable).parent}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'}}
        files[home / 'Library/LaunchAgents' / (label + '.plist')] = (plistlib.dumps(job), 0o600)
    config = home / '.config/swvpn/.env'
    if not config.exists():
        local = ROOT / '.env'
        files[config] = ((local if local.exists() else ROOT / '.env.example').read_bytes(), 0o600)
    return files, [state, work, bridge]


def install(home, dry_run=False):
    home = Path(home).expanduser().resolve()
    files, directories = plan(home)
    # Refuse upgrades over an existing installation, including legacy labels.
    conflicts = [path for path in files if path.exists()]
    conflicts.extend(home.glob('Library/LaunchAgents/*swvpn*.plist'))
    conflicts.extend(home.glob('Library/LaunchAgents/*workproxy*.plist'))
    if conflicts:
        raise ValueError('Existing installation detected. No files changed. Stage a fresh copy with --home DIR; migrate only after reviewing and stopping the old setup.')
    if dry_run:
        for path in files:
            print(path)
        return
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path, (data, mode) in files.items():
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Exclusive creation prevents overwriting a concurrently created file.
        with path.open('xb') as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
    print('Files installed. No jobs started and no network settings changed.')
    print(f'Edit {home / ".config/swvpn/.env"} and your SSH config before connecting.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=Path.home(), help='Target home; use a scratch directory to stage safely')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    try:
        install(args.home, args.dry_run)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')
