
import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Product, User
from app.models.commerce import (
    Cart,
    CartItem,
    Order,
    OrderItem,
    Review,
    RefundRequest,
)


# ============================================================
# PRODUCT: price dan stock tidak boleh negatif
# ============================================================

@pytest.mark.parametrize(
    "kolom,nilai",
    [
        ("stock", -1),
        ("price", -1),
    ],
)
def test_db_menolak_angka_negatif_pada_produk(app, kolom, nilai):
    with app.app_context():
        produk = Product.query.first()
        assert produk is not None, "Fixture harus menyediakan data Product."

        setattr(produk, kolom, nilai)

        try:
            with pytest.raises(IntegrityError):
                db.session.commit()
        finally:
            db.session.rollback()


# ============================================================
# CART ITEM: quantity minimal 1
# ============================================================

def test_db_menolak_quantity_cart_item_di_bawah_satu(app):
    with app.app_context():
        produk = Product.query.first()
        user = User.query.filter_by(email="admin@albis.local").first()

        assert produk is not None
        assert user is not None

        keranjang = Cart(user=user)
        item = CartItem(
            cart=keranjang,
            product=produk,
            quantity=0,
        )
        db.session.add(item)

        try:
            with pytest.raises(IntegrityError):
                db.session.commit()
        finally:
            db.session.rollback()


# ============================================================
# ORDER: subtotal, shipping_cost, dan total tidak boleh negatif
# ============================================================

@pytest.mark.parametrize(
    "kolom,nilai",
    [
        ("subtotal", -1),
        ("shipping_cost", -1),
        ("total", -1),
    ],
)
def test_db_menolak_nilai_order_negatif(app, kolom, nilai):
    with app.app_context():
        user = User.query.filter_by(email="admin@albis.local").first()
        assert user is not None

        data_order = {
            "order_number": "ORD-CHECK-NEGATIVE",
            "user": user,
            "payment_method": "Midtrans",
            "subtotal": 100000,
            "shipping_cost": 10000,
            "total": 110000,
            "recipient_name": "Pembeli Uji",
            "recipient_phone": "081234567890",
            "shipping_address": "Batam",
            "address_snapshot": {"kota": "Batam"},
        }

        data_order[kolom] = nilai
        pesanan = Order(**data_order)
        db.session.add(pesanan)

        try:
            with pytest.raises(IntegrityError):
                db.session.commit()
        finally:
            db.session.rollback()


# ============================================================
# ORDER ITEM: unit_price tidak negatif dan quantity minimal 1
# ============================================================

@pytest.mark.parametrize(
    "kolom,nilai",
    [
        ("unit_price", -1),
        ("quantity", 0),
    ],
)
def test_db_menolak_nilai_order_item_tidak_valid(app, kolom, nilai):
    with app.app_context():
        produk = Product.query.first()
        user = User.query.filter_by(email="admin@albis.local").first()

        assert produk is not None
        assert user is not None

        pesanan = Order(
            order_number="ORD-ITEM-CHECK",
            user=user,
            payment_method="Midtrans",
            subtotal=100000,
            shipping_cost=10000,
            total=110000,
            recipient_name="Pembeli Uji",
            recipient_phone="081234567890",
            shipping_address="Batam",
            address_snapshot={"kota": "Batam"},
        )

        item = OrderItem(
            order=pesanan,
            product=produk,
            product_name_snapshot=produk.name,
            product_image_snapshot="",
            unit_price=100000,
            quantity=1,
        )

        setattr(item, kolom, nilai)

        db.session.add(pesanan)
        db.session.add(item)

        try:
            with pytest.raises(IntegrityError):
                db.session.commit()
        finally:
            db.session.rollback()


# ============================================================
# REVIEW: rating harus berada di antara 1 dan 5
# ============================================================

@pytest.mark.parametrize(
    "rating",
    [
        0,
        6,
    ],
)
def test_db_menolak_rating_review_di_luar_batas(app, rating):
    with app.app_context():
        produk = Product.query.first()
        user = User.query.filter_by(email="admin@albis.local").first()

        assert produk is not None
        assert user is not None

        review = Review(
            user=user,
            product=produk,
            rating=rating,
            comment="Review pengujian",
        )

        db.session.add(review)

        try:
            with pytest.raises(IntegrityError):
                db.session.commit()
        finally:
            db.session.rollback()


# ============================================================
# REFUND REQUEST: amount harus lebih besar dari 0
# ============================================================

@pytest.mark.parametrize(
    "amount",
    [
        0,
        -1,
    ],
)
def test_db_menolak_amount_refund_tidak_valid(app, amount):
    with app.app_context():
        user = User.query.filter_by(email="admin@albis.local").first()
        assert user is not None

        pesanan = Order(
            order_number="ORD-REFUND-CHECK",
            user=user,
            payment_method="Midtrans",
            subtotal=100000,
            shipping_cost=10000,
            total=110000,
            recipient_name="Pembeli Uji",
            recipient_phone="081234567890",
            shipping_address="Batam",
            address_snapshot={"kota": "Batam"},
        )

        db.session.add(pesanan)
        db.session.flush()

        refund = RefundRequest(
            order_id=pesanan.id,
            user_id=user.id,
            reason="Pengujian constraint refund",
            amount=amount,
            refund_key=f"REFUND-CHECK-{amount}",
        )

        db.session.add(refund)

        try:
            with pytest.raises(IntegrityError):
                db.session.commit()
        finally:
            db.session.rollback()
