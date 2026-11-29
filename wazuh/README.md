# Wazuh integration — Albis Antique Application Audit

Aplikasi menghasilkan satu JSON object per baris di:

```text
/app/instance/logs/albis_audit.jsonl
```

File berada di volume persisten `instance_data` yang juga dipakai untuk upload aplikasi. Event yang sama tetap dicatat ke tabel PostgreSQL `audit_logs` untuk halaman Admin → Audit Log.

## 1. Migrasi database

Backup database terlebih dahulu, lalu jalankan migrasi terbaru menggunakan role migration/owner:

```bash
python -m flask --app run db upgrade
```

Versi skema terbaru menambahkan `event_id`, `event_category`, `event_action`, `outcome`, `severity`, `actor_role`, `request_id`, dan `context_data` ke `audit_logs`. Kolom lama tetap dipertahankan.

## 2. Siapkan folder log di host Docker (jalur yang direkomendasikan)

Aplikasi berjalan sebagai uid `10001` di dalam container. Agar Wazuh Agent membaca log lewat path yang stabil (bukan path internal `/var/lib/docker/volumes/...`), pasang folder host sebagai bind mount:

```bash
sudo install -d -o 10001 -g 10001 -m 750 /var/log/albis-antique
docker compose -f docker-compose.yml -f docker-compose.wazuh.yml up -d
# Portainer: tambahkan baris volumes yang sama (lihat isi docker-compose.wazuh.yml) pada service web.
```

Folder lain dapat dipilih lewat `AUDIT_LOG_HOST_DIR` di `.env`. Wazuh Agent harus terpasang pada **host yang sama** dengan Docker (Manager boleh di VM SOC lain; Agent yang mengirim log ke Manager). Pada Docker Desktop (Windows/macOS) folder host tidak otomatis terlihat oleh Agent; gunakan Agent di dalam WSL/VM yang sama.

Tanpa override ini, log tetap berada di volume `instance_data`; path-nya dapat dicari dengan
`docker volume inspect <volume> --format '{{ .Mountpoint }}'` lalu tambahkan `/logs/albis_audit.jsonl`.

**Cek pertama (sebelum menyentuh Wazuh):** pastikan aplikasi benar-benar dapat menulis ke file:

```bash
docker compose exec web python -m flask --app run uji-audit
tail -n 1 /var/log/albis-antique/albis_audit.jsonl     # harus berisi event system.audit.selftest
```

Jika perintah gagal dengan pesan izin, ulangi `install -d -o 10001 ...` di atas. (Kegagalan menulis log hanya muncul di log aplikasi, tidak membuat website error, jadi cek ini penting.)

Retensi: salin `logrotate-albis-antique` ke `/etc/logrotate.d/albis-antique` (30 hari, terkompresi).

## 3. Konfigurasi Wazuh Agent

Merge isi `agent-localfile.conf` ke `/var/ossec/etc/ossec.conf` di host Docker (di dalam `<ossec_config>`, jangan menimpa seluruh file). Sesuaikan path bila tidak memakai bind mount di atas. Restart agent:

```bash
sudo systemctl restart wazuh-agent
sudo systemctl status wazuh-agent --no-pager
sudo tail -n 20 /var/ossec/logs/ossec.log | grep -i "albis_audit"   # harus ada baris "Analyzing file: ... albis_audit.jsonl"
```

## 4. Pasang custom rules pada Wazuh Manager

Salin atau merge isi `albis_antique_rules.xml` ke file custom rule manager, misalnya:

```text
/var/ossec/etc/rules/albis_antique_rules.xml
```

Jika memakai file terpisah, pastikan rule file terdaftar/terbaca oleh Wazuh Manager sesuai konfigurasi instalasi kalian. Jangan mengganti `local_rules.xml` yang sudah berisi rule milik tim. Rule ID 100500–100599 disediakan untuk Albis Antique; pastikan tidak bentrok dengan ID custom tim lain.

Validasi dan restart:

```bash
sudo /var/ossec/bin/wazuh-analysisd -t
sudo systemctl restart wazuh-manager
```

## 5. Uji penerimaan (ujung ke ujung)

Urutan paling cepat untuk membuktikan seluruh jalur bekerja:

1. `docker compose exec web python -m flask --app run uji-audit` lalu cek baris baru di file (langkah 2).
2. Di Wazuh Dashboard → Discover/Threat Hunting, cari `rule.id:100590` atau `data.event_action:system.audit.selftest`; event harus muncul dalam beberapa detik.
3. Di Manager, `wazuh-logtest` dengan file sampel (di bawah) untuk memastikan rule korelasi dan anomali pembayaran terpasang: sampel brute force harus memicu rule `100510` lalu `100511` (level 10), sampel pembayaran memicu `100530` dan `100535`.

Pengujian detail lainnya:

Buat aktivitas uji pada website, lalu pastikan baris JSON baru muncul di file. Contoh event anomali yang bisa diuji hanya di environment sandbox/test:

- Login gagal berulang dari satu IP.
- Callback Midtrans dengan signature tidak valid.
- Gross amount callback sandbox tidak cocok dengan total order.
- Customer mencoba membuka endpoint pembayaran untuk order milik customer lain.
- Admin membuat/mengubah/menghapus produk.
- Email sertifikat berhasil/gagal dikirim setelah pembayaran disetujui (rules 100537–100539).
- Admin mencoba menyetujui pembayaran Midtrans secara manual (harus diblokir dan memunculkan rule 100536).
- Refund/chargeback dari dashboard Midtrans sandbox pada pesanan yang sudah lunas (rule 100535, level 10; pengiriman pesanan diblokir).

