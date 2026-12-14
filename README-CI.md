# Albis Antique — Continuous Integration (CI)

Dokumen ini menjelaskan pipeline **Continuous Integration (CI)** untuk project Albis Antique. Pipeline memeriksa kualitas kode, menjalankan pengujian, membangun Docker image secara lokal, lalu memverifikasi bahwa aplikasi dapat dijalankan.

> **Batas scope:** workflow ini hanya menjalankan CI. Pipeline tidak melakukan deploy, promote, push image ke registry, atau mengubah layanan production.

## Alur pipeline

Pipeline memiliki empat stage yang dijalankan berurutan:

```text
LINT → TEST → BUILD → SMOKE
```

Di GitHub Actions, stage dikelompokkan menjadi dua job:

```text
lint-test  →  build-smoke
  LINT           BUILD
  TEST           SMOKE
```

Job `build-smoke` baru berjalan setelah `lint-test` berhasil.

## Struktur file terkait

| File | Fungsi |
|---|---|
| `albis-ci.ps1` | Entry point untuk menjalankan pipeline dari PowerShell pada Windows. |
| `albis-ci.sh` | Implementasi pipeline yang dipakai bersama oleh eksekusi lokal dan GitHub Actions. |
| `.github/workflows/albis-ci.yml` | Workflow GitHub Actions untuk job `lint-test` dan `build-smoke`. |
| `Dockerfile` | Instruksi build image aplikasi web. |
| `nginx/Dockerfile` | Instruksi build image Nginx. |

## Persyaratan

### Menjalankan CI secara lokal di Windows

- Windows dengan PowerShell.
- Git for Windows yang menyediakan Git Bash.
- Python yang didukung project dan virtual environment `.venv`.
- ShellCheck untuk pemeriksaan file shell.
- Docker Desktop dengan Docker Engine dalam keadaan **running**.

Verifikasi Docker sebelum menjalankan stage BUILD atau SMOKE:

```powershell
docker --version
docker compose version
docker version
```

Perintah `docker version` harus menampilkan bagian **Client** dan **Server**. Jika hanya Client atau muncul kegagalan koneksi ke Docker API, jalankan Docker Desktop dan tunggu sampai Engine aktif.

## Menjalankan pipeline secara lokal

Jalankan perintah dari root repository (`D:\website\pbl317` pada lingkungan Windows yang digunakan):

```powershell
# Seluruh stage: lint → test → build → smoke
.\albis-ci.ps1

# Menjalankan satu stage saja
.\albis-ci.ps1 lint
.\albis-ci.ps1 test
.\albis-ci.ps1 build
.\albis-ci.ps1 smoke

# Menjalankan beberapa stage
.\albis-ci.ps1 lint test
.\albis-ci.ps1 build smoke
```

Pipeline berhenti ketika sebuah stage gagal (*fail fast*). Ringkasan akhir menampilkan status dan durasi masing-masing stage.

## Penjelasan setiap stage

### 1. LINT

- Menjalankan ShellCheck pada skrip shell yang ditentukan pipeline.
- Menjalankan Python `compileall` pada direktori `app`, `tests`, dan file `run.py`.
- Memastikan skrip dan modul Python dapat diproses tanpa kesalahan sintaks.

### 2. TEST

- Menyiapkan virtual environment Python `.venv`.
- Memperbarui tool instalasi `pip` dan `setuptools`.
- Memasang dependency dari `requirements-dev.txt` (yang mencakup dependency aplikasi dan tool pengujian).
- Menjalankan `pip-audit` untuk memeriksa kerentanan dependency Python.
- Menjalankan unit test dengan `pytest`.
- Jika `MIGRATION_DATABASE_URL` disediakan, menjalankan validasi migrasi PostgreSQL terhadap database tersebut.

Unit test menggunakan konfigurasi testing yang terisolasi. Pengujian migrasi PostgreSQL harus menggunakan database sementara khusus CI yang datanya boleh dibuat ulang, bukan database production.

### 3. BUILD

- Membangun Docker image aplikasi web secara lokal.
- Membangun Docker image Nginx secara lokal.
- Memberi tag image berdasarkan identitas commit CI.

Build hanya menghasilkan image lokal pada Docker Engine yang menjalankan pipeline. Image tidak dipush ke Docker Hub atau registry lain.

### 4. SMOKE

- Menjalankan hasil build untuk pengujian sementara.
- Mengirim HTTP GET ke endpoint health lokal `http://127.0.0.1:18080/health`.
- Memastikan aplikasi mengembalikan respons sehat, misalnya:

```json
{"status":"ok"}
```

Smoke test merupakan pemeriksaan dasar bahwa container dapat berjalan dan endpoint health merespons. Ini bukan pengganti pengujian fungsional atau pengujian keamanan menyeluruh.

## GitHub Actions

Workflow utama berada di `.github/workflows/albis-ci.yml`.

Trigger yang dikonfigurasi:

- `push` ke branch `main`.
- `pull_request` yang menargetkan branch `main`.

Job yang ditampilkan pada halaman Actions / Pull Request:

| Job | Stage | Ketergantungan |
|---|---|---|
| `lint-test` | LINT → TEST | Tidak bergantung pada job lain. |
| `build-smoke` | BUILD → SMOKE | Menunggu `lint-test` berhasil (`needs: lint-test`). |

Workflow menyiapkan PostgreSQL service sementara untuk validasi migrasi CI. Service tersebut berada di lingkungan runner GitHub Actions dan terpisah dari database production.

## Ketentuan keamanan dan batas production

1. **Jangan** mengisi `DATABASE_URL` atau `MIGRATION_DATABASE_URL` dengan alamat/kredensial PostgreSQL production.
2. Validasi migrasi harus diarahkan ke PostgreSQL sementara khusus CI. Perintah downgrade/upgrade migrasi dapat mengubah skema database target.
3. Jangan commit `.env`, password, token, private key, atau kredensial lain.
4. Jangan commit direktori `.venv/`, cache, atau file hasil sementara.
5. Pipeline ini tidak melakukan deployment, promotion, atau publikasi image.
6. Perubahan ke production tetap berada di luar scope CI ini dan memerlukan proses terpisah.

## Troubleshooting singkat

### Docker API tidak dapat diakses

Jika `docker version` menampilkan Client tetapi gagal menampilkan Server, buka Docker Desktop dan tunggu sampai Docker Engine berjalan. Setelah itu ulangi `docker version`.

### `pip-audit` menemukan kerentanan

Periksa package, versi terpasang, ID advisory, dan versi perbaikan yang direkomendasikan. Perbarui tool/dependency melalui konfigurasi atau script CI agar hasilnya konsisten di laptop dan GitHub Actions. Jangan melewati audit hanya untuk membuat job hijau.

### Module tidak ditemukan saat validasi migrasi

Pastikan perintah Flask memakai interpreter dari virtual environment pipeline (`$VENV_PYTHON`), bukan Python global runner.

### Health check gagal

Periksa output stage SMOKE dan log container sementara. Pastikan image berhasil dibangun dan aplikasi menyediakan endpoint `/health`.

## Ringkasan

Pipeline CI Albis Antique memvalidasi kode melalui **LINT**, **TEST**, **BUILD**, dan **SMOKE**. Keberhasilan seluruh stage menunjukkan bahwa kode lolos pemeriksaan sintaks, dependency dan unit test, image dapat dibangun, serta aplikasi dapat merespons health check dalam lingkungan pengujian. Keberhasilan CI tidak dengan sendirinya berarti aplikasi telah di-deploy ke production.
