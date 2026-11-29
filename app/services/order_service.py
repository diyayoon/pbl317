"""Aturan status pesanan: transisi sah, pembatalan (stok kembali), dan kedaluwarsa."""
from datetime import datetime, timedelta, timezone
from flask import current_app
from sqlalchemy import select
from app.extensions import db
from app.models import (
    Order,
    Product,
    RefundRequest,
    User,
)
from app.models.commerce import CertificateEmailDelivery
from app.utils import audit

STATUS = ("Menunggu pembayaran", "Menunggu persetujuan", "Diproses", "Dikirim", "Selesai", "Dibatalkan", "Direfund")
TRANSISI = {
    "Menunggu pembayaran": {"Dibatalkan"},
    "Menunggu persetujuan": {"Dibatalkan"},
    "Diproses": {"Dikirim"},
    "Dikirim": {"Selesai"},
    "Selesai": set(),
    "Dibatalkan": set(), "Direfund": set(),
}
TERBUKA = ("Menunggu pembayaran", "Menunggu persetujuan")


class LayananPesanan:
    @staticmethod
    def kembalikan_stok(order: Order) -> bool:
        """
        Kembalikan stok pesanan maksimal satu kali.

        Penguncian pesanan mencegah dua transaksi mengembalikan stok
        pesanan yang sama secara bersamaan.

        Tidak melakukan commit agar stok dan perubahan status pesanan
        tetap berada dalam transaksi pemanggil yang sama.
        """
        pesanan = db.session.scalar(
            select(Order)
            .where(Order.id == order.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        if pesanan is None:
            raise LookupError("Pesanan tidak ditemukan.")

        if pesanan.stock_returned:
            return False

        items = list(pesanan.items)

        ids = sorted({
            item.product_id
            for item in items
            if item.product_id is not None
        })

        produk_terkunci = {}

        if ids:
            produk_terkunci = {
                produk.id: produk
                for produk in db.session.scalars(
                    select(Product)
                    .where(Product.id.in_(ids))
                    .order_by(Product.id)
                    .with_for_update()
                ).all()
            }

        for item in items:
            produk = produk_terkunci.get(item.product_id)

            if produk is not None:
                produk.stock += item.quantity

        pesanan.stock_returned = True

        return True


    @classmethod
    def ubah_status(cls, order: Order, status: str, admin: User) -> Order:
        if status not in STATUS:
            raise ValueError("Status pesanan tidak valid.")
        if status == order.status:
            return order
        # Pesanan yang masih ditahan tidak boleh masuk tahap pemrosesan atau pengiriman.
        if order.ditahan and status in {"Diproses", "Dikirim", "Selesai"}:
            raise ValueError(
                "Pesanan masih ditahan untuk verifikasi admin dan belum boleh diproses atau dikirim."
            )
        if status not in TRANSISI.get(order.status, set()):
            raise ValueError(f"Transisi status {order.status} ke {status} tidak diizinkan.")
        if status in {"Dikirim", "Selesai"} and (not order.payment or order.payment.status != "Disetujui"):
            raise ValueError("Pesanan tidak dapat dikirim atau diselesaikan sebelum pembayaran disetujui.")
        if order.status == "Diproses" and status == "Dikirim":
            refund_aktif = db.session.scalar(select(RefundRequest.id).where(
                RefundRequest.order_id == order.id,
                RefundRequest.status.in_(("Menunggu persetujuan", "Diproses", "Gagal")),
            ).limit(1))
            if refund_aktif:
                raise ValueError("Pesanan tidak dapat dikirim selama permintaan refund belum diselesaikan admin.")

        if status == "Dibatalkan":
            # Jangan membatalkan pesanan yang sudah dibayar tanpa proses refund.
            if order.payment and (
                order.payment.status == "Disetujui"
                or order.payment.paid_at is not None
            ):
                raise ValueError(
                    "Pesanan sudah dibayar. Gunakan proses refund untuk pembatalan."
                )

            cls.kembalikan_stok(order)

            if order.payment:
                order.payment.status = "Dibatalkan"
                order.payment.reviewed_by = admin.id
                order.payment.reviewed_at = datetime.now(timezone.utc)
                order.payment.review_note = "Pesanan dibatalkan oleh admin."

        order.status = status
        db.session.commit()

        # Matikan transaksi Midtrans setelah pembatalan berhasil disimpan.
        if status == "Dibatalkan" and order.payment_method == "Midtrans":
            from app.services.midtrans_service import LayananMidtrans
            LayananMidtrans.batalkan_di_midtrans(order)

        return order

    @classmethod
    def verifikasi_penahanan(
        cls,
        order_id: int,
        admin: User,
        catatan: str,
    ) -> Order:
        """Verifikasi pesanan yang ditahan oleh sistem anti-fraud."""

        catatan = " ".join((catatan or "").split())

        if len(catatan) < 5:
            raise ValueError(
                "Catatan verifikasi minimal 5 karakter."
            )

        if len(catatan) > 500:
            raise ValueError(
                "Catatan verifikasi maksimal 500 karakter."
            )

        order = db.session.scalar(
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )

        if order is None:
            raise LookupError("Pesanan tidak ditemukan.")

        if not order.ditahan:
            raise ValueError(
                "Pesanan tidak sedang ditahan atau sudah diverifikasi."
            )

        order.review_verified_by = admin.id
        order.review_verified_at = datetime.now(timezone.utc)

        lanjutkan_pesanan = (
            order.status == "Menunggu pembayaran"
            and order.payment is not None
            and order.payment.status == "Disetujui"
        )

        if lanjutkan_pesanan:
            order.status = "Diproses"

            if order.certificate_delivery is None:
                db.session.add(
                    CertificateEmailDelivery(
                        order=order,
                        status="pending",
                    )
                )

        audit.catat(
            "pesanan_verifikasi_admin",
            "order",
            order.id,
            catatan,
            actor=admin,
            event_action="admin.order.review_verified",
            category="administration",
            outcome="success",
            severity="medium",
            context={
                "order_number": order.order_number,
                "review_reason": order.review_reason or "",
            },
        )

        db.session.commit()

        if lanjutkan_pesanan:
            from app.services.certificate_delivery_service import (
                kirim_sertifikat_untuk_order,
            )
            kirim_sertifikat_untuk_order(order.id)

        return order

    @classmethod
    def batalkan_oleh_customer(cls, order_id: int, customer: User) -> Order:
        """Pelanggan membatalkan pesanan sendiri selama belum dibayar."""

        order = db.session.scalar(
            select(Order)
            .where(
                Order.id == order_id,
                Order.user_id == customer.id,
            )
            .with_for_update()
        )

        if order is None:
            raise LookupError("Pesanan tidak ditemukan.")

        if order.status != "Menunggu pembayaran":
            raise ValueError(
                "Pesanan ini sudah tidak bisa dibatalkan sendiri. Hubungi admin bila perlu."
            )

        # Pastikan pembayaran belum lunas sebelum stok dikembalikan.
        if order.payment and (
            order.payment.status == "Disetujui"
            or order.payment.paid_at is not None
        ):
            raise ValueError(
                "Pesanan sudah dibayar dan menunggu penanganan admin."
            )

        cls.kembalikan_stok(order)

        order.status = "Dibatalkan"

        if order.payment:
            order.payment.status = "Dibatalkan"
            order.payment.review_note = "Dibatalkan oleh pelanggan."

        audit.catat(
            "pesanan_dibatalkan_pelanggan",
            "order",
            order.id,
            order.order_number,
        )

        db.session.commit()
        return order

    @classmethod
    def kedaluwarsakan(cls) -> int:
        """Batalkan pesanan yang melewati batas bayar tanpa pembayaran."""
        ttl = int(current_app.config.get("ORDER_PAYMENT_TTL_JAM", 24))
        batas = datetime.now(timezone.utc) - timedelta(hours=ttl)

        kandidat = db.session.scalars(
            select(Order)
            .where(
                Order.status == "Menunggu pembayaran",
                Order.created_at < batas,
            )
            .with_for_update(skip_locked=True)
        ).all()

        jumlah_dibatalkan = 0

        for order in kandidat:
            # Pesanan yang sudah dibayar tidak boleh dianggap kedaluwarsa.
            if order.payment and (
                order.payment.status == "Disetujui"
                or order.payment.paid_at is not None
            ):
                continue

            cls.kembalikan_stok(order)
            order.status = "Dibatalkan"

            if order.payment:
                order.payment.status = "Kedaluwarsa"
                order.payment.review_note = "Batas waktu pembayaran berakhir."

            jumlah_dibatalkan += 1

        if kandidat:
            db.session.commit()

        return jumlah_dibatalkan