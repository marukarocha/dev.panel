"""Cofre cifrado para notas e credenciais dos projetos.

As notas ficam em ``vault.json`` (permissões 600) cifradas com Fernet; a chave é
derivada da senha do DevPanel com PBKDF2-HMAC-SHA256. Sem a senha não há como
recuperar o conteúdo.
"""

from __future__ import annotations

import base64
import json
import os
import tempfile

from .store import config_dir

try:  # criptografia é opcional: sem ela o cofre fica indisponível
    from cryptography.fernet import Fernet, InvalidToken
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    CRYPTO_AVAILABLE = True
except Exception:  # pragma: no cover - depende do ambiente
    Fernet = None  # type: ignore[assignment]
    InvalidToken = Exception  # type: ignore[assignment,misc]
    hashes = None  # type: ignore[assignment]
    PBKDF2HMAC = None  # type: ignore[assignment]
    CRYPTO_AVAILABLE = False

VAULT_FILENAME = "vault.json"
ITERATIONS = 260_000
CHECK_TEXT = "devpanel-vault-check-v1"
MIN_PASSWORD = 6


class Vault:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(config_dir(), VAULT_FILENAME)
        self._salt = b""
        self._check = ""
        self._notes: dict[str, str] = {}
        self._fernet: Fernet | None = None
        self._load()

    # ------------------------------------------------------------- arquivo
    def _load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        try:
            self._salt = base64.b64decode(data.get("salt") or "")
            self._check = str(data.get("check") or "")
            self._notes = {
                str(k): str(v) for k, v in (data.get("notes") or {}).items()
            }
        except (ValueError, TypeError):
            self._salt = b""
            self._check = ""
            self._notes = {}

    def _save(self) -> None:
        folder = os.path.dirname(self.path)
        os.makedirs(folder, exist_ok=True, mode=0o700)
        payload = {
            "version": 1,
            "iterations": ITERATIONS,
            "salt": base64.b64encode(self._salt).decode("ascii"),
            "check": self._check,
            "notes": self._notes,
        }
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".vault-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    # -------------------------------------------------------------- senha
    @property
    def available(self) -> bool:
        return CRYPTO_AVAILABLE

    @property
    def exists(self) -> bool:
        return bool(self._salt and self._check)

    @property
    def unlocked(self) -> bool:
        return self._fernet is not None

    def _derive(self, password: str) -> Fernet:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=self._salt,
            iterations=ITERATIONS,
        )
        key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
        return Fernet(key)

    def create(self, password: str) -> None:
        if not CRYPTO_AVAILABLE:
            raise RuntimeError("A criptografia não está disponível neste sistema.")
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"A senha precisa ter ao menos {MIN_PASSWORD} caracteres.")
        self._salt = os.urandom(16)
        self._fernet = self._derive(password)
        self._check = self._fernet.encrypt(CHECK_TEXT.encode("utf-8")).decode("ascii")
        self._notes = {}
        self._save()

    def unlock(self, password: str) -> bool:
        if not CRYPTO_AVAILABLE or not self.exists:
            return False
        try:
            fernet = self._derive(password)
            if fernet.decrypt(self._check.encode("ascii")).decode("utf-8") != CHECK_TEXT:
                return False
        except (InvalidToken, ValueError):
            return False
        self._fernet = fernet
        return True

    def lock(self) -> None:
        self._fernet = None

    # -------------------------------------------------------------- notas
    def has_notes(self, service_id: str) -> bool:
        return service_id in self._notes

    def get_notes(self, service_id: str) -> str:
        if self._fernet is None:
            raise RuntimeError("O cofre está bloqueado.")
        token = self._notes.get(service_id)
        if not token:
            return ""
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError):
            return ""

    def set_notes(self, service_id: str, text: str) -> None:
        if self._fernet is None:
            raise RuntimeError("O cofre está bloqueado.")
        if text and text.strip():
            self._notes[service_id] = self._fernet.encrypt(
                text.encode("utf-8")
            ).decode("ascii")
        else:
            self._notes.pop(service_id, None)
        self._save()

    def forget(self, service_id: str) -> None:
        """Remove as notas de um serviço sem precisar da senha."""
        if self._notes.pop(service_id, None) is not None:
            self._save()
