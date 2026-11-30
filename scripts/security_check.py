"""Small, offline working-tree guard. Not a replacement for historical secret scanning."""
import re
import subprocess
from pathlib import Path


SIGNATURES = [re.compile(pattern.encode()) for pattern in (
    r'AKIA[0-9A-Z]{16}', r'gh[pousr]_[A-Za-z0-9]{36,}',
    r'github_pat_[A-Za-z0-9_]{40,}', r'AIza[0-9A-Za-z_-]{35}',
    r'sk-(?:proj-|ant-)?[A-Za-z0-9_-]{32,}',
    r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
    r'eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{20,}',
)]


def sensitive_file(name):
    path = Path(name)
    lower = name.lower()
    return ((path.name.startswith('.env') and path.name != '.env.example') or
            path.suffix.lower() in {'.pem', '.key', '.p12', '.pfx', '.dump', '.backup', '.db', '.sqlite3'} or
            lower.endswith(('.sql', '.sql.gz', '.sql.zip')) and not lower.startswith('migrations/') or
            path.name.lower().startswith('credentials') and path.suffix.lower() == '.json' or
            any(part in {'backups', '.secrets'} for part in path.parts))


def main():
    root = Path(__file__).resolve().parents[1]
    names = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=root).decode().split('\0')
    failures = []
    for name in sorted(set(filter(None, names))):
        path = root / name
        if sensitive_file(name):
            failures.append((name, 'sensitive filename'))
        elif path.is_file() and any(pattern.search(path.read_bytes()) for pattern in SIGNATURES):
            failures.append((name, 'credential signature'))
    for name, reason in failures:
        print(f'{name}: {reason}')  # Never print matched credentials.
    print(f'Security guard: {len(failures)} finding(s)')
    return bool(failures)


if __name__ == '__main__':
    raise SystemExit(main())
