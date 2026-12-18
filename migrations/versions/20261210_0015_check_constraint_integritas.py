"""Menambahkan CHECK constraint integritas data Albis Antique."""

from alembic import op
import sqlalchemy as sa


revision = "20261210_0015"
down_revision = "20261127_0014"
branch_labels = None
depends_on = None


# Nama constraint dan kondisi yang wajib dipenuhi.
# Seluruh kondisi diperiksa sebelum ada perubahan schema.
BATAS = {
    "products": (
        ("ck_products_price_nonneg", "price >= 0"),
        ("ck_products_stock_nonneg", "stock >= 0"),
    ),
    "cart_items": (
        ("ck_cart_items_qty_pos", "quantity >= 1"),
    ),
    "orders": (
        ("ck_orders_subtotal_nonneg", "subtotal >= 0"),
        ("ck_orders_shipping_nonneg", "shipping_cost >= 0"),
        ("ck_orders_total_nonneg", "total >= 0"),
    ),
    "order_items": (
        ("ck_order_items_price_nonneg", "unit_price >= 0"),
        ("ck_order_items_qty_pos", "quantity >= 1"),
    ),
    "reviews": (
        ("ck_reviews_rating_1_5", "rating >= 1 AND rating <= 5"),
    ),
    "refund_requests": (
        ("ck_refund_requests_amount_pos", "amount > 0"),
    ),
}


def _validasi_data_lama(bind):
    """Pastikan tidak ada data lama yang melanggar constraint."""

    for tabel, daftar_batas in BATAS.items():
        for nama_constraint, kondisi in daftar_batas:
            jumlah = bind.execute(
                sa.text(
                    f"SELECT COUNT(*) FROM {tabel} "
                    f"WHERE NOT ({kondisi})"
                )
            ).scalar_one()

            if jumlah:
                raise RuntimeError(
                    "Migration dibatalkan: ditemukan "
                    f"{jumlah} baris tidak valid pada tabel "
                    f"'{tabel}' untuk constraint "
                    f"'{nama_constraint}' dengan kondisi "
                    f"({kondisi}). Perbaiki data terlebih dahulu."
                )


def upgrade():
    bind = op.get_bind()

    # Validasi seluruh tabel terlebih dahulu.
    # Tidak ada constraint yang dipasang jika ditemukan data invalid.
    _validasi_data_lama(bind)

    # Batch operation mendukung penambahan CHECK constraint
    # pada SQLite dan PostgreSQL.
    for tabel, daftar_batas in BATAS.items():
        with op.batch_alter_table(tabel) as batch_op:
            for nama_constraint, kondisi in daftar_batas:
                batch_op.create_check_constraint(
                    nama_constraint,
                    kondisi,
                )


def downgrade():
    # Hapus constraint dalam urutan terbalik.
    for tabel, daftar_batas in reversed(list(BATAS.items())):
        with op.batch_alter_table(tabel) as batch_op:
            for nama_constraint, _ in reversed(daftar_batas):
                batch_op.drop_constraint(
                    nama_constraint,
                    type_="check",
                )
