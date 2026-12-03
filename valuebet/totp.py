"""Codici a tempo (RFC 6238, 30 s, 6 cifre, SHA-1): gli stessi di Google Authenticator, Microsoft Authenticator,
Aegis e simili. Solo libreria standard."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

PASSO_S = 30


def nuovo_segreto() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')


def codice(segreto: str, passo: int) -> str:
    chiave = base64.b32decode(segreto + '=' * (-len(segreto) % 8))
    h = hmac.new(chiave, struct.pack('>Q', passo), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    n = (struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f'{n:06d}'


def verifica(segreto: str, dato: str, adesso: float | None = None, ultimo_passo: int = 0) -> int | None:
    """Il passo del codice se valido (uno avanti o indietro per l'orologio), None altrimenti.
    Un passo già usato (<= ultimo_passo) non vale una seconda volta."""
    dato = ''.join(c for c in str(dato) if c.isdigit())
    if len(dato) != 6:
        return None
    p = int((time.time() if adesso is None else adesso) // PASSO_S)
    for passo in (p - 1, p, p + 1):
        if passo > ultimo_passo and hmac.compare_digest(codice(segreto, passo), dato):
            return passo
    return None


def indirizzo(segreto: str, utente: str, emittente: str = 'Valuebet') -> str:
    return (f'otpauth://totp/{quote(emittente)}:{quote(utente)}?secret={segreto}'
            f'&issuer={quote(emittente)}&digits=6&period={PASSO_S}')
