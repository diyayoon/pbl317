"""Pengajuan refund customer, keputusan admin, dan konfirmasi Midtrans."""
import pytest

from app.extensions import db
from app.models import AuditLog, Order, Product, RefundRequest
from tests.conftest import buat_alamat, daftar_dan_login, login_admin


def _order_lunas(client, app, midtrans_ready):
    daftar_dan_login(client)
    address_id = buat_alamat(client)
    response = client.post("/customer/api/orders", json={
        "address_id": address_id, "payment_method": "Midtrans", "direct_product_id": 1, "quantity": 1,
    })
    assert response.status_code == 201
    order = response.get_json()["order"]
    with app.app_context():
        row = db.session.get(Order, order["id"])
        row.status = "Diproses"
        row.payment.status = "Disetujui"
        row.payment.gateway_status = "settlement"
        row.payment.gateway_payment_type = "qris"
        row.payment.gateway_transaction_id = "transaction-test"
        db.session.commit()
    return order


def test_customer_dapat_mengajukan_refund_dan_admin_melihat_readonly(app, client, midtrans_ready, monkeypatch):
    order = _order_lunas(client, app, midtrans_ready)
    from app.services import midtrans_service as ms
    monkeypatch.setattr(ms, "_http", lambda method, url, body=None: (200, {
        "status_code": "200", "order_id": order["orderNumber"], "gross_amount": f"{order['total']}.00",
        "transaction_status": "settlement", "payment_type": "qris", "transaction_id": "transaction-test",
    }))
    response = client.post(f"/customer/api/orders/{order['id']}/refund", json={"alasan": "Barang tidak sesuai deskripsi."})
    assert response.status_code == 201
    with app.app_context():
        request_row = RefundRequest.query.one()
        assert request_row.status == "Menunggu persetujuan"
        assert request_row.amount == order["total"]
        refund_id = request_row.id
    admin = app.test_client()
    assert login_admin(admin).status_code == 302
    listing = admin.get("/admin/api/refund").get_json()
    assert listing[0]["id"] == refund_id
    assert listing[0]["status"] == "Menunggu persetujuan"


def test_admin_reject_refund_tidak_mengubah_pesanan_dan_pembayaran(app, client, midtrans_ready, monkeypatch):
    order = _order_lunas(client, app, midtrans_ready)
    from app.services import midtrans_service as ms
    monkeypatch.setattr(ms, "_http", lambda method, url, body=None: (200, {
        "status_code": "200", "gross_amount": f"{order['total']}.00", "transaction_status": "settlement", "payment_type": "qris",
    }))
    assert client.post(f"/customer/api/orders/{order['id']}/refund", json={"alasan": "Saya berubah pikiran."}).status_code == 201
    admin = app.test_client(); login_admin(admin)
    with app.app_context():
        refund_id = RefundRequest.query.one().id
    response = admin.post(f"/admin/api/refund/{refund_id}/tinjau", json={"aksi": "tolak", "catatan": "Alasan tidak memenuhi kebijakan toko."})
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(Order, order["id"])
        assert row.status == "Diproses" and row.payment.status == "Disetujui"
        assert db.session.get(RefundRequest, refund_id).status == "Ditolak"


def test_admin_approve_refund_then_sync_confirms_and_returns_stock(app, client, midtrans_ready, monkeypatch):
    order = _order_lunas(client, app, midtrans_ready)
    from app.services import midtrans_service as ms
    state = {"approved": False, "refund_body": None}

    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            base = {"status_code": "200", "order_id": order["orderNumber"], "gross_amount": f"{order['total']}.00",
                    "transaction_id": "transaction-test", "payment_type": "qris"}
            if state["approved"]:
                base.update({"transaction_status": "refund", "refunds": [{
                    "refund_key": state["refund_body"]["refund_key"], "refund_amount": str(order["total"]),
                    "bank_confirmed_at": "2026-11-05 00:00:00",
                }]})
            else:
                base["transaction_status"] = "settlement"
            return 200, base
        if method == "POST" and url.endswith("/refund"):
            state["approved"] = True; state["refund_body"] = body
            return 200, {"status_code": "200", "transaction_status": "refund", "refund_chargeback_id": "refund-123"}
        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)
    assert client.post(f"/customer/api/orders/{order['id']}/refund", json={"alasan": "Barang tidak sesuai deskripsi."}).status_code == 201
    admin = app.test_client(); login_admin(admin)
    with app.app_context():
        refund_id = RefundRequest.query.one().id
        stock_before = db.session.get(Product, 1).stock
    approved = admin.post(f"/admin/api/refund/{refund_id}/tinjau", json={"aksi": "setujui", "catatan": "Disetujui setelah pemeriksaan."})
    assert approved.status_code == 200 and approved.get_json()["refund"]["status"] == "Diproses"
    synced = admin.post(f"/admin/api/refund/{refund_id}/sinkron", json={})
    assert synced.status_code == 200 and synced.get_json()["refund"]["status"] == "Berhasil"
    with app.app_context():
        row = db.session.get(Order, order["id"])
        assert row.status == "Direfund" and row.payment.status == "Direfund"
        assert row.stock_returned is True
        assert db.session.get(Product, 1).stock == stock_before + 1
    ulang = admin.post(
        f"/admin/api/refund/{refund_id}/sinkron",
        json={}
    )

    assert ulang.status_code == 200

    with app.app_context():
        row = db.session.get(Order, order["id"])
        assert row.stock_returned is True
        assert db.session.get(Product, 1).stock == stock_before + 1

