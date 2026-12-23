"""Cabang perilaku bisnis Midtrans dan helper HTTP tanpa akses jaringan."""
import base64
import io
import json
import urllib.error
from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models import AuditLog, Order, Product, RefundRequest
from app.services import midtrans_service as ms
from tests.conftest import buat_alamat, daftar_dan_login, login_admin

KUNCI_UJI = "SB-Mid-server-EDGE-TEST"


def _order(client):
    daftar_dan_login(client)
    address_id = buat_alamat(client)
    response = client.post(
        "/customer/api/orders",
        json={
            "address_id": address_id,
            "payment_method": "Midtrans",
            "direct_product_id": 1,
            "quantity": 1,
        },
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()["order"]


def _status_data(order, transaction_status="settlement"):
    return {
        "order_id": order["orderNumber"],
        "gross_amount": f"{order['total']}.00",
        "transaction_status": transaction_status,
        "fraud_status": "accept",
        "payment_type": "qris",
        "transaction_id": "gateway-edge-1",
    }


def test_http_helper_mengirim_https_json_dan_basic_auth_dengan_mock(app, monkeypatch):
    class Response:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"redirect_url":"https://app.sandbox.midtrans.com/snap/v4/redirection/mock"}'

    calls = []

    def fake_urlopen(request, timeout):
        calls.append((request, timeout))
        return Response()

    monkeypatch.setattr(ms.urllib.request, "urlopen", fake_urlopen)
    with app.app_context():
        app.config["MIDTRANS_SERVER_KEY"] = KUNCI_UJI
        result = ms._http(
            "POST",
            "https://app.sandbox.midtrans.com/snap/v1/transactions",
            {"transaction_details": {"gross_amount": 25_000}},
        )

    request, timeout = calls[0]
    assert result == (
        201,
        {"redirect_url": "https://app.sandbox.midtrans.com/snap/v4/redirection/mock"},
    )
    assert timeout == 15
    assert request.get_header("Authorization") == "Basic " + base64.b64encode(
        f"{KUNCI_UJI}:".encode()
    ).decode()
    assert json.loads(request.data) == {"transaction_details": {"gross_amount": 25_000}}


def test_http_helper_menangani_http_error_dan_mengubah_gangguan_jaringan_ke_error_midtrans(
    app, monkeypatch
):
    with app.app_context():
        app.config["MIDTRANS_SERVER_KEY"] = KUNCI_UJI
        url = "https://api.sandbox.midtrans.com/v2/order/status"

        monkeypatch.setattr(
            ms.urllib.request,
            "urlopen",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                urllib.error.HTTPError(
                    url, 429, "Rate limited", {}, io.BytesIO(b'{"status_code":"429"}')
                )
            ),
        )
        assert ms._http("GET", url) == (429, {"status_code": "429"})

        monkeypatch.setattr(
            ms.urllib.request,
            "urlopen",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                urllib.error.HTTPError(url, 502, "Bad gateway", {}, io.BytesIO(b"not-json"))
            ),
        )
        assert ms._http("GET", url) == (502, {})

        monkeypatch.setattr(
            ms.urllib.request,
            "urlopen",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(urllib.error.URLError("offline")),
        )
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms._http("GET", url)
        assert error.value.kode == 503

        class BadJsonResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return b"not-json"

        monkeypatch.setattr(ms.urllib.request, "urlopen", lambda *_args, **_kwargs: BadJsonResponse())
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms._http("GET", url)
        assert error.value.kode == 503


