#!/usr/bin/env python3
"""Read a small, literal .env format. Never execute values or expand variables."""
import ipaddress
from pathlib import Path
import re
import shlex
import sys

DEFAULTS = {
    'SELECTED_SERVER': '76', 'NETWORK_SERVICE': 'Wi-Fi',
    'EXIT_IP_76': '', 'EXIT_IP_87': '', 'WORKPROXY_ENABLED': 'no',
    'WORK_SSH_HOST': 'work-server', 'TELEPORT_PROXY': '', 'TELEPORT_CLUSTER': '',
    'TSH_BIN': 'tsh', 'HEALTHCHECK_URL': 'https://api.ipify.org',
    'HEALTHCHECK_INTERVAL': '45',
    'HEALTHCHECK_FALLBACK_URL': 'https://www.apple.com/library/test/success.html',
}


def load(path):
    values = dict(DEFAULTS)
    path = Path(path)
    if path.exists():
        for number, raw in enumerate(path.read_text().splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            key, sep, value = line.partition('=')
            key = key.strip()
            if not sep or key not in DEFAULTS:
                raise ValueError(f'Unsupported .env key on line {number}')
            parts = shlex.split(value, comments=True, posix=True)
            if len(parts) > 1:
                raise ValueError(f'Quote values containing spaces on line {number}')
            values[key] = parts[0] if parts else ''
    if values['SELECTED_SERVER'] not in {'76', '87'}:
        raise ValueError('SELECTED_SERVER must be 76 or 87')
    if values['WORKPROXY_ENABLED'] not in {'yes', 'no'}:
        raise ValueError('WORKPROXY_ENABLED must be yes or no')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', values['WORK_SSH_HOST']):
        raise ValueError('WORK_SSH_HOST must be a plain SSH config alias')
    interval = values['HEALTHCHECK_INTERVAL']
    if not interval.isdigit() or not 5 <= int(interval) <= 3600:
        raise ValueError('HEALTHCHECK_INTERVAL must be 5..3600 seconds')
    for key in ('HEALTHCHECK_URL', 'HEALTHCHECK_FALLBACK_URL'):
        if values[key] != 'off' and not values[key].startswith('https://'):
            raise ValueError(f'{key} must use HTTPS or be off')
    return values


def validate(values, profile):
    if profile not in {'76', '87'}:
        raise ValueError('Unknown profile')
    try:
        ip = ipaddress.ip_address(values['EXIT_IP_' + profile])
    except ValueError:
        raise ValueError('Set the selected EXIT_IP in your local .env') from None
    if ip.version != 4 or not ip.is_global:
        raise ValueError('Replace the example EXIT_IP with your actual public IPv4')


if __name__ == '__main__':
    try:
        mode, path = sys.argv[1:3]
        values = load(path)
        if mode == 'shell':
            for key, value in values.items():
                print(f'{key}={shlex.quote(value)}')
        elif mode == 'validate':
            validate(values, sys.argv[3])
        else:
            raise ValueError('Usage: swvpn_config.py shell PATH | validate PATH PROFILE')
    except (ValueError, OSError, IndexError) as exc:
        print(f'SWVPN configuration: {exc}', file=sys.stderr)
        sys.exit(1)