def test_admin_refund_gateway_gagal_status_pesanan_pembayaran_dan_stok_tetap(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            return 200, {
                "status_code": "200",
                "order_id": order["orderNumber"],
                "gross_amount": f"{order['total']}.00",
                "transaction_id": "transaction-test",
                "transaction_status": "settlement",
                "payment_type": "qris",
            }

        if method == "POST" and url.endswith("/refund"):
            return 500, {
                "status_code": "500",
                "status_message": "Simulasi gateway gagal",
            }

        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)

    # Customer mengajukan refund.
    pengajuan = client.post(
        f"/customer/api/orders/{order['id']}/refund",
        json={"alasan": "Barang tidak sesuai deskripsi."},
    )
    assert pengajuan.status_code == 201

    admin = app.test_client()
    login_admin(admin)

    with app.app_context():
        refund_id = RefundRequest.query.one().id
        stock_before = db.session.get(Product, 1).stock

    # Admin menyetujui, tetapi gateway menolak permintaan.
    response = admin.post(
        f"/admin/api/refund/{refund_id}/tinjau",
        json={
            "aksi": "setujui",
            "catatan": "Disetujui setelah pemeriksaan.",
        },
    )

    assert response.status_code == 502

    with app.app_context():
        db.session.expire_all()

        refund = db.session.get(RefundRequest, refund_id)
        row = db.session.get(Order, order["id"])
        audit_row = AuditLog.query.filter_by(
            action="refund_gateway_gagal",
            target_type="refund",
            target_id=str(refund_id),
        ).one_or_none()

        assert refund.status == "Gagal"

        assert row.status == "Diproses"
        assert row.payment.status == "Disetujui"

        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before

        assert audit_row is not None

def test_customer_hanya_bisa_refund_pesanan_miliknya_sendiri(client, app, midtrans_ready):
    order = _order_lunas(client, app, midtrans_ready)
    other = app.test_client()
    daftar_dan_login(other, email="other@test.local", nama="Pembeli Lain")
    response = other.post(f"/customer/api/orders/{order['id']}/refund", json={"alasan": "Barang tidak sesuai deskripsi."})
    assert response.status_code == 404


def test_customer_tidak_bisa_refund_metode_transfer_bank(app, client, midtrans_ready, monkeypatch):
    order = _order_lunas(client, app, midtrans_ready)
    from app.services import midtrans_service as ms
    monkeypatch.setattr(ms, "_http", lambda method, url, body=None: (200, {
        "status_code": "200", "gross_amount": f"{order['total']}.00", "transaction_status": "settlement", "payment_type": "bank_transfer",
    }))
    response = client.post(f"/customer/api/orders/{order['id']}/refund", json={"alasan": "Barang tidak sesuai deskripsi."})
    assert response.status_code == 409

def test_admin_dapat_mencoba_ulang_refund_setelah_gateway_gagal(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    state = {"refund_attempts": 0}

    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            return 200, {
                "status_code": "200",
                "order_id": order["orderNumber"],
                "gross_amount": f"{order['total']}.00",
                "transaction_id": "transaction-test",
                "transaction_status": "settlement",
                "payment_type": "qris",
            }

        if method == "POST" and url.endswith("/refund"):
            state["refund_attempts"] += 1

            if state["refund_attempts"] == 1:
                return 500, {
                    "status_code": "500",
                    "status_message": "Simulasi gateway gagal",
                }

            return 200, {
                "status_code": "200",
                "transaction_status": "refund",
                "refund_chargeback_id": "refund-retry-123",
            }

        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)

    pengajuan = client.post(
        f"/customer/api/orders/{order['id']}/refund",
        json={"alasan": "Barang tidak sesuai deskripsi."},
    )
    assert pengajuan.status_code == 201

    admin = app.test_client()
    login_admin(admin)

    with app.app_context():
        refund_id = RefundRequest.query.one().id
        stock_before = db.session.get(Product, 1).stock

    # Percobaan pertama: gateway gagal.
    gagal = admin.post(
        f"/admin/api/refund/{refund_id}/tinjau",
        json={
            "aksi": "setujui",
            "catatan": "Persetujuan percobaan pertama.",
        },
    )
    assert gagal.status_code == 502

    with app.app_context():
        db.session.expire_all()

        refund = db.session.get(RefundRequest, refund_id)
        assert refund.status == "Gagal"

        audit_gagal = AuditLog.query.filter_by(
            action="refund_gateway_gagal",
            target_type="refund",
            target_id=str(refund_id),
        ).one_or_none()

        assert audit_gagal is not None

    # Percobaan kedua: gateway berhasil menerima permintaan.
    retry = admin.post(
        f"/admin/api/refund/{refund_id}/tinjau",
        json={
            "aksi": "setujui",
            "catatan": "Percobaan ulang setelah gateway pulih.",
        },
    )

    assert retry.status_code == 200, retry.get_json()
    assert retry.get_json()["refund"]["status"] == "Diproses"

    with app.app_context():
        db.session.expire_all()

        refund = db.session.get(RefundRequest, refund_id)
        row = db.session.get(Order, order["id"])

        assert refund.status == "Diproses"
        assert refund.gateway_status == "refund"
        assert refund.gateway_refund_id == "refund-retry-123"

        assert row.status == "Diproses"
        assert row.payment.status == "Disetujui"

        # Stok belum kembali karena belum ada konfirmasi akhir.
        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before

        audit_berhasil = AuditLog.query.filter_by(
            action="refund_dikirim_ke_gateway",
            target_type="refund",
            target_id=str(refund_id),
        ).one_or_none()

        assert audit_berhasil is not None

    assert state["refund_attempts"] == 2

