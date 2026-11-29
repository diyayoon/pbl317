"""Penjaga integrasi Wazuh: setiap event_action aplikasi harus punya rule khusus, dan file sampel harus cocok."""
import json
import re
import xml.dom.minidom
from pathlib import Path

from app.utils.audit import _ACTIONS

WAZUH = Path(__file__).resolve().parent.parent / "wazuh"
EVENT_EKSPLISIT = {   # event_action yang diberikan eksplisit di kode (bukan lewat _ACTIONS)
    "certificate.email.failed": "certificate", "certificate.email.sent": "certificate",
    "certificate.email.skipped_no_certificate": "certificate", "certificate.email.retry_requested": "certificate",
    "payment.unauthorized_access": "payment", "payment.manual_approval.blocked": "payment",
}


def _rules():
    dom = xml.dom.minidom.parse(str(WAZUH / "albis_antique_rules.xml"))
    hasil = []
    for r in dom.getElementsByTagName("rule"):
        fields = {n.getAttribute("name"): n.firstChild.data for n in r.getElementsByTagName("field")}
        sid = [x.firstChild.data for x in r.getElementsByTagName("if_sid")]
        hasil.append((r.getAttribute("id"), int(r.getAttribute("level")), sid, fields, bool(r.getAttribute("frequency"))))
    return hasil


def _nilai(event, kunci):
    """Ambil nilai field, termasuk bersarang seperti context.total (decoder JSON Wazuh memakai titik)."""
    nilai = event
    for bagian in kunci.split("."):
        nilai = nilai.get(bagian, "") if isinstance(nilai, dict) else ""
    return str(nilai)


def _cocok(event):
    for rid, level, sid, fields, berfrekuensi in _rules():
        if sid == ["100500"] and not berfrekuensi and all(re.search(p, _nilai(event, k)) for k, p in fields.items()):
            return rid, level
    return None


def test_id_rule_unik():
    ids = [r[0] for r in _rules()]
    assert len(ids) == len(set(ids))


def test_semua_event_aplikasi_punya_rule_khusus_bukan_catch_all():
    events = {act: cat for cat, act, *_ in _ACTIONS.values()}
    events.update(EVENT_EKSPLISIT)
    events.pop("system.audit.selftest")                     # event uji sengaja masuk catch-all
    tanpa_rule = [a for a, c in events.items() if (_cocok({"app": "albis-antique", "event_action": a, "event_category": c}) or ("", 0))[0] in ("", "100590")]
    assert not tanpa_rule, f"Belum ada rule Wazuh khusus untuk: {tanpa_rule}"


def test_event_keamanan_bernilai_tinggi_dinilai_level_tinggi():
    for aksi in ("payment.refund_chargeback_external", "payment.signature_invalid", "payment.amount_mismatch"):
        rid, level = _cocok({"app": "albis-antique", "event_action": aksi, "event_category": "payment"})
        assert level >= 10, aksi


def test_file_sampel_valid_dan_memicu_rule_yang_diharapkan():
    brute = [json.loads(x) for x in (WAZUH / "sample-auth-bruteforce.jsonl").read_text().splitlines()]
    assert len(brute) >= 5 and all(_cocok(e)[0] == "100510" for e in brute)      # 100511 (korelasi) butuh >=5 kejadian
    assert len({e["source_ip"] for e in brute}) == 1
    anomali = [json.loads(x) for x in (WAZUH / "sample-payment-anomaly.jsonl").read_text().splitlines()]
    assert {_cocok(e)[0] for e in anomali} == {"100530", "100535"}
    assert all(set(e) >= {"timestamp", "app", "event_id", "event_action", "severity", "source_ip", "context"} for e in anomali)


def test_rule_nominal_tinggi_menyala_tepat_di_ambang_lima_juta():
    def uji(aksi, total, kategori="payment"):
        return _cocok({"app": "albis-antique", "event_action": aksi, "event_category": kategori, "context": {"total": total}})
    for total in (5000000, 5000001, 9999999, 12500000, 250000000):
        assert uji("payment.settled", total)[0] == "100550", total
        assert uji("order.created", total, "commerce")[0] == "100551", total
    for total in (4999999, 1000000, 150000, 999999):
        assert uji("payment.settled", total)[0] == "100516", total           # rule rutin, bukan alert nominal tinggi
        assert uji("order.created", total, "commerce")[0] == "100516", total
    assert uji("payment.settled", 6000000)[1] == 10 and uji("order.created", 6000000, "commerce")[1] == 8


def test_sampel_nominal_tinggi_memicu_rule_yang_diharapkan():
    events = [json.loads(x) for x in (WAZUH / "sample-high-value-payment.jsonl").read_text().splitlines()]
    hasil = [(e["event_action"], e["context"].get("total"), _cocok(e)[0]) for e in events]
    assert ("order.created", 6000000, "100551") in hasil and ("payment.settled", 6000000, "100550") in hasil
    assert ("order.created", 1250000, "100516") in hasil                      # di bawah Rp5 juta: aktivitas rutin
    assert all(e["event_kind"] == "activity" for e in events)
