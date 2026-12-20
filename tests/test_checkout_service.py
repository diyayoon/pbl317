"""Validasi perilaku checkout langsung dan melalui keranjang."""
from decimal import Decimal

import pytest

from app.extensions import db
from app.models import Cart, CartItem, Product, User
from app.services.checkout_service import LayananCheckout
from tests.conftest import buat_alamat, daftar_dan_login


def _user(app, email="pembeli@test.local"):
    with app.app_context():
        return User.query.filter_by(email=email).one()


def test_data_checkout_produk_langsung_memvalidasi_produk_dan_jumlah(app, client):
    daftar_dan_login(client)
    service = LayananCheckout(_user(app))

    with app.app_context():
        data = service.data_checkout(1, 2)
        assert data["items"][0]["jumlah"] == 2
        assert data["items"][0]["dipilih"] is True
        assert data["ongkir"] == 25_000

        with pytest.raises(LookupError, match="Produk tidak ditemukan"):
            service.data_checkout(999)
        with pytest.raises(ValueError, match="Jumlah melebihi stok"):
            service.data_checkout(1, 0)
        with pytest.raises(ValueError, match="Jumlah melebihi stok"):
            service.data_checkout(1, 4)


def test_data_checkout_keranjang_hanya_menampilkan_item_terpilih(app, client):
    daftar_dan_login(client)
    assert client.post("/customer/api/cart", json={"product_id": 1, "quantity": 2}).status_code == 201
    service = LayananCheckout(_user(app))

    with app.app_context():
        data = service.data_checkout()
        assert [item["id"] for item in data["items"]] == [1]
        assert data["items"][0]["jumlah"] == 2
        assert data["ongkir"] == 25_000

    assert client.put("/customer/api/cart/1", json={"selected": False}).status_code == 200
    with app.app_context():
        data = service.data_checkout()
        assert data["items"] == []
        assert data["ongkir"] == 0


def test_checkout_keranjang_menolak_keranjang_kosong_atau_tanpa_item_terpilih(
    app, client, midtrans_ready
):
    daftar_dan_login(client)
    address_id = buat_alamat(client)
    service = LayananCheckout(_user(app))

    with pytest.raises(ValueError, match="Pilih minimal satu produk"):
        with app.app_context():
            service.buat_pesanan(address_id, "Midtrans")

    assert client.post("/customer/api/cart", json={"product_id": 1, "quantity": 1}).status_code == 201
    client.put("/customer/api/cart/1", json={"selected": False})
    with pytest.raises(ValueError, match="Pilih minimal satu produk"):
        with app.app_context():
            service.buat_pesanan(address_id, "Midtrans")


def test_checkout_keranjang_mengunci_stok_menghitung_total_dan_menghapus_item_terpilih(
    app, client, midtrans_ready
):
    daftar_dan_login(client)
    address_id = buat_alamat(client)
    app.config["ORDER_REVIEW_THRESHOLD"] = 2_000_000

    with app.app_context():
        user = User.query.filter_by(email="pembeli@test.local").one()
        original = db.session.get(Product, 1)
        second = Product(
            category=original.category,
            name="Jam Meja Uji",
            slug="jam-meja-uji",
            description="Jam meja untuk uji checkout keranjang.",
            price=500_000,
            stock=4,
            era="1920",
            origin="Swiss",
            material="Kuningan",
            condition="Good",
            authenticity_status="Verified",
            image_alt="Jam meja",
        )
        db.session.add(second)
        db.session.flush()
        cart = Cart(user_id=user.id)
        db.session.add(cart)
        db.session.flush()
        db.session.add_all(
            [
                CartItem(cart_id=cart.id, product_id=original.id, quantity=2, selected=True),
                CartItem(cart_id=cart.id, product_id=second.id, quantity=1, selected=False),
            ]
        )
        db.session.commit()
        second_id = second.id

        order = LayananCheckout(user).buat_pesanan(address_id, "Midtrans")
        assert order.subtotal == Decimal("2000000")
        assert order.shipping_cost == Decimal("25000")
        assert order.total == Decimal("2025000")
        assert order.review_required is True
        assert order.review_reason == (
            "Total pesanan Rp2.025.000 mencapai atau melebihi batas verifikasi Rp2.000.000."
        )
        assert db.session.get(Product, 1).stock == 1
        assert db.session.get(Product, second_id).stock == 4
        assert [(item.product_id, item.selected) for item in Cart.query.filter_by(user_id=user.id).one().items] == [
            (second_id, False)
        ]


def test_checkout_keranjang_menolak_produk_yang_dinonaktifkan_setelah_ditambahkan(
    app, client, midtrans_ready
):
    daftar_dan_login(client)
    address_id = buat_alamat(client)
    assert client.post("/customer/api/cart", json={"product_id": 1, "quantity": 1}).status_code == 201
    service = LayananCheckout(_user(app))

    with app.app_context():
        db.session.get(Product, 1).is_active = False
        db.session.commit()
        with pytest.raises(LookupError, match="Salah satu produk sudah tidak tersedia"):
            service.buat_pesanan(address_id, "Midtrans")


def test_checkout_langsung_menolak_jumlah_di_luar_batas_produk(app, client, midtrans_ready):
    daftar_dan_login(client)
    address_id = buat_alamat(client)
    service = LayananCheckout(_user(app))

    with app.app_context():
        for quantity in (0, 101):
            with pytest.raises(ValueError, match="Jumlah produk tidak valid"):
                service.buat_pesanan(address_id, "Midtrans", direct_product_id=1, quantity=quantity)

