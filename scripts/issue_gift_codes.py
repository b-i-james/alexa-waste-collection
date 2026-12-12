#!/usr/bin/env python3
"""Create a private code file and register its hashes in DynamoDB."""
import argparse
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys

ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
CODE_RE = re.compile(r'[0123456789ABCDEFGHJKMNPQRSTVWXYZ]{4}-[0123456789ABCDEFGHJKMNPQRSTVWXYZ]{4}')


def outside_git(path):
    parent = path.absolute().parent.resolve(strict=True)
    result = subprocess.run(['git', '-C', str(parent), 'rev-parse', '--show-toplevel'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode == 0:
        raise ValueError('code file must be outside a Git worktree')
    return parent / path.name


def create_file(path, count):
    path = outside_git(Path(path))
    codes = set()
    while len(codes) < count:
        raw = ''.join(secrets.choice(ALPHABET) for _ in range(8))
        codes.add('-'.join(raw[i:i + 4] for i in range(0, 8, 4)))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w', encoding='ascii') as handle:
        handle.write('\n'.join(sorted(codes)) + '\n')
        handle.flush()
        os.fsync(handle.fileno())


def read_file(path):
    path = outside_git(Path(path))
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding='ascii') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('code file must be owned by this user and mode 0600')
        codes = handle.read().splitlines()
    if not codes or len(codes) > 100 or len(set(codes)) != len(codes) or any(not CODE_RE.fullmatch(code) for code in codes):
        raise ValueError('invalid code file')
    return codes


def read_secret(path):
    path = outside_git(Path(path))
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding='ascii') as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('key file must be owned by this user and mode 0600')
        value = handle.read().strip()
    if not re.fullmatch(r'[0-9a-fA-F]{64}', value):
        raise ValueError('invalid key file')
    return bytes.fromhex(value)


def inventory_key(code, key):
    return 'gift-code#' + hmac.new(key, code.replace('-', '').encode('ascii'), hashlib.sha256).hexdigest()


def seed(client, table, codes, secret):
    if not codes or len(codes) > 100 or len(set(codes)) != len(codes) or any(not CODE_RE.fullmatch(code) for code in codes):
        raise ValueError('invalid codes')
    keys = [inventory_key(code, secret) for code in codes]
    if len(set(keys)) != len(keys):
        raise ValueError('duplicate hashes')
    def read():
        return [client.get_item(TableName=table, Key={'userId': {'S': key}}, ConsistentRead=True).get('Item') for key in keys]
    expected = [{'userId': {'S': key}, 'giftState': {'S': 'available'}} for key in keys]
    current = read()
    if current == expected:
        return len(keys)
    if any(row is not None for row in current):
        raise RuntimeError('inventory is partial or changed; stop for investigation')
    items = [{'Put': {'TableName': table, 'Item': row, 'ConditionExpression': 'attribute_not_exists(userId)'}} for row in expected]
    token = hashlib.sha256(('\n'.join(keys)).encode('ascii')).hexdigest()[:36]
    client.transact_write_items(TransactItems=items, ClientRequestToken=token)
    if read() != expected:
        raise RuntimeError('inventory verification failed')
    return len(keys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['create', 'seed'])
    parser.add_argument('--file', required=True, type=Path)
    parser.add_argument('--environment', required=True, choices=['development', 'production'])
    parser.add_argument('--table', required=True)
    parser.add_argument('--profile', required=True)
    parser.add_argument('--region', required=True)
    parser.add_argument('--key-file', required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.environment == 'production' and any(part in ('dev', 'development', 'qa') for part in args.table.split('-')):
            raise ValueError('production issuance requires a production table')
        if args.action == 'create':
            create_file(args.file, 100)
            print('Created private file: 100 codes')
        else:
            codes = read_file(args.file)
            secret = read_secret(args.key_file)
            if len(codes) != 100:
                raise ValueError('expected exactly 100 codes')
            import boto3
            client = boto3.Session(profile_name=args.profile, region_name=args.region).client('dynamodb')
            print(f'Verified inventory: {seed(client, args.table, codes, secret)} codes')
    except Exception as exc:
        print(f'Issuer stopped ({type(exc).__name__}); retain the private file and investigate before retrying.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
