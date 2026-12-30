"""Cryptographic primitives compatible with legacy scrypt-v1 hashes, TOTP MFA, and API keys."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
import socket
import struct
import time
from urllib.parse import quote, urlparse

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

SCRYPT_PREFIX = "scrypt-v1"
SCRYPT_N = 32768
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 64
SCRYPT_MAXMEM = 64 * 1024 * 1024 + 1024 * 1024

UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)
TOKEN_43_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
EMAIL_RE = re.compile(r"^\S+@\S+\.\S+$")
MODEL_ID_RE = re.compile(r"^[a-zA-Z0-9._/-]+(?::free)?$")
LANG_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Z]{2})?$")
HEX_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$", re.IGNORECASE)
API_KEY_RE = re.compile(r"^vch_[a-zA-Z0-9_-]{40,100}$")
DOMAIN_RE = re.compile(r"^[a-z0-9.-]+$")


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_token(nbytes: int = 32) -> str:
    # 32 random bytes base64url without padding == 43 chars (matches legacy regex)
    return base64.urlsafe_b64encode(secrets.token_bytes(nbytes)).rstrip(b"=").decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=SCRYPT_DKLEN,
    )
    return f"{SCRYPT_PREFIX}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != SCRYPT_PREFIX or not parts[1] or not parts[2]:
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    actual = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=len(expected) or SCRYPT_DKLEN,
    )
    return len(actual) == len(expected) and hmac.compare_digest(actual, expected)


def normalize_email(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    email = value.strip().lower()
    if not email or len(email) > 254 or not EMAIL_RE.match(email):
        return None
    return email


def password_acceptable(value: object) -> bool:
    return isinstance(value, str) and 12 <= len(value) <= 128


def valid_uuid(value: object) -> bool:
    return isinstance(value, str) and bool(UUID_RE.match(value))


def valid_model_id(value: object) -> bool:
    return isinstance(value, str) and 3 <= len(value) <= 140 and bool(MODEL_ID_RE.match(value))


def valid_emoji_logo(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    trimmed = value.strip()
    if not trimmed or len(trimmed) > 16 or "<" in trimmed or ">" in trimmed:
        return None
    return trimmed


def normalize_domain(value: str) -> str | None:
    raw = value.lower().strip()
    try:
        host = urlparse(raw).hostname if "://" in raw else raw
    except ValueError:
        return None
    if not host or len(host) < 2 or len(host) > 253:
        return None
    if not DOMAIN_RE.match(host) or ".." in host or host.startswith("-"):
        return None
    return host


def host_allowed(origin: str, hosts: list[str]) -> bool:
    try:
        parsed = urlparse(origin)
        if not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        scheme_ok = parsed.scheme == "https" or (parsed.scheme == "http" and host in ("localhost", "127.0.0.1"))
        return scheme_ok and host in [h.lower() for h in hosts]
    except ValueError:
        return False


# --- TOTP & AES-256-GCM encryption (100% compatible with legacy Node admin.ts) ---

def _mfa_encryption_key() -> bytes:
    hex_key = get_settings().admin_mfa_encryption_key.strip()
    if not hex_key or not re.fullmatch(r"[a-fA-F0-9]{64}", hex_key):
        raise ValueError("ADMIN_MFA_ENCRYPTION_KEY must be 64 hex characters (32 bytes)")
    return bytes.fromhex(hex_key)


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def encrypt_totp_secret(secret: str) -> str:
    iv = secrets.token_bytes(12)
    aesgcm = AESGCM(_mfa_encryption_key())
    ct_and_tag = aesgcm.encrypt(iv, secret.encode("utf-8"), None)
    # cryptography appends 16-byte GCM tag at end; match legacy iv.tag.ciphertext layout
    ciphertext, tag = ct_and_tag[:-16], ct_and_tag[-16:]
    return ".".join((_b64u_encode(iv), _b64u_encode(tag), _b64u_encode(ciphertext)))


def decrypt_totp_secret(encrypted_value: str) -> str:
    parts = encrypted_value.split(".")
    if len(parts) != 3 or not all(parts):
        raise ValueError("INVALID_MFA_SECRET")
    iv = _b64u_decode(parts[0])
    tag = _b64u_decode(parts[1])
    ciphertext = _b64u_decode(parts[2])
    aesgcm = AESGCM(_mfa_encryption_key())
    return aesgcm.decrypt(iv, ciphertext + tag, None).decode("utf-8")


def new_mfa_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).rstrip(b"=").decode("ascii")


def mfa_otpauth_url(email: str, secret: str) -> str:
    label = quote(f"Vachaspati AI:{email}", safe="")
    issuer = quote("Vachaspati AI", safe="")
    return f"otpauth://totp/{label}?secret={secret}&issuer={issuer}&algorithm=SHA1&digits=6&period=30"


def compute_totp(secret_b32: str, counter: int) -> str:
    pad = "=" * (-len(secret_b32) % 8)
    key = base64.b32decode(secret_b32.upper() + pad, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code_int:06d}"


def verify_totp(secret_b32: str, code: str, last_counter: int, now_ts: float | None = None) -> int | None:
    if not re.fullmatch(r"\d{6}", code):
        return None
    current_counter = int((now_ts if now_ts is not None else time.time()) // 30)
    for offset in (-1, 0, 1):
        candidate = current_counter + offset
        if candidate <= last_counter:
            continue
        expected = compute_totp(secret_b32, candidate)
        if hmac.compare_digest(expected, code):
            return candidate
    return None


# --- Internal Service Token & SSRF Guard ---

def verify_internal_token(supplied: str | None) -> bool:
    configured = get_settings().internal_service_token
    if not configured or not supplied:
        return False
    return hmac.compare_digest(configured.encode("utf-8"), supplied.encode("utf-8"))


def verify_worker_secret(supplied: str | None) -> bool:
    configured = get_settings().sherpa_worker_secret
    if not configured or not supplied:
        return False
    return hmac.compare_digest(configured.encode("utf-8"), supplied.encode("utf-8"))


def is_safe_external_url(url: str, *, allow_resolve: bool = True) -> tuple[bool, str]:
    """Reject non-HTTP(S) schemes and private/loopback/link-local/metadata IP targets."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False, "Malformed URL"
    if parsed.scheme not in ("https", "http"):
        return False, "Only HTTP/HTTPS URLs are permitted"
    if not parsed.hostname:
        return False, "URL hostname is required"
    host = parsed.hostname.lower().strip(".")
    if host in ("localhost", "metadata.google.internal") or host.endswith(".local"):
        return False, "Private or loopback hostnames are blocked"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            return False, "Private or reserved IP addresses are blocked"
        return True, ""
    except ValueError:
        pass
    if not allow_resolve:
        return True, ""
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return False, "Hostname could not be resolved"
    if not infos:
        return False, "Hostname resolved to no addresses"
    for info in infos:
        raw_ip = info[4][0]
        try:
            resolved = ipaddress.ip_address(raw_ip)
        except ValueError:
            return False, "Invalid resolved IP address"
        if (
            resolved.is_private
            or resolved.is_loopback
            or resolved.is_link_local
            or resolved.is_multicast
            or resolved.is_reserved
            or resolved.is_unspecified
        ):
            return False, "Target resolves to a private or reserved IP address"
    return True, ""


def generate_api_key() -> tuple[str, str, str]:
    """Return (plaintext_secret, key_prefix, sha256_hash)."""
    secret = "vch_" + base64.urlsafe_b64encode(secrets.token_bytes(36)).rstrip(b"=").decode("ascii")
    return secret, secret[:15], sha256_hex(secret)
