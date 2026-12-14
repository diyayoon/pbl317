"""Tes konkurensi checkout. Hanya bermakna di PostgreSQL: SQLite mengabaikan SELECT ... FOR UPDATE."""
import os
import threading

import pytest

from app.extensions import db
from app.models import Order, Product, User
from app.services.checkout_service import LayananCheckout
from tests.conftest import buat_alamat, daftar_dan_login


pytestmark = pytest.mark.skipif(
    not (os.getenv("TEST_DATABASE_URL") or "").startswith("postgresql"),
    reason="butuh PostgreSQL (set TEST_DATABASE_URL)",
)


def _siapkan_pembeli(app, email):
    klien = app.test_client()
    daftar_dan_login(klien, email=email)
    alamat_id = buat_alamat(klien)

    with app.app_context():
        return User.query.filter_by(email=email).first().id, alamat_id


@pytest.mark.parametrize("stok,jumlah_pembeli", [(1, 2), (3, 8)])
def test_checkout_serentak_tidak_menjual_melebihi_stok(
    app, midtrans_ready, stok, jumlah_pembeli
):
    with app.app_context():
        produk = Product.query.filter_by(slug="jam-saku-uji").first()
        produk.stock = stok
        db.session.commit()
        produk_id = produk.id

    pembeli = [
        _siapkan_pembeli(app, f"p{i}@test.local")
        for i in range(jumlah_pembeli)
    ]

    gerbang = threading.Barrier(jumlah_pembeli)
    hasil = []

    def beli(user_id, alamat_id):
        with app.app_context():
            try:
                user = db.session.get(User, user_id)
                gerbang.wait(timeout=15)

                LayananCheckout(user).buat_pesanan(
                    alamat_id,
                    "Midtrans",
                    direct_product_id=produk_id,
                    quantity=1,
                )
                hasil.append("ok")

            except ValueError:
                hasil.append("stok_habis")

            finally:
                db.session.remove()

    utas = [
        threading.Thread(target=beli, args=p)
        for p in pembeli
    ]

    for u in utas:
        u.start()

    for u in utas:
        u.join(timeout=60)

    assert hasil.count("ok") == stok
    assert hasil.count("stok_habis") == jumlah_pembeli - stok

    with app.app_context():
        assert db.session.get(Product, produk_id).stock == 0
        assert Order.query.count() == stok