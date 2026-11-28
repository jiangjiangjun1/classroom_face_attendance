from __future__ import annotations

import base64
import json
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class TemplateDecryptionError(ValueError):
    """Raised when an encrypted face template cannot be authenticated."""


class TemplateCipher:
    def __init__(
        self,
        key: bytes | str,
        *,
        student_id: str,
        model_version: str,
    ) -> None:
        self._key = self._decode_key(key)
        self._student_id = str(student_id)
        self._model_version = str(model_version)
        if not self._student_id or not self._model_version:
            raise ValueError("student_id and model_version are required")
        self._aad = json.dumps(
            {
                "student_id": self._student_id,
                "model_version": self._model_version,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

    def encrypt(self, template_json: str) -> dict[str, str]:
        if not isinstance(template_json, str):
            raise TypeError("template_json must be a string")
        nonce = secrets.token_bytes(12)
        encrypted = AESGCM(self._key).encrypt(
            nonce,
            template_json.encode("utf-8"),
            self._aad,
        )
        ciphertext, tag = encrypted[:-16], encrypted[-16:]
        return {
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "tag": base64.b64encode(tag).decode("ascii"),
        }

    def decrypt(self, payload: dict[str, str]) -> str:
        try:
            nonce = base64.b64decode(payload["nonce"], validate=True)
            ciphertext = base64.b64decode(payload["ciphertext"], validate=True)
            tag = base64.b64decode(payload["tag"], validate=True)
            if len(nonce) != 12 or len(tag) != 16:
                raise ValueError("invalid encrypted payload")
            plaintext = AESGCM(self._key).decrypt(
                nonce,
                ciphertext + tag,
                self._aad,
            )
            return plaintext.decode("utf-8")
        except (InvalidTag, KeyError, TypeError, ValueError) as exc:
            raise TemplateDecryptionError("face template authentication failed") from exc

    @staticmethod
    def _decode_key(key: bytes | str) -> bytes:
        if isinstance(key, bytes):
            decoded = key
        elif isinstance(key, str):
            value = key.strip()
            try:
                decoded = base64.b64decode(value, validate=True)
            except ValueError:
                try:
                    decoded = bytes.fromhex(value)
                except ValueError as exc:
                    raise ValueError(
                        "template key must be 32 bytes or base64/hex encoded"
                    ) from exc
        else:
            raise TypeError("template key must be bytes or str")
        if len(decoded) != 32:
            raise ValueError("template key must be exactly 32 bytes")
        return decoded
