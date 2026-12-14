"""Pagar konfigurasi deploy."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FILE_COMPOSE = ("docker-compose.yml", "docker_compose.portainer.yml")


def test_threshold_fraud_diteruskan_ke_container():
    for nama in FILE_COMPOSE:
        isi = (RAIZ / nama).read_text(encoding="utf-8")
        assert "ORDER_REVIEW_THRESHOLD:" in isi, nama
