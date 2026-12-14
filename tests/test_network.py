from app.utils.network import client_ip


def test_client_ip_tidak_percaya_x_real_ip_dari_klien(app):
    app.config["TRUSTED_PROXY_COUNT"] = 1

    with app.test_request_context(
        "/",
        headers={"X-Real-IP": "1.2.3.4"},
        environ_base={"REMOTE_ADDR": "10.0.0.9"},
    ):
        assert client_ip() == "10.0.0.9"