def test_pesanan_tidak_bisa_dikirim_selama_refund_menunggu_persetujuan(app, client, midtrans_ready, monkeypatch):
    order = _order_lunas(client, app, midtrans_ready)
    from app.services import midtrans_service as ms
    monkeypatch.setattr(ms, "_http", lambda method, url, body=None: (200, {
        "status_code": "200", "gross_amount": f"{order['total']}.00",
        "transaction_status": "settlement", "payment_type": "qris",
    }))
    assert client.post(f"/customer/api/orders/{order['id']}/refund", json={"alasan": "Barang tidak sesuai deskripsi."}).status_code == 201
    admin = app.test_client(); login_admin(admin)
    response = admin.patch(f"/admin/api/pesanan/{order['id']}", json={"status": "Dikirim"})
    assert response.status_code == 422
    assert "refund" in response.get_json()["error"].lower()


def test_refund_partial_dari_gateway_tidak_menandai_pesanan_direfund(app, client, midtrans_ready, monkeypatch):
    order = _order_lunas(client, app, midtrans_ready)
    from app.services import midtrans_service as ms
    state = {"refund_key": None}

    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            if state["refund_key"]:
                return 200, {"status_code": "200", "gross_amount": f"{order['total']}.00",
                             "transaction_status": "partial_refund", "payment_type": "qris",
                             "refunds": [{"refund_key": state["refund_key"], "refund_amount": "500000.00",
                                          "bank_confirmed_at": "2026-11-05 00:00:00"}]}
            return 200, {"status_code": "200", "gross_amount": f"{order['total']}.00",
                         "transaction_status": "settlement", "payment_type": "qris"}
        if method == "POST" and url.endswith("/refund"):
            state["refund_key"] = body["refund_key"]
            return 200, {"status_code": "200", "transaction_status": "partial_refund"}
        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)
    assert client.post(f"/customer/api/orders/{order['id']}/refund", json={"alasan": "Barang tidak sesuai deskripsi."}).status_code == 201
    admin = app.test_client(); login_admin(admin)
    with app.app_context():
        refund_id = RefundRequest.query.one().id
    assert admin.post(f"/admin/api/refund/{refund_id}/tinjau", json={"aksi": "setujui"}).status_code == 200
    response = admin.post(f"/admin/api/refund/{refund_id}/sinkron", json={})
    assert response.status_code == 200
    assert response.get_json()["refund"]["status"] == "Diproses"
    with app.app_context():
        row = db.session.get(Order, order["id"])
        assert row.status == "Diproses" and row.payment.status == "Disetujui"