def test_buat_transaksi_menolak_konfigurasi_pesanan_dan_pembayaran_tidak_valid(
    app, client, midtrans_ready
):
    order_data = _order(client)
    with app.app_context():
        order = db.session.get(Order, order_data["id"])
        app.config["MIDTRANS_SERVER_KEY"] = ""
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.buat_transaksi(order)
        assert error.value.kode == 503

        app.config["MIDTRANS_SERVER_KEY"] = KUNCI_UJI
        invalid_method = SimpleNamespace(
            payment_method="Transfer Bank", status="Menunggu pembayaran", payment=order.payment
        )
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.buat_transaksi(invalid_method)
        assert error.value.kode == 409

        invalid_status = SimpleNamespace(
            payment_method="Midtrans", status="Diproses", payment=order.payment
        )
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.buat_transaksi(invalid_status)
        assert error.value.kode == 409

        missing_payment = SimpleNamespace(
            payment_method="Midtrans", status="Menunggu pembayaran", payment=None
        )
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.buat_transaksi(missing_payment)
        assert error.value.kode == 404


@pytest.mark.parametrize(
    ("status", "url"),
    [
        (200, "http://app.sandbox.midtrans.com/snap/v4/redirection/not-https"),
        (202, "https://app.sandbox.midtrans.com/snap/v4/redirection/not-created"),
    ],
)
def test_buat_transaksi_tidak_menyimpan_tautan_dari_respons_gateway_yang_tidak_valid(
    app, client, midtrans_ready, monkeypatch, status, url
):
    order_data = _order(client)
    monkeypatch.setattr(ms, "_http", lambda *_args, **_kwargs: (status, {"redirect_url": url}))

    with app.app_context():
        order = db.session.get(Order, order_data["id"])
        order.payment.snap_redirect_url = None
        db.session.commit()
        with app.test_request_context("/customer/checkout"):
            with pytest.raises(ms.ErrorMidtrans) as error:
                ms.LayananMidtrans.buat_transaksi(order)
        assert error.value.kode == 502
        assert order.payment.snap_redirect_url is None


def test_ambil_status_membedakan_transaksi_hilang_gagal_dan_berhasil(app, monkeypatch):
    with app.app_context():
        app.config["MIDTRANS_SERVER_KEY"] = KUNCI_UJI
        monkeypatch.setattr(ms, "_http", lambda *_args: (404, {"status_code": "404"}))
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.ambil_status("AA-404")
        assert error.value.kode == 404

        monkeypatch.setattr(ms, "_http", lambda *_args: (200, {"status_code": "404"}))
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.ambil_status("AA-404")
        assert error.value.kode == 404

        monkeypatch.setattr(ms, "_http", lambda *_args: (503, {}))
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.ambil_status("AA-503")
        assert error.value.kode == 502

        response = {"status_code": "200", "transaction_status": "pending"}
        monkeypatch.setattr(ms, "_http", lambda *_args: (200, response))
        assert ms.LayananMidtrans.ambil_status("AA-PENDING") == response


@pytest.mark.parametrize(
    ("override", "kode"),
    [
        ({"gross_amount": "invalid"}, 400),
        ({"gross_amount": "1.00"}, 400),
        ({"transaction_status": "unknown_gateway_state"}, 400),
    ],
)
def test_callback_status_resmi_menolak_nominal_dan_status_yang_tidak_valid(
    app, client, midtrans_ready, override, kode
):
    order_data = _order(client)
    data = _status_data(order_data)
    data.update(override)

    with app.app_context():
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.terapkan(data)
        assert error.value.kode == kode
        order = db.session.get(Order, order_data["id"])
        assert order.status == "Menunggu pembayaran"
        assert order.payment.status == "Menunggu pembayaran"


def test_capture_tanpa_fraud_accept_ditahan_dan_tidak_dianggap_lunas(app, client, midtrans_ready):
    order_data = _order(client)
    data = _status_data(order_data, "capture")
    data.pop("fraud_status")

    with app.app_context():
        assert ms.LayananMidtrans.terapkan(data) == "perlu_penanganan"
        order = db.session.get(Order, order_data["id"])
        assert order.status == "Menunggu pembayaran"
        assert order.payment.status == "Menunggu pembayaran"
        assert order.payment.paid_at is None
        assert "belum diterima" in order.payment.review_note


