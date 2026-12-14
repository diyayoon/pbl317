import pytest

from app.services import midtrans_service as ms


def test_http_midtrans_menolak_url_non_https(app):
    with app.app_context():
        app.config["MIDTRANS_SERVER_KEY"] = "SB-Mid-server-UNIT-TEST-ONLY"
        with pytest.raises(ValueError):
            ms._http("GET", "http://evil.example/v2/x/status")