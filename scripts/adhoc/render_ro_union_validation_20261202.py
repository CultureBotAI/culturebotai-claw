"""Render the two RO union validation provenance proposals (issues 220/228/267).

This read-only publication successor was not used for the historical validation
operations. The input carries hashes of those exact private producer bytes.
It executes no validation, build, import observation, Git or network operation.
"""
import argparse
import hashlib
import json
import os
import re
import stat
from pathlib import Path


def require(value, message):
    if not value:
        raise ValueError(message)


def read_file(path):
    path = Path(path)
    require(not any(p.is_symlink() for p in (path, *path.parents)), 'symlink input')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_size <= 2_000_000, 'bounded regular input required')
        raw = stream.read()
        after = os.fstat(stream.fileno())
    require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns), 'input changed')
    return raw


def check_public(value):
    if isinstance(value, dict):
        for key, item in value.items():
            require(key not in {'cwd', 'argv', 'command', 'environment', 'env', 'session_id', 'pid', 'pgid', 'uuid'}, 'private field')
            check_public(item)
    elif isinstance(value, list):
        for item in value:
            check_public(item)
    elif isinstance(value, str):
        require(not value.startswith(('/', '~', 'file:')), 'absolute path')
        require(not re.search(r'/(?:Users|private|var|tmp)/|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', value, re.I), 'private path or identity')
        require('\x00' not in value, 'NUL value')


def render(data):
    require(data['schema'] == 'ro-union-validation-public-proposal/v1', 'schema')
    candidate = data['candidate']
    require(candidate in {'shared', 'combined_edge'}, 'fixed candidate')
    require(len(data['source_files']) == (4 if candidate == 'shared' else 12), 'candidate extent')
    require(data['scientific_approval'] is False and data['calibration_credit'] == data['production_credit'] == 0, 'scope')
    require(data['publication']['published'] is False, 'proposal only')
    if candidate == 'combined_edge':
        require(data['full_suite']['terminal'] is None, 'this proposal binds no combined terminal')
    title = 'Shared RO union qualification resources' if candidate == 'shared' else 'Combined Edge RO union profile'
    rows = ['# ' + title + ' — validation proposal', '',
            'Prepared from retained evidence on 2026-12-02. This document and its hash companion are unissued publication proposals.', '']
    rows.extend(data['narrative_paragraphs'])
    rows.extend(['', '| Operation | Child exit | Supervisor exit | Preserved-state check | Receipt SHA256 |',
                 '| --- | ---: | ---: | --- | --- |'])
    for operation in data['operations']:
        rows.append('| ' + operation['label'] + ' | ' + str(operation['child_exit']) + ' | ' + str(operation['reported_exit']) + ' | ' + str(operation['post_guard']) + ' | ' + operation['receipt']['sha256'] + ' |')
    rows.extend(['', 'Exact candidate files:', '', '| Repository path | SHA256 |', '| --- | --- |'])
    for item in data['source_files']:
        rows.append('| ' + item['repository_path'] + ' | ' + item['sha256'] + ' |')
    rows.extend(['', 'The adjacent `executions.json` records result, stream, review and historical producer hashes. Private paths, identities, commands and source bodies are omitted. Hashes identify retained records; they do not make those private records publicly accessible.', '',
                 'The parameterized rendering helper accompanies this proposal. It is newly authored publication tooling, not the source used to run the historical checks. The exact historical producer bytes remain privately retained; their hash mapping does not assert re-execution or satisfy any separate execution-helper publication requirement.', '',
                 'No scientific approval, native admission, calibration credit or production credit follows from this engineering evidence. Package freeze, exact action bindings and an excluded production-path canary remain separate requirements.', ''])
    return '\n'.join(rows).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    raw = read_file(args.manifest)
    require(hashlib.sha256(raw).hexdigest() == args.manifest_sha256, 'manifest hash')
    data = json.loads(raw)
    check_public(data)
    result = render(data)
    target = args.output.absolute()
    require(not any(p.is_symlink() for p in (target, *target.parents)), 'symlink output')
    require(target.parent.is_dir(), 'existing output parent')
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400), 'wb') as stream:
        stream.write(result)
        stream.flush()
        os.fsync(stream.fileno())
    require(read_file(target) == result and read_file(args.manifest) == raw, 'readback')
    descriptor = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    print(json.dumps({'sha256': hashlib.sha256(result).hexdigest(), 'bytes': len(result),
                      'historical_operations_reexecuted': 0}, sort_keys=True))


if __name__ == '__main__':
    main()
