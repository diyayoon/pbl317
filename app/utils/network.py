"""Alamat klien. IP asli sudah ditentukan nginx (realip) dan ProxyFix; header klien tidak dibaca di sini."""
from flask import request


def client_ip() -> str:
    # Perintah CLI (mis. create-admin) tidak memiliki request context
    # dan tidak punya IP HTTP.
    try:
        return (request.remote_addr or "")[:45]
    except RuntimeError:
        return ""