Periksa `alerts.json`/Wazuh Dashboard setelah agent dan manager tersambung. Aktivitas rutin memakai level 3 agar melewati ambang default Wazuh (`log_alert_level=3`) dan terlihat di alerts; anomali pembayaran dan korelasi brute force memiliki level lebih tinggi. Jika konfigurasi Manager kalian mengubah ambang alert, sesuaikan level ini. Rule ini hanya diuji secara statis di repo (`tests/test_wazuh_rules.py`: semua 66 `event_action` punya rule khusus, XML valid, sampel cocok); pengujian dengan `wazuh-logtest` di Manager nyata tetap perlu kamu lakukan. Untuk menguji rule tanpa menunggu aktivitas aplikasi, jalankan di Manager setelah rule dipasang:

```bash
sudo /var/ossec/bin/wazuh-logtest < wazuh/sample-payment-anomaly.jsonl   # rule 100530, 100535
sudo /var/ossec/bin/wazuh-logtest < wazuh/sample-auth-bruteforce.jsonl
```

Jalankan dari folder repository yang juga tersedia pada Manager, atau salin file sampel ke Manager dan sesuaikan path-nya. Contoh file di folder ini adalah data sintetis, bukan event dari pengguna nyata.

## Event JSON utama

Setiap event minimal memuat `timestamp`, `app`, `event_id`, `request_id`, `event_category`, `event_action`, `severity`, `outcome`, `actor_id`, `actor_role`, `target_type`, `target_id`, `detail`, `source_ip`, dan `context`.

Tidak ada password, password hash, session token, cookie, Midtrans Server Key, atau signature mentah dalam event JSON. `event_id` yang sama tersedia di database dan JSONL untuk korelasi silang.

## Batasan operasional

- Halaman website adalah Application Audit Trail, bukan pengganti Wazuh Dashboard.
- JSONL ditulis setelah transaksi SQLAlchemy commit. Jika database commit gagal, event sukses tidak dikeluarkan ke JSONL.
- Backup dan retensi volume log perlu ditetapkan pada server. Pertimbangkan log rotation/retention agar volume tidak tumbuh tanpa batas.
- Untuk deployment non-Docker, set `AUDIT_LOG_FILE` ke lokasi yang dapat dibaca Wazuh Agent.

## Rule penahanan pesanan (anti-penipuan)
| Rule | Level | Arti |
|---|---|---|
| `100540` | 8 | Pesanan bernilai besar ditahan menunggu verifikasi admin (`order.held_for_review`). |
| `100541` | 9 | Admin membatalkan pesanan karena dugaan penipuan (`admin.order.cancelled_suspected_fraud`). |
| `100542` | 8 | Refund manual diperlukan; dana harus dikembalikan di luar Midtrans (`refund.manual_required`). |

Ambang penahanan diatur lewat `ORDER_REVIEW_THRESHOLD` di `.env`.

## Pembagian log: aktivitas vs sinyal keamanan
Setiap baris JSONL punya field `event_kind`:

| `event_kind` | Isi | Database / dashboard admin | JSONL / Wazuh |
|---|---|---|---|
| `activity` | Aktivitas penting: CRUD produk/kategori, status pesanan, verifikasi dan pembatalan penipuan, refund, login berhasil, ganti password, dst. | **Ya** (halaman Audit Log) | Ya |
| `security` | Sinyal serangan/penyalahgunaan: `auth.login.failed`, `auth.login.rate_limited`, `auth.access.denied`, `payment.signature_invalid`, `payment.amount_mismatch`, `file.upload.rejected`, dst. (daftar: `EVENT_KEAMANAN` di `app/utils/audit.py`) | **Tidak** (tidak disimpan di database) | **Ya** (ini tugas Wazuh dan WAF) |

Event `activity` yang mengubah data memuat `context.perubahan` berisi nilai sebelum dan sesudah, mis. `{"harga": {"dari": 1750000, "ke": 1900000}}`, sehingga bisa dipakai di rule Wazuh (`context.perubahan.harga.ke`).

## Rule nominal tinggi (>= Rp5.000.000)
Event `order.created`, `payment.settled`, dan `refund.*` membawa `context.total` (angka rupiah) dan `context.metode`.

| Rule | Level | Arti |
|---|---|---|
| `100550` | 10 | Pembayaran `payment.settled` dengan `context.total` >= 5.000.000. |
| `100551` | 8 | Pesanan `order.created` dengan `context.total` >= 5.000.000. |

Regex `^([5-9]\d{6}|\d{8,})$` berarti "7 digit mulai dari 5, atau 8 digit ke atas". Untuk mengganti ambang (mis. 10 juta) ubah regex di `albis_antique_rules.xml`; jaga agar tetap sinkron dengan `ORDER_REVIEW_THRESHOLD` di `.env` (penahanan di aplikasi). Uji dengan `wazuh-logtest < wazuh/sample-high-value-payment.jsonl` (harus memicu 100551 dan 100550, sedangkan pesanan Rp1,25 juta hanya 100516).