@pytest.mark.parametrize("chargeback_status", ["chargeback", "partial_chargeback"])
def test_chargeback_setelah_settlement_ditandai_admin_tanpa_refund_atau_perubahan_stok(
    app, client, midtrans_ready, jsonl, chargeback_status
):
    order_data = _order(client)
    with app.app_context():
        order = db.session.get(Order, order_data["id"])
        stock_after_checkout = db.session.get(Product, 1).stock
        assert ms.LayananMidtrans.terapkan(_status_data(order_data)) == "lunas"
        assert order.payment.status == "Disetujui"
        assert order.status == "Diproses"

        chargeback = _status_data(order_data, chargeback_status)
        chargeback.update({
            "signature_key": "secret-signature-test-value",
            "server_key": "secret-server-key-test-value",
        })
        assert ms.LayananMidtrans.terapkan(chargeback) == "perlu_penanganan"
        db.session.expire_all()
        order = db.session.get(Order, order_data["id"])
        assert order.payment.status == "Disetujui"
        assert order.status == "Diproses"
        assert order.payment.gateway_status == chargeback_status
        assert chargeback_status.replace("_", " ") in order.payment.review_note
        assert "perlu peninjauan admin" in order.payment.review_note
        assert order.ditahan is True
        assert chargeback_status.replace("_", " ") in order.review_reason
        assert order.stock_returned is False
        assert db.session.get(Product, 1).stock == stock_after_checkout
        assert RefundRequest.query.filter_by(order_id=order.id).count() == 0

    event, = jsonl("payment.refund_chargeback_external")
    assert event["event_category"] == "payment"
    assert event["outcome"] == "flagged"
    assert event["severity"] == "high"
    assert event["actor_role"] == "gateway"
    assert event["target_id"] == str(order_data["id"])
    assert event["context"]["total"] == order_data["total"]
    assert event["context"]["order_number"] == order_data["orderNumber"]
    assert event["context"]["transaction_status"] == chargeback_status
    assert "secret-signature-test-value" not in json.dumps(event)
    assert "secret-server-key-test-value" not in json.dumps(event)
    assert "signature_key" not in json.dumps(event).lower()
    assert "server_key" not in json.dumps(event).lower()
    held_event, = jsonl("order.held_for_review")
    assert held_event["event_category"] == "commerce"
    assert held_event["context"]["trigger"] == "payment.refund_chargeback_external"

    # Pengulangan dan settlement lama tidak boleh menghapus tanda review atau menggandakan event.
    with app.app_context():
        assert ms.LayananMidtrans.terapkan(chargeback) == "perlu_penanganan"
        assert ms.LayananMidtrans.terapkan(_status_data(order_data)) == "perlu_penanganan"
        db.session.expire_all()
        order = db.session.get(Order, order_data["id"])
        assert order.payment.gateway_status == chargeback_status
        assert order.payment.status == "Disetujui"
        assert order.status == "Diproses"
        assert order.ditahan is True
        assert db.session.get(Product, 1).stock == stock_after_checkout
        assert AuditLog.query.filter_by(
            event_action="payment.refund_chargeback_external", target_id=str(order.id)
        ).count() == 1

    assert len(jsonl("payment.refund_chargeback_external")) == 1
    assert len(jsonl("payment.notification.duplicate")) == 2

    admin = app.test_client()
    login_admin(admin)
    response = admin.get("/admin/api/pembayaran")
    assert response.status_code == 200
    payment, = [row for row in response.get_json() if row["order_id"] == order_data["id"]]
    assert payment["gateway_status"] == chargeback_status
    assert "perlu peninjauan admin" in payment["catatan"]
    orders_response = admin.get("/admin/api/pesanan")
    assert orders_response.status_code == 200
    admin_order, = [row for row in orders_response.get_json() if row["id"] == order_data["id"]]
    assert admin_order["ditahan"] is True
    assert chargeback_status.replace("_", " ") in admin_order["alasanTahan"]
    blocked_shipment = admin.patch(
        f"/admin/api/pesanan/{order_data['id']}", json={"status": "Dikirim"}
    )
    assert blocked_shipment.status_code == 422


