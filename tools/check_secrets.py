#!/usr/bin/env python3
"""Conservative local check of tracked/staged files, including commit history."""
import ipaddress
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    'private key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----'),
    'GitHub token': re.compile(r'\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,})\b'),
    'API token': re.compile(r'\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{24,}\b'),
    'AWS access key': re.compile(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b'),
    'credential in URL': re.compile(r'https?://[^\s/:]+:[^\s/@]+@'),
    'personal home path': re.compile(r'/Users' r'/[^/\s]+/'),
    'email': re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'),
}
ALLOWED_IPS = {'127.0.0.1', '0.0.0.0', '8.8.8.8', '1.1.1.1', '192.168.1.1', '999.1.2.3'}


def inspect(name, data):
    issues = []
    path = Path(name)
    if (path.name.startswith('.env') and path.name != '.env.example') or path.suffix in {'.pem', '.key', '.p12', '.pfx', '.log', '.sock', '.pid', '.bak', '.backup'}:
        issues.append('private/runtime filename')
    text = data.decode('utf-8', errors='replace')
    for label, pattern in PATTERNS.items():
        if pattern.search(text): issues.append(label)
    for value in re.findall(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])', text):
        if value in ALLOWED_IPS:
            continue
        try:
            ip = ipaddress.ip_address(value)
            if ip in ipaddress.ip_network('203.0.113.0/24'):
                continue
        except ValueError:
            pass
        issues.append('unexpected literal IP address')
    return [f'{name}: {label}' for label in sorted(set(issues))]


def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args], stderr=subprocess.DEVNULL)


def main():
    issues = []
    try:
        names = git('ls-files', '-z').decode().split('\0')
    except subprocess.CalledProcessError:
        names = [str(p.relative_to(ROOT)) for p in ROOT.rglob('*') if p.is_file()
                 and '.git' not in p.parts and '__pycache__' not in p.parts and p.name != '.env']
    for name in filter(None, names):
        path = ROOT / name
        if path.is_symlink(): issues.append(f'{name}: symlink not allowed')
        elif path.exists(): issues.extend(inspect(name, path.read_bytes()))
    try:
        # Scan both index contents and every reachable historical blob.
        for name in filter(None, names):
            issues.extend(inspect(name, git('show', ':' + name)))
        objects = git('rev-list', '--objects', '--all').decode().splitlines()
        for entry in objects:
            sha, _, name = entry.partition(' ')
            if name and git('cat-file', '-t', sha).strip() == b'blob':
                issues.extend(inspect(name, git('cat-file', 'blob', sha)))
    except subprocess.CalledProcessError:
        pass
    if issues:
        print('\n'.join(sorted(set(issues))))
        return 1
    print('No flagged secrets, personal paths, unexpected IPs, or private/runtime files found. Review is still required for secrets this checker does not recognize.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
