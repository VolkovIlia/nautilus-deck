"""Authenticated streaming backup and restoration to a fresh directory."""

import argparse
import getpass
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

BLOCK = 1024 * 1024
MAGIC = b"NTDECK01"


def cryptor(passphrase, salt, iv, tag=None):
    kdf = Scrypt(salt=salt, length=32, n=2**16, r=8, p=1)
    cipher = Cipher(algorithms.AES(kdf.derive(passphrase.encode())), modes.GCM(iv, tag))
    return cipher.decryptor() if tag else cipher.encryptor()


def backup(source, target, pw):
    if target.resolve().is_relative_to(source.resolve()):
        raise ValueError("Store backups outside DECK_HOME")
    salt = os.urandom(16)
    iv = os.urandom(12)
    encrypt = cryptor(pw, salt, iv)
    with target.open("xb") as out:
        out.write(MAGIC + salt + iv)
        with subprocess.Popen(
            ["tar", "-C", str(source), "-czf", "-", "."], stdout=subprocess.PIPE
        ) as proc:
            for chunk in iter(lambda: proc.stdout.read(BLOCK), b""):
                out.write(encrypt.update(chunk))
            if proc.wait():
                raise RuntimeError("Incomplete tar archive")
        out.write(encrypt.finalize() + encrypt.tag)


def restore(source, target, pw):
    if target.exists():
        raise FileExistsError(target)
    with tempfile.TemporaryFile() as tmp, source.open("rb") as f:
        if f.read(8) != MAGIC:
            raise ValueError("Wrong archive")
        salt, iv = f.read(16), f.read(12)
        remaining = f.seek(-16, 2) - 36
        decrypt = cryptor(pw, salt, iv, f.read(16))
        f.seek(36)
        while remaining > 0:
            chunk = f.read(min(BLOCK, remaining))
            if not chunk:
                raise EOFError
            remaining -= len(chunk)
            tmp.write(decrypt.update(chunk))
        tmp.write(decrypt.finalize())
        tmp.seek(0)
        target.mkdir(mode=0o700)
        with tarfile.open(fileobj=tmp, mode="r:gz") as archive:
            archive.extractall(target, filter="data")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    pw = getpass.getpass("Пароль архива: ")
    if args.action == "backup" and (
        len(pw) < 16 or pw != getpass.getpass("Повторите пароль: ")
    ):
        raise SystemExit("Минимум 16 символов, пароли должны совпадать")
    (backup if args.action == "backup" else restore)(args.source, args.target, pw)
