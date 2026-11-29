"""Offline signature/entropy secret scan of tracked and unignored repo files.

Reports only paths, line numbers and rule names; never prints matching values.
This is a local release check, not a replacement for server-side secret scanning.
"""

import math
from pathlib import Path
import re
import subprocess
import sys

RULES = {
    'private-key': re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----'),
    'github-token': re.compile(rb'\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{60,255})\b'),
    'aws-access-key': re.compile(rb'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b'),
    'google-api-key': re.compile(rb'\bAIza[A-Za-z0-9_-]{35}\b'),
    'slack-token': re.compile(rb'\bxox[baprs]-[A-Za-z0-9-]{20,}\b'),
    'openai-key': re.compile(rb'\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}\b'),
    'credential-url': re.compile(rb'https?://[^\s/:]+:[^\s/@]{8,}@'),
}
ASSIGNMENT = re.compile(
    rb'''(?i)(?:api[_-]?key|secret|password|access[_-]?token)\s*[=:]\s*["']([A-Za-z0-9_+/=.-]{20,})["']'''
)


def findings(data):
    for name, pattern in RULES.items():
        for match in pattern.finditer(data):
            yield data[:match.start()].count(b'\n') + 1, name
    for match in ASSIGNMENT.finditer(data):
        value = match.group(1)
        entropy = -sum((value.count(c) / len(value)) * math.log2(value.count(c) / len(value)) for c in set(value))
        if entropy >= 3.5:
            yield data[:match.start()].count(b'\n') + 1, 'high-entropy-credential'


def main():
    root = Path(__file__).resolve().parents[1]
    names = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=root)
    count, failures = 0, 0
    for name in sorted(set(names.split(b'\0')) - {b''}):
        path = root / name.decode('utf-8')
        if not path.is_file() or path.is_symlink():
            continue
        count += 1
        for line, rule in findings(path.read_bytes()):
            print(f'{path.relative_to(root)}:{line}: {rule}')
            failures += 1
    print(f'Secret scan: {count} files, {failures} findings')
    return int(bool(failures))


if __name__ == '__main__':
    sys.exit(main())
