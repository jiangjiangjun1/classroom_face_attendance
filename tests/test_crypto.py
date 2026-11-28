import base64

import pytest

from app.services.crypto import TemplateCipher, TemplateDecryptionError


ENCRYPTION_KEY = bytes(range(32))
TEMPLATE_JSON = '{"embedding":[0.1,0.2],"model_version":"mock-v1"}'


def _cipher(student_id: str = "student-1", model_version: str = "mock-v1"):
    return TemplateCipher(
        ENCRYPTION_KEY,
        student_id=student_id,
        model_version=model_version,
    )


def test_template_cipher_roundtrip_and_random_nonce():
    cipher = _cipher()

    first = cipher.encrypt(TEMPLATE_JSON)
    second = cipher.encrypt(TEMPLATE_JSON)

    assert cipher.decrypt(first) == TEMPLATE_JSON
    assert first["nonce"] != second["nonce"]
    assert first["ciphertext"] != second["ciphertext"]


def test_template_cipher_accepts_base64_configured_key():
    configured_key = base64.b64encode(ENCRYPTION_KEY).decode("ascii")
    cipher = TemplateCipher(
        configured_key,
        student_id="student-1",
        model_version="mock-v1",
    )

    payload = cipher.encrypt(TEMPLATE_JSON)

    assert cipher.decrypt(payload) == TEMPLATE_JSON


def test_template_cipher_rejects_tampered_ciphertext():
    cipher = _cipher()
    payload = cipher.encrypt(TEMPLATE_JSON)
    tampered = dict(payload)
    encrypted = bytearray(base64.b64decode(tampered["ciphertext"]))
    encrypted[0] ^= 1
    tampered["ciphertext"] = base64.b64encode(encrypted).decode("ascii")

    with pytest.raises(TemplateDecryptionError):
        cipher.decrypt(tampered)


@pytest.mark.parametrize(
    "student_id,model_version",
    [
        ("student-2", "mock-v1"),
        ("student-1", "mock-v2"),
    ],
)
def test_template_cipher_binds_student_and_model_version_as_aad(
    student_id, model_version
):
    payload = _cipher().encrypt(TEMPLATE_JSON)

    with pytest.raises(TemplateDecryptionError):
        _cipher(student_id, model_version).decrypt(payload)


def test_template_cipher_requires_a_256_bit_key():
    with pytest.raises(ValueError, match="32 bytes"):
        TemplateCipher(bytes(16), student_id="student-1", model_version="mock-v1")