def test_pembayaran_pesanan_ditahan_melunasi_payment_tanpa_memproses_order(app, client, midtrans_ready):
    app.config["ORDER_REVIEW_THRESHOLD"] = 1_000_000
    order_data = _order(client)

    with app.app_context():
        order = db.session.get(Order, order_data["id"])
        assert order.ditahan is True
        assert ms.LayananMidtrans.terapkan(_status_data(order_data)) == "perlu_penanganan"
        assert order.status == "Menunggu pembayaran"
        assert order.payment.status == "Disetujui"
        assert order.payment.paid_at is not None
        assert "verifikasi admin" in order.payment.review_note
        assert order.certificate_delivery is None

        # Callback duplikat tetap mengakui pembayaran dan tidak membuat email delivery.
        assert ms.LayananMidtrans.terapkan(_status_data(order_data, "pending")) == "lunas"
        assert order.status == "Menunggu pembayaran"
        assert order.certificate_delivery is None


@pytest.mark.parametrize(
    ("review_required", "expected_repeat"),
    [(False, "lunas"), (True, "perlu_penanganan")],
)
def test_settlement_ulang_setelah_pesanan_dibatalkan_tidak_mengubah_stok_atau_status(
    app, client, midtrans_ready, review_required, expected_repeat
):
    order_data = _order(client)
    with app.app_context():
        order = db.session.get(Order, order_data["id"])
        order.review_required = review_required
        awal = db.session.get(Product, 1).stock

        expired = _status_data(order_data, "expire")
        assert ms.LayananMidtrans.terapkan(expired) == "dibatalkan"
        assert order.status == "Dibatalkan"
        assert order.payment.status == "Kedaluwarsa"
        assert db.session.get(Product, 1).stock == awal + 1

        settlement = _status_data(order_data)
        assert ms.LayananMidtrans.terapkan(settlement) == "perlu_penanganan"
        assert order.status == "Dibatalkan"
        assert order.payment.paid_at is not None

        assert ms.LayananMidtrans.terapkan(settlement) == expected_repeat
        assert order.status == "Dibatalkan"
        assert order.payment.status == "Kedaluwarsa"
        assert db.session.get(Product, 1).stock == awal + 1


def test_batalkan_di_midtrans_mencatat_gagal_gateway_tanpa_melempar_error(
    app, client, midtrans_ready, monkeypatch, caplog
):
    order_data = _order(client)

    def gateway_down(*_args, **_kwargs):
        raise ms.ErrorMidtrans("offline", 503)

    monkeypatch.setattr(ms, "_http", gateway_down)
    with app.app_context():
        order = db.session.get(Order, order_data["id"])
        ms.LayananMidtrans.batalkan_di_midtrans(order)
        assert order.status == "Menunggu pembayaran"
        assert "Pembatalan di Midtrans gagal" in caplog.text


def test_sinkron_menolak_konfigurasi_dan_metode_lain_dan_memetakan_status_404(
    app, client, midtrans_ready, monkeypatch
):
    order_data = _order(client)
    with app.app_context():
        order = db.session.get(Order, order_data["id"])
        app.config["MIDTRANS_SERVER_KEY"] = ""
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.sinkron(order)
        assert error.value.kode == 503

        app.config["MIDTRANS_SERVER_KEY"] = KUNCI_UJI
        order.payment_method = "Transfer Bank"
        with pytest.raises(ms.ErrorMidtrans) as error:
            ms.LayananMidtrans.sinkron(order)
        assert error.value.kode == 409
        order.payment_method = "Midtrans"

        calls = []
        monkeypatch.setattr(
            ms,
            "_http",
            lambda method, url, body=None: calls.append((method, url, body))
            or (404, {"status_code": "404"}),
        )
        assert ms.LayananMidtrans.sinkron(order) == "belum_dibuat"
        assert calls == [
            (
                "GET",
                f"https://api.sandbox.midtrans.com/v2/{order.order_number}/status",
                None,
            )
        ]