def test_admin_batalkan_pesanan_mencurigakan_dan_selesaikan_refund_manual(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    # Simulasikan transaksi Midtrans yang memerlukan refund manual.
    with app.app_context():
        row = db.session.get(Order, order["id"])
        row.payment.gateway_payment_type = "bank_transfer"
        db.session.commit()

        stock_before = db.session.get(Product, 1).stock

    # Mock status Midtrans. Tidak ada koneksi ke gateway sungguhan.
    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            return 200, {
                "status_code": "200",
                "order_id": order["orderNumber"],
                "gross_amount": f"{order['total']}.00",
                "transaction_id": "transaction-test",
                "transaction_status": "settlement",
                "payment_type": "bank_transfer",
            }

        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)

    admin = app.test_client()
    login_admin(admin)

    # Tahap 1: Admin membatalkan pesanan mencurigakan.
    dibatalkan = admin.post(
        f"/admin/api/pesanan/{order['id']}/batalkan-curiga",
        json={
            "alasan": "Transaksi terindikasi aktivitas mencurigakan."
        },
    )

    assert dibatalkan.status_code == 200, dibatalkan.get_json()
    assert dibatalkan.get_json()["hasil"] == "refund_manual"

    with app.app_context():
        db.session.expire_all()

        refund = RefundRequest.query.filter_by(
            order_id=order["id"]
        ).one()

        row = db.session.get(Order, order["id"])
        refund_id = refund.id

        assert refund.status == "Perlu refund manual"
        assert row.status == "Dibatalkan"
        assert row.payment.status == "Disetujui"

        assert row.stock_returned is True
        assert db.session.get(Product, 1).stock == stock_before + 1

        audit_pembatalan = AuditLog.query.filter_by(
            event_action="admin.order.cancelled_suspected_fraud",
            target_type="order",
            target_id=str(order["id"]),
        ).one_or_none()

        audit_refund_manual = AuditLog.query.filter_by(
            event_action="refund.manual_required",
            target_type="refund",
            target_id=str(refund_id),
        ).one_or_none()

        assert audit_pembatalan is not None
        assert audit_refund_manual is not None

    # Tahap 2: Admin mengonfirmasi penyelesaian refund manual.
    selesai = admin.post(
        f"/admin/api/refund/{refund_id}/manual-selesai",
        json={
            "catatan": "Pengembalian dana telah ditransfer."
        },
    )

    assert selesai.status_code == 200, selesai.get_json()
    assert selesai.get_json()["refund"]["status"] == "Berhasil"

    with app.app_context():
        db.session.expire_all()

        refund = db.session.get(RefundRequest, refund_id)
        row = db.session.get(Order, order["id"])

        assert refund.status == "Berhasil"
        assert refund.completed_at is not None

        assert row.status == "Direfund"
        assert row.payment.status == "Direfund"

        # Stok tidak boleh dikembalikan untuk kedua kalinya.
        assert row.stock_returned is True
        assert db.session.get(Product, 1).stock == stock_before + 1

        audit_selesai = AuditLog.query.filter_by(
            event_action="refund.manual_completed",
            target_type="refund",
            target_id=str(refund_id),
        ).one_or_none()

        assert audit_selesai is not None


def _order_belum_dibayar(client):
    daftar_dan_login(client)
    address_id = buat_alamat(client)
    response = client.post("/customer/api/orders", json={
        "address_id": address_id,
        "payment_method": "Midtrans",
        "direct_product_id": 1,
        "quantity": 1,
    })
    assert response.status_code == 201
    return response.get_json()["order"]


def _catat_refund(row, status):
    refund = RefundRequest(
        order_id=row.id,
        user_id=row.user_id,
        reason="Permintaan refund untuk pengujian.",
        amount=row.total,
        status=status,
        refund_key=f"RF-TEST-{row.id}",
    )
    db.session.add(refund)
    db.session.commit()
    return refund.id


