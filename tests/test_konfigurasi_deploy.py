"""Pagar konfigurasi deploy: variabel config sampai ke container, default dua compose konsisten."""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
FILE_COMPOSE = ("docker-compose.yml", "docker_compose.portainer.yml")

TIDAK_DITERUSKAN = {"FLASK_DEBUG", "TEST_DATABASE_URL"}  # sengaja: hanya untuk dev/uji
BEDA_DISENGAJA = set()  # isi bila dua compose memang boleh beda (beri alasan di komentar)


def _kunci_config():
    teks = (RAIZ / "app" / "config.py").read_text(encoding="utf-8")
    return set(
        re.findall(
            r'(?:_int|_bool|os\.getenv)\(\s*"([A-Z0-9_]+)"',
            teks,
        )
    )


def _default_compose(nama):
    isi = (RAIZ / nama).read_text(encoding="utf-8")
    return dict(
        re.findall(
            r"^\s+([A-Z0-9_]+): \$\{[A-Z0-9_]+:-([^}]*)\}",
            isi,
            re.M,
        )
    )


@pytest.mark.parametrize("nama", FILE_COMPOSE)
def test_semua_variabel_config_diteruskan_ke_container(nama):
    kunci = _kunci_config() - TIDAK_DITERUSKAN
    assert len(kunci) > 20, "regex tidak menemukan variabel; periksa pola"

    isi = (RAIZ / nama).read_text(encoding="utf-8")
    hilang = sorted(k for k in kunci if f"{k}:" not in isi)
    assert not hilang, f"{nama} belum meneruskan: {hilang}"


def test_default_dua_compose_konsisten():
    a, b = (_default_compose(n) for n in FILE_COMPOSE)
    beda = {
        k: (a[k], b[k])
        for k in (a.keys() & b.keys()) - BEDA_DISENGAJA
        if a[k] != b[k]
    }
    assert not beda, f"default berbeda antar compose: {beda}"


def test_threshold_fraud_aktif_secara_bawaan_di_compose():
    for nama in FILE_COMPOSE:
        assert _default_compose(nama)["ORDER_REVIEW_THRESHOLD"] == "5000000", nama

def test_nginx_tidak_percaya_header_ip_dari_klien():
    isi = (RAIZ / "nginx" / "default.conf").read_text(encoding="utf-8")
    assert "set_real_ip_from" in isi
    assert "$http_cf_connecting_ip" not in isi

def test_migrasi_env_tidak_membungkam_log_error():
    isi = (RAIZ / "migrations" / "env.py").read_text(encoding="utf-8")
    assert "disable_existing_loggers=False" in isi