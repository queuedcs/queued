"""Encrypted-at-rest owner secrets for Queued.

Live deployments keep owner secrets in owner/secrets.cred: a user-scoped
systemd-creds credential encrypted for this user + host (TPM2-bound where
available). queued.service receives the decrypted JSON only through systemd's
per-service credential directory ($CREDENTIALS_DIRECTORY/queued-secrets), so
the plaintext vault never sits on disk while the service is stopped.

Owner helpers read and write the encrypted file directly with systemd-creds.
Legacy plaintext JSON files (.json) remain supported for development and tests.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

CRED_NAME = "queued-secrets"
VAULT_SUFFIX = ".cred"


def is_vault(path: Path) -> bool:
    return str(path).lower().endswith(VAULT_SUFFIX)


def _systemd_creds() -> str:
    exe = shutil.which("systemd-creds")
    if not exe:
        raise RuntimeError("systemd-creds is required to use the encrypted secrets vault")
    return exe


def _run(args: list[str], data: bytes | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([_systemd_creds(), *args], input=data, capture_output=True, timeout=30)
    except FileNotFoundError as exc:
        raise RuntimeError("systemd-creds is not installed") from exc


def _chmod600(path: Path) -> None:
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def load(path: Path) -> dict:
    """Load a secrets dict from an encrypted vault (.cred) or plaintext JSON (.json).

    Missing files return {}. A vault that exists but cannot be decrypted raises
    RuntimeError: silently pretending it is empty would hide a broken vault.
    """
    path = Path(path)
    if not is_vault(path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    if not path.exists():
        return {}
    res = _run(["decrypt", "--user", "--name=" + CRED_NAME, str(path), "-"])
    if res.returncode != 0:
        raise RuntimeError("could not decrypt secrets vault " + path.name)
    try:
        data = json.loads(res.stdout.decode("utf-8"))
    except Exception as exc:
        raise RuntimeError("secrets vault payload is not valid JSON") from exc
    return data if isinstance(data, dict) else {}


def save(path: Path, data: dict) -> None:
    """Write a secrets dict: encrypted vault for .cred, plaintext JSON for .json."""
    path = Path(path)
    payload = json.dumps(data, indent=2).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not is_vault(path):
        path.write_bytes(payload + b"\n")
        _chmod600(path)
        return
    fd, tmp_name = tempfile.mkstemp(prefix=".secrets-", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        _chmod600(tmp)
        res = _run([
            "encrypt", "--user", "--with-key=host+tpm2", "--name=" + CRED_NAME,
            "-", str(tmp),
        ], data=payload)
        if res.returncode != 0:
            detail = res.stderr.decode("utf-8", "replace").strip().splitlines()
            raise RuntimeError("could not encrypt secrets vault" + (": " + detail[-1][:160] if detail else ""))
        _chmod600(tmp)
        # Verify the new ciphertext decrypts to exactly what we meant to save
        # before replacing the previous vault.
        check = _run(["decrypt", "--user", "--name=" + CRED_NAME, str(tmp), "-"])
        if check.returncode != 0 or json.loads(check.stdout.decode("utf-8")) != data:
            raise RuntimeError("secrets vault round-trip verification failed")
        os.replace(tmp, path)
        _chmod600(path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