@pytest.mark.parametrize(
    ("case", "expected_status"),
    [
        ("refund_tidak_ditemukan", 404),
        ("refund_belum_diproses", 409),
    ],
)
def test_sinkron_refund_menolak_permintaan_yang_tidak_dapat_disinkronkan(
    app, client, midtrans_ready, monkeypatch, case, expected_status
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    def fake_http(method, url, body=None):
        raise AssertionError("Status gateway tidak boleh diambil untuk refund ini.")

    monkeypatch.setattr(ms, "_http", fake_http)

    with app.app_context():
        row = db.session.get(Order, order["id"])
        stock_before = db.session.get(Product, 1).stock
        if case == "refund_belum_diproses":
            refund_id = _catat_refund(row, "Menunggu persetujuan")
        else:
            refund_id = order["id"] + 1000

    admin = app.test_client()
    login_admin(admin)
    response = admin.post(
        f"/admin/api/refund/{refund_id}/sinkron",
        json={},
    )

    assert response.status_code == expected_status

    with app.app_context():
        db.session.expire_all()
        row = db.session.get(Order, order["id"])
        assert row.status == "Diproses"
        assert row.payment.status == "Disetujui"
        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before
        if case == "refund_belum_diproses":
            assert db.session.get(RefundRequest, refund_id).status == (
                "Menunggu persetujuan"
            )
        else:
            assert RefundRequest.query.filter_by(order_id=order["id"]).count() == 0


def test_admin_batalkan_pesanan_mencurigakan_yang_belum_dibayar(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_belum_dibayar(client)

    from app.services import midtrans_service as ms

    calls = []

    def fake_http(method, url, body=None):
        calls.append((method, url, body))
        return 200, {"status_code": "200"}

    monkeypatch.setattr(ms, "_http", fake_http)

    with app.app_context():
        stock_before = db.session.get(Product, 1).stock

    admin = app.test_client()
    login_admin(admin)
    response = admin.post(
        f"/admin/api/pesanan/{order['id']}/batalkan-curiga",
        json={"alasan": "Transaksi terindikasi aktivitas mencurigakan."},
    )

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["hasil"] == "dibatalkan"
    assert calls == [(
        "POST",
        f"https://api.sandbox.midtrans.com/v2/{order['orderNumber']}/cancel",
        None,
    )]

    with app.app_context():
        db.session.expire_all()
        row = db.session.get(Order, order["id"])

        assert row.status == "Dibatalkan"
        assert row.payment.status == "Dibatalkan"
        assert row.payment.review_note == (
            "Pesanan dibatalkan admin karena dugaan penipuan."
        )
        assert row.stock_returned is True
        assert db.session.get(Product, 1).stock == stock_before + 1
        assert RefundRequest.query.filter_by(order_id=order["id"]).count() == 0

        audit_row = AuditLog.query.filter_by(
            event_action="admin.order.cancelled_suspected_fraud",
            target_type="order",
            target_id=str(order["id"]),
        ).one_or_none()
        assert audit_row is not None
        assert audit_row.outcome == "success"


@pytest.mark.parametrize(
    ("http_status", "gateway_status", "expected_status"),
    [
        (500, "500", 502),
        (200, "500", 409),
    ],
)
def test_admin_pembatalan_mencurigakan_pesanan_belum_dibayar_gagal_tanpa_perubahan(
    app, client, midtrans_ready, monkeypatch,
    http_status, gateway_status, expected_status,
):
    order = _order_belum_dibayar(client)

    from app.services import midtrans_service as ms

    calls = []

    def fake_http(method, url, body=None):
        calls.append((method, url, body))
        return http_status, {"status_code": gateway_status}

    monkeypatch.setattr(ms, "_http", fake_http)

    with app.app_context():
        stock_before = db.session.get(Product, 1).stock

    admin = app.test_client()
    login_admin(admin)
    response = admin.post(
        f"/admin/api/pesanan/{order['id']}/batalkan-curiga",
        json={"alasan": "Transaksi terindikasi aktivitas mencurigakan."},
    )

    assert response.status_code == expected_status
    assert response.get_json()["error"] == (
        "Midtrans belum berhasil membatalkan transaksi."
    )
    assert len(calls) == 1

    with app.app_context():
        db.session.expire_all()
        row = db.session.get(Order, order["id"])

        assert row.status == "Menunggu pembayaran"
        assert row.payment.status == "Menunggu pembayaran"
        assert row.payment.paid_at is None
        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before
        assert RefundRequest.query.filter_by(order_id=order["id"]).count() == 0
        assert AuditLog.query.filter_by(
            event_action="admin.order.cancelled_suspected_fraud",
            target_type="order",
            target_id=str(order["id"]),
        ).count() == 0


def test_admin_pembatalan_mencurigakan_pesanan_belum_dibayar_gateway_tidak_terjangkau(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_belum_dibayar(client)

    from app.services import midtrans_service as ms

    def fake_http(method, url, body=None):
        raise ms.ErrorMidtrans("Gateway tidak dapat dihubungi.", 503)

    monkeypatch.setattr(ms, "_http", fake_http)

    with app.app_context():
        stock_before = db.session.get(Product, 1).stock

    admin = app.test_client()
    login_admin(admin)
    response = admin.post(
        f"/admin/api/pesanan/{order['id']}/batalkan-curiga",
        json={"alasan": "Transaksi terindikasi aktivitas mencurigakan."},
    )

    assert response.status_code == 503
    assert response.get_json()["error"] == "Gateway tidak dapat dihubungi."

    with app.app_context():
        db.session.expire_all()
        row = db.session.get(Order, order["id"])
        assert row.status == "Menunggu pembayaran"
        assert row.payment.status == "Menunggu pembayaran"
        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before


@pytest.mark.parametrize(
    ("case", "alasan", "expected_status"),
    [
        ("pendek", "pendek", 422),
        ("terlalu_panjang", "x" * 501, 422),
        ("midtrans_mati", "Transaksi terindikasi aktivitas mencurigakan.", 503),
    ],
)
def test_pembatalan_curiga_menolak_alasan_tidak_valid_atau_midtrans_mati(
    app, client, midtrans_ready, monkeypatch, case, alasan, expected_status
):
    order = _order_belum_dibayar(client)

    from app.services import midtrans_service as ms

    calls = []

    def fake_http(method, url, body=None):
        calls.append((method, url, body))
        raise AssertionError("Gateway tidak seharusnya dipanggil untuk validasi ini.")

    monkeypatch.setattr(ms, "_http", fake_http)
    if case == "midtrans_mati":
        app.config["MIDTRANS_SERVER_KEY"] = ""

    with app.app_context():
        stock_before = db.session.get(Product, 1).stock

    admin = app.test_client()
    login_admin(admin)
    response = admin.post(
        f"/admin/api/pesanan/{order['id']}/batalkan-curiga",
        json={"alasan": alasan},
    )

    assert response.status_code == expected_status
    assert calls == []

    with app.app_context():
        db.session.expire_all()
        row = db.session.get(Order, order["id"])
        assert row.status == "Menunggu pembayaran"
        assert row.payment.status == "Menunggu pembayaran"
        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before
        assert RefundRequest.query.filter_by(order_id=order["id"]).count() == 0


@pytest.mark.parametrize(
    ("case", "expected_status"),
    [
        ("tidak_ditemukan", 404),
        ("status_tidak_bisa_dibatalkan", 409),
        ("bukan_midtrans", 409),
        ("refund_aktif", 409),
    ],
)
def test_pembatalan_curiga_menolak_order_yang_tidak_memenuhi_syarat(
    app, client, midtrans_ready, monkeypatch, case, expected_status
):
    order = _order_belum_dibayar(client)

    from app.services import midtrans_service as ms

    def fake_http(method, url, body=None):
        raise AssertionError("Gateway tidak seharusnya dipanggil untuk order yang ditolak.")

    monkeypatch.setattr(ms, "_http", fake_http)
    target_id = order["id"]

    with app.app_context():
        row = db.session.get(Order, order["id"])
        if case == "status_tidak_bisa_dibatalkan":
            row.status = "Dikirim"
            db.session.commit()
        elif case == "bukan_midtrans":
            row.payment_method = "Transfer Bank"
            db.session.commit()
        elif case == "refund_aktif":
            _catat_refund(row, "Gagal")
        elif case == "tidak_ditemukan":
            target_id = order["id"] + 1000

        stock_before = db.session.get(Product, 1).stock

    admin = app.test_client()
    login_admin(admin)
    response = admin.post(
        f"/admin/api/pesanan/{target_id}/batalkan-curiga",
        json={"alasan": "Transaksi terindikasi aktivitas mencurigakan."},
    )

    assert response.status_code == expected_status

    with app.app_context():
        db.session.expire_all()
        row = db.session.get(Order, order["id"])
        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before
        if case == "status_tidak_bisa_dibatalkan":
            assert row.status == "Dikirim"
        elif case == "bukan_midtrans":
            assert row.status == "Menunggu pembayaran"
            assert row.payment.status == "Menunggu pembayaran"
        else:
            assert row.status == "Menunggu pembayaran"
            assert row.payment.status == "Menunggu pembayaran"

        refund_count = RefundRequest.query.filter_by(order_id=order["id"]).count()
        assert refund_count == (1 if case == "refund_aktif" else 0)
        assert AuditLog.query.filter_by(
            event_action="admin.order.cancelled_suspected_fraud",
            target_type="order",
            target_id=str(order["id"]),
        ).count() == 0


@pytest.mark.parametrize(
    ("case", "expected_status"),
    [
        ("alasan_pendek", 422),
        ("midtrans_mati", 503),
        ("order_sudah_dikirim", 409),
        ("pembayaran_belum_disetujui", 409),
        ("refund_aktif", 409),
    ],
)
def test_pengajuan_refund_menolak_alasan_dan_state_yang_tidak_valid(
    app, client, midtrans_ready, monkeypatch, case, expected_status
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    calls = []

    def fake_http(method, url, body=None):
        calls.append((method, url, body))
        raise AssertionError("Gateway tidak seharusnya dipanggil untuk validasi ini.")

    monkeypatch.setattr(ms, "_http", fake_http)

    with app.app_context():
        row = db.session.get(Order, order["id"])
        if case == "order_sudah_dikirim":
            row.status = "Dikirim"
            db.session.commit()
        elif case == "pembayaran_belum_disetujui":
            row.payment.status = "Menunggu pembayaran"
            db.session.commit()
        elif case == "refund_aktif":
            _catat_refund(row, "Diproses")
        stock_before = db.session.get(Product, 1).stock

    if case == "midtrans_mati":
        app.config["MIDTRANS_SERVER_KEY"] = ""

    alasan = "pendek" if case == "alasan_pendek" else "Barang tidak sesuai deskripsi."
    response = client.post(
        f"/customer/api/orders/{order['id']}/refund",
        json={"alasan": alasan},
    )

    assert response.status_code == expected_status
    assert calls == []

    with app.app_context():
        db.session.expire_all()
        row = db.session.get(Order, order["id"])
        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before
        assert RefundRequest.query.filter_by(order_id=order["id"]).count() == (
            1 if case == "refund_aktif" else 0
        )


@pytest.mark.parametrize(
    ("gateway_data", "expected_status"),
    [
        ({"gross_amount": "nominal-rusak", "transaction_status": "settlement", "payment_type": "qris"}, 502),
        ({"gross_amount": "1.00", "transaction_status": "settlement", "payment_type": "qris"}, 409),
        ({"transaction_status": "pending", "payment_type": "qris"}, 409),
        ({"transaction_status": "capture", "fraud_status": "challenge", "payment_type": "credit_card"}, 409),
        ({"transaction_status": "capture", "fraud_status": "accept", "payment_type": "qris"}, 409),
    ],
)
def test_pengajuan_refund_menolak_nominal_atau_status_gateway_tidak_valid(
    app, client, midtrans_ready, monkeypatch, gateway_data, expected_status
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    def fake_http(method, url, body=None):
        assert method == "GET"
        assert url.endswith(f"/{order['orderNumber']}/status")
        data = {
            "status_code": "200",
            "order_id": order["orderNumber"],
            "gross_amount": f"{order['total']}.00",
            "transaction_status": "settlement",
            "payment_type": "qris",
        }
        data.update(gateway_data)
        return 200, data

    monkeypatch.setattr(ms, "_http", fake_http)

    response = client.post(
        f"/customer/api/orders/{order['id']}/refund",
        json={"alasan": "Barang tidak sesuai deskripsi."},
    )

    assert response.status_code == expected_status
    with app.app_context():
        db.session.expire_all()
        row = db.session.get(Order, order["id"])
        assert row.status == "Diproses"
        assert row.payment.status == "Disetujui"
        assert row.stock_returned is False
        assert RefundRequest.query.filter_by(order_id=order["id"]).count() == 0

def test_admin_batalkan_pesanan_mencurigakan_refund_otomatis_dikirim(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    state = {"refund_body": None}

    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            return 200, {
                "status_code": "200",
                "order_id": order["orderNumber"],
                "gross_amount": f"{order['total']}.00",
                "transaction_id": "transaction-test",
                "transaction_status": "settlement",
                "payment_type": "qris",
            }

        if method == "POST" and url.endswith("/refund"):
            state["refund_body"] = body
            return 200, {
                "status_code": "200",
                "transaction_status": "refund",
                "refund_chargeback_id": "refund-auto-123",
            }

        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)

    admin = app.test_client()
    login_admin(admin)

    with app.app_context():
        stock_before = db.session.get(Product, 1).stock

    response = admin.post(
        f"/admin/api/pesanan/{order['id']}/batalkan-curiga",
        json={
            "alasan": "Transaksi terindikasi aktivitas mencurigakan."
        },
    )

    assert response.status_code == 200, response.get_json()

    hasil = response.get_json()
    assert hasil["hasil"] == "refund_dikirim"
    assert hasil["refund"]["status"] == "Diproses"

    assert state["refund_body"] is not None
    assert state["refund_body"]["amount"] == order["total"]

    with app.app_context():
        db.session.expire_all()

        refund = RefundRequest.query.filter_by(
            order_id=order["id"]
        ).one()

        row = db.session.get(Order, order["id"])

        assert refund.status == "Diproses"
        assert refund.gateway_status == "refund"
        assert refund.gateway_refund_id == "refund-auto-123"

        assert row.status == "Diproses"
        assert row.payment.status == "Disetujui"

        # Stok belum dikembalikan sebelum konfirmasi akhir.
        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before

        audit_pembatalan = AuditLog.query.filter_by(
            event_action="admin.order.cancelled_suspected_fraud",
            target_type="order",
            target_id=str(order["id"]),
        ).one_or_none()

        audit_refund = AuditLog.query.filter_by(
            action="refund_dikirim_ke_gateway",
            target_type="refund",
            target_id=str(refund.id),
        ).one_or_none()

        assert audit_pembatalan is not None
        assert audit_refund is not None

def test_admin_batalkan_pesanan_mencurigakan_refund_otomatis_gagal(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            return 200, {
                "status_code": "200",
                "order_id": order["orderNumber"],
                "gross_amount": f"{order['total']}.00",
                "transaction_id": "transaction-test",
                "transaction_status": "settlement",
                "payment_type": "qris",
            }

        if method == "POST" and url.endswith("/refund"):
            return 500, {
                "status_code": "500",
                "status_message": "Simulasi kegagalan refund otomatis",
            }

        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)

    admin = app.test_client()
    login_admin(admin)

    with app.app_context():
        stock_before = db.session.get(Product, 1).stock

    response = admin.post(
        f"/admin/api/pesanan/{order['id']}/batalkan-curiga",
        json={
            "alasan": "Transaksi terindikasi aktivitas mencurigakan."
        },
    )

    assert response.status_code == 502

    with app.app_context():
        db.session.expire_all()

        refund = RefundRequest.query.filter_by(
            order_id=order["id"]
        ).one()

        row = db.session.get(Order, order["id"])

        assert refund.status == "Gagal"

        assert row.status == "Diproses"
        assert row.payment.status == "Disetujui"

        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before

        audit_gagal = AuditLog.query.filter_by(
            action="refund_gateway_gagal",
            target_type="refund",
            target_id=str(refund.id),
        ).one_or_none()

        assert audit_gagal is not None

def test_sinkron_refund_midtrans_cancel_membatalkan_pesanan_dan_mengembalikan_stok(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    state = {"refund_dikirim": False}

    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            status = "cancel" if state["refund_dikirim"] else "settlement"

            return 200, {
                "status_code": "200",
                "order_id": order["orderNumber"],
                "gross_amount": f"{order['total']}.00",
                "transaction_id": "transaction-test",
                "transaction_status": status,
                "payment_type": "qris",
            }

        if method == "POST" and url.endswith("/refund"):
            state["refund_dikirim"] = True

            return 200, {
                "status_code": "200",
                "transaction_status": "request_accepted",
                "refund_chargeback_id": "refund-cancel-123",
            }

        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)

    pengajuan = client.post(
        f"/customer/api/orders/{order['id']}/refund",
        json={"alasan": "Barang tidak sesuai deskripsi."},
    )
    assert pengajuan.status_code == 201

    admin = app.test_client()
    login_admin(admin)

    with app.app_context():
        refund_id = RefundRequest.query.one().id
        stock_before = db.session.get(Product, 1).stock

    # Admin menyetujui pengajuan refund.
    approved = admin.post(
        f"/admin/api/refund/{refund_id}/tinjau",
        json={
            "aksi": "setujui",
            "catatan": "Disetujui setelah pemeriksaan.",
        },
    )

    assert approved.status_code == 200, approved.get_json()
    assert approved.get_json()["refund"]["status"] == "Diproses"

    # Midtrans kemudian mengonfirmasi transaksi dibatalkan.
    synced = admin.post(
        f"/admin/api/refund/{refund_id}/sinkron",
        json={},
    )

    assert synced.status_code == 200, synced.get_json()
    assert synced.get_json()["refund"]["status"] == "Berhasil"

    with app.app_context():
        db.session.expire_all()

        refund = db.session.get(RefundRequest, refund_id)
        row = db.session.get(Order, order["id"])

        assert refund.status == "Berhasil"
        assert refund.gateway_status == "cancel"
        assert refund.completed_at is not None

        assert row.status == "Dibatalkan"
        assert row.payment.status == "Dibatalkan"

        assert row.stock_returned is True
        assert db.session.get(Product, 1).stock == stock_before + 1

    assert state["refund_dikirim"] is True

def test_sinkron_refund_nominal_gateway_tidak_valid_tidak_menandai_berhasil(
    app, client, midtrans_ready, monkeypatch
):
    order = _order_lunas(client, app, midtrans_ready)

    from app.services import midtrans_service as ms

    state = {"refund_key": None}

    def fake_http(method, url, body=None):
        if method == "GET" and url.endswith("/status"):
            if state["refund_key"]:
                return 200, {
                    "status_code": "200",
                    "order_id": order["orderNumber"],
                    "gross_amount": f"{order['total']}.00",
                    "transaction_id": "transaction-test",
                    "transaction_status": "refund",
                    "payment_type": "qris",
                    "refunds": [{
                        "refund_key": state["refund_key"],
                        "refund_amount": "nominal-tidak-valid",
                        "bank_confirmed_at": "2026-11-05 00:00:00",
                    }],
                }

            return 200, {
                "status_code": "200",
                "order_id": order["orderNumber"],
                "gross_amount": f"{order['total']}.00",
                "transaction_id": "transaction-test",
                "transaction_status": "settlement",
                "payment_type": "qris",
            }

        if method == "POST" and url.endswith("/refund"):
            state["refund_key"] = body["refund_key"]
            return 200, {
                "status_code": "200",
                "transaction_status": "refund",
                "refund_chargeback_id": "refund-invalid-amount",
            }

        raise AssertionError((method, url))

    monkeypatch.setattr(ms, "_http", fake_http)

    pengajuan = client.post(
        f"/customer/api/orders/{order['id']}/refund",
        json={"alasan": "Barang tidak sesuai deskripsi."},
    )
    assert pengajuan.status_code == 201

    admin = app.test_client()
    login_admin(admin)

    with app.app_context():
        refund_id = RefundRequest.query.one().id
        stock_before = db.session.get(Product, 1).stock

    approved = admin.post(
        f"/admin/api/refund/{refund_id}/tinjau",
        json={"aksi": "setujui"},
    )
    assert approved.status_code == 200, approved.get_json()

    synced = admin.post(
        f"/admin/api/refund/{refund_id}/sinkron",
        json={},
    )

    assert synced.status_code == 200, synced.get_json()
    assert synced.get_json()["refund"]["status"] == "Diproses"

    with app.app_context():
        db.session.expire_all()

        refund = db.session.get(RefundRequest, refund_id)
        row = db.session.get(Order, order["id"])

        assert refund.status == "Diproses"
        assert refund.gateway_status == "refund"

        assert row.status == "Diproses"
        assert row.payment.status == "Disetujui"

        assert row.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_before
