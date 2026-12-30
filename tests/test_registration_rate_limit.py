"""Regression test batas percobaan registrasi publik per IP."""

from app.extensions import db
from app.models import RateLimitEvent, User
from app.utils import ratelimit
from tests.conftest import PASSWORD


def test_registrasi_membatasi_request_sesuai_konfigurasi_dan_membersihkan_state(
    app, client, jsonl
):
    batas = app.config["REGISTER_MAX_PER_IP"]
    jendela = app.config["REGISTER_WINDOW_MENIT"]
    ip_uji = "198.51.100.73"
    assert batas > 0
    assert jendela > 0

    try:
        with app.app_context():
            ratelimit.bersihkan("register_ip", ip_uji)

        for urutan in range(batas):
            response = client.post(
                "/auth/register",
                data={
                    "email": f"register-limit-{urutan}@test.local",
                    "nama": "Pengguna Limit",
                    "password": PASSWORD,
                    "konfirmasi_password": PASSWORD,
                },
                environ_overrides={"REMOTE_ADDR": ip_uji},
            )
            assert response.status_code == 302

        with app.app_context():
            assert User.query.filter_by(email="register-limit-0@test.local").one()
            assert ratelimit.jumlah("register_ip", ip_uji, jendela) == batas

        ditolak = client.post(
            "/auth/register",
            data={
                "email": "register-limit-blocked@test.local",
                "nama": "Setelah Batas",
                "password": PASSWORD,
                "konfirmasi_password": PASSWORD,
            },
            environ_overrides={"REMOTE_ADDR": ip_uji},
        )
        assert ditolak.status_code == 429

        with app.app_context():
            assert User.query.filter_by(email="register-limit-blocked@test.local").count() == 0
            assert ratelimit.jumlah("register_ip", ip_uji, jendela) == batas

        event, = jsonl("auth.register.rate_limited")
        assert event["outcome"] == "blocked"
        assert event["severity"] == "high"
        assert event["context"] == {"limit": batas, "window_minutes": jendela}
    finally:
        with app.app_context():
            db.session.query(RateLimitEvent).filter_by(
                kind="register_ip", key=ip_uji
            ).delete(synchronize_session=False)
            db.session.commit()
