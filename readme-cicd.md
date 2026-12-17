# Albis Antique — CI/CD Pipeline

> **Dokumentasi diperbarui:** 16 Desember 2026<br>
> **Repository:** `diyayoon/pbl317`<br>
> **Status:** CI dan publikasi Docker image telah terintegrasi ke `main`. M10 JOB 4 (JUnit Artifact dan Job Summary) sedang disiapkan pada branch `feat/ci-test-artifacts`. Deployment otomatis ke staging/production masih menjadi tahap berikutnya.

Dokumen ini menjelaskan pipeline Continuous Integration dan tahapan Continuous Delivery/Deployment Albis Antique. Status setiap fitur dibedakan secara eksplisit agar dokumentasi tidak menyamakan publikasi image dengan deployment aplikasi.

---

## 1. Tujuan pipeline

Pipeline dirancang untuk memastikan perubahan kode Albis Antique melewati pemeriksaan kualitas, pengujian aplikasi dan PostgreSQL, build container, serta smoke test sebelum image dipublikasikan ke registry.

Tujuan utamanya:

1. Menjalankan quality gate secara konsisten di lokal dan GitHub Actions.
2. Menguji kompatibilitas pada beberapa versi Python.
3. Memastikan migrasi dan pengujian PostgreSQL memakai database sementara khusus CI, bukan database production.
4. Membangun image Web dan Nginx, menguji image tersebut, lalu menerbitkan image yang sama ke Docker Hub.
5. Menyimpan laporan pengujian dan ringkasan workflow agar hasil pipeline mudah ditelusuri.
6. Menyiapkan promosi image yang sudah diuji ke staging dan deployment production tanpa membangun ulang image.

### Prinsip keamanan dan operasional

- **Fail fast:** kegagalan pada job prasyarat menghentikan job yang bergantung padanya.
- **Build once, deploy many:** image yang telah diuji dipromosikan ke lingkungan berikutnya; image production tidak dibangun ulang dari source berbeda.
- **Production isolation:** CI hanya menggunakan database disposable/service container.
- **Secret management:** token registry dan kredensial aplikasi tidak ditulis langsung di source code atau Docker image.
- **Traceability:** image diberi tag commit SHA dan tag branch/rilis.
- **Controlled release:** perubahan kode diproses melalui branch, Pull Request, required checks, dan review.

---

## 2. Status implementasi

| Area | Status | Keterangan |
|---|---|---|
| Local CI | Selesai | Bash pipeline dengan wrapper PowerShell untuk Windows. |
| Python matrix | Selesai | Python 3.11, 3.13, 3.14, dan 3.15. |
| Lint dan Dockerfile lint | Selesai | ShellCheck, Python compile check, dan Hadolint. |
| Unit test dan dependency audit | Selesai | Pytest dan `pip-audit`. |
| PostgreSQL migration test | Selesai | PostgreSQL 16 disposable dengan safety guard. |
| PostgreSQL integration test | Selesai | Job terpisah dengan database `albis_test`. |
| Docker build dan smoke test | Selesai | Image Web dan Nginx dibangun dan diuji di runner. |
| Docker Hub publication | Selesai | Kedua image dipublikasikan ke private repository. |
| JUnit XML artifact | Dalam pengerjaan | Perubahan lokal pada `feat/ci-test-artifacts`, belum di-merge. |
| Job Summary | Dalam pengerjaan | Rekap hasil job dan laporan JUnit; belum di-merge. |
| Staging promotion | Belum diterapkan | Rencana M10 JOB 5; promosi image tanpa rebuild. |
| Production deployment | Belum diterapkan | Target integrasi deployment berikutnya. |
| Production approval dan rollback | Belum diterapkan | Akan dirancang sebagai bagian release/deployment control. |

**Penting:** publikasi image ke Docker Hub adalah hasil build yang siap dideploy. Itu belum berarti container production sudah diperbarui. Deployment otomatis baru dianggap selesai setelah workflow benar-benar menarik image dan memperbarui layanan pada server target, kemudian memverifikasi health check.

---

## 3. Arsitektur pipeline

### 3.1 CI dan publikasi image yang sudah aktif

```text
Developer
   |
   | push / Pull Request
   v
GitHub Actions
   |
   +----------------------+----------------------+----------------------+
   |                      |                      |
   v                      v                      v
lint-test             postgres-migration    postgres-test
Python matrix         PostgreSQL 16         PostgreSQL 16
lint                  disposable DB         integration tests
Hadolint              Alembic guard         TEST_DATABASE_URL
pytest + pip-audit
   |                      |                      |
   +----------------------+----------------------+
                          |
                          v
                        image
                 needs ketiga job di atas
                          |
                 Build Web + Nginx image
                          |
                    Smoke test /health
                          |
               Jika event adalah push saja
                          |
                 Login ke Docker Hub
                          |
                 Push image Web + Nginx
                          |
                          v
               Docker Hub private repository
                 chi404/albis-antique
```

Pada Pull Request, job `image` tetap melakukan build dan smoke test, tetapi langkah login dan push dilewati. Publikasi hanya dijalankan pada event `push` yang sesuai dengan trigger workflow.

### 3.2 Alur CD yang dituju

```text
Docker Hub — image berdasarkan commit SHA
                |
                v
       Promote ke staging
       tanpa build ulang
                |
                v
       Verifikasi staging
       health check / smoke test
                |
                v
       Persetujuan release
                |
                v
       Deploy production
       menggunakan image yang sama
                |
                v
       Health check + verifikasi
                |
          +-----+------+
          |            |
        sukses       gagal
          |            |
       selesai     rollback ke image
                   sebelumnya
```

Diagram kedua merupakan target arsitektur. Promosi staging, deployment production, approval, dan rollback belum dinyatakan aktif.

---

## 4. Workflow GitHub Actions

Workflow utama berada di:

```text
.github/workflows/albis-ci.yml
```

### 4.1 Trigger

Konfigurasi saat ini mencakup:

- `push` ke branch `main`.
- `push` tag versi dengan pola `v*`.
- `pull_request` yang menargetkan `main`.
- `workflow_dispatch` untuk menjalankan workflow secara manual.
- `paths-ignore` untuk perubahan dokumentasi Markdown dan direktori `docs/` pada trigger `push`.
- `concurrency` untuk mengelompokkan run berdasarkan ref dan membatalkan run sebelumnya yang masih berjalan pada ref yang sama.

Perlu diperhatikan bahwa `paths-ignore` dikonfigurasi pada trigger `push`; trigger Pull Request tetap berjalan sesuai konfigurasi saat ini.

### 4.2 Job `lint-test`

Job ini menggunakan matrix:

```yaml
python-version: ["3.11", "3.13", "3.14", "3.15"]
```

Urutan pemeriksaan:

```text
lint → dockerfile-lint → test
```

| Pemeriksaan | Tujuan |
|---|---|
| ShellCheck | Memeriksa skrip shell. |
| Python compile check | Memastikan file Python dapat dikompilasi tanpa syntax error. |
| Hadolint | Memeriksa `Dockerfile` aplikasi dan `nginx/Dockerfile`. |
| pip-audit | Memeriksa dependency Python terhadap advisory kerentanan yang diketahui. |
| pytest | Menjalankan unit test aplikasi. |

Empat kombinasi Python berjalan secara paralel. Perbedaan versi Python membantu menemukan masalah kompatibilitas lebih awal.

### 4.3 Job `postgres-migration`

Job ini memvalidasi migrasi database menggunakan PostgreSQL 16 service container dan interpreter Python 3.15.

Konfigurasi database CI:

| Parameter | Nilai CI |
|---|---|
| Database | `albis_ci` |
| Username | `ci` |
| Password | `ci` |
| Host | `127.0.0.1` |
| Port | `5432` |
| Driver URL | `postgresql+psycopg` |

Environment guard yang digunakan:

```text
MIGRATION_DATABASE_URL
CI_POSTGRES_DISPOSABLE=true
```

Sebelum menjalankan Alembic, script memvalidasi URL agar hanya target disposable yang disetujui yang dapat digunakan. Alur pengujian meliputi pemeriksaan Alembic heads/current, upgrade, downgrade ke revision pengujian, lalu upgrade kembali.

**Larangan:** jangan isi `MIGRATION_DATABASE_URL` dengan alamat atau kredensial PostgreSQL production. Guard ini merupakan perlindungan terhadap salah konfigurasi, bukan pengganti isolasi jaringan dan pengelolaan secret.

### 4.4 Job `postgres-test`

Job ini menjalankan test suite dengan PostgreSQL 16 service container terpisah.

Konfigurasi yang digunakan:

```text
POSTGRES_DB=albis_test
POSTGRES_USER=ci
POSTGRES_PASSWORD=ci
TEST_DATABASE_URL=postgresql+psycopg://ci:ci@127.0.0.1:5432/albis_test
```

Database ini hanya hidup dalam konteks job CI. Job ini tidak mengarah ke database production.

### 4.5 Job `image`

Job `image` menunggu ketiga job berikut berhasil:

```yaml
needs: [lint-test, postgres-migration, postgres-test]
```

Tahap yang dilakukan:

1. Checkout source code.
2. Build image `albis-web:<short-sha>` dari `Dockerfile` di root repository.
3. Build image `albis-nginx:<short-sha>` dari `nginx/Dockerfile` dengan build context `./nginx`.
4. Menjalankan kedua container untuk smoke test melalui Nginx.
5. Memeriksa endpoint `GET /health` dan memastikan respons menunjukkan status `ok`.
6. Pada event `push`, membuat tag registry, login menggunakan secret, lalu push image yang telah dibangun dan diuji.

Image dibedakan dengan prefix tag karena kedua image berada dalam satu repository Docker Hub.

---

## 5. Docker Hub registry

Repository image:

```text
docker.io/chi404/albis-antique
```

Visibility: **Private**.

GitHub Actions menggunakan konfigurasi repository-level:

| Jenis | Nama | Fungsi |
|---|---|---|
| Repository Variable | `DOCKERHUB_USERNAME` | Username Docker Hub. |
| Repository Secret | `DOCKERHUB_TOKEN` | Personal access token Docker Hub dengan izin yang diperlukan untuk push. |

Nilai token tidak boleh ditulis ke README, workflow, `.env` yang di-commit, atau log. Jangan membagikan token melalui chat atau screenshot.

### 5.1 Tag image

Untuk publikasi dari branch `main`, tag yang dihasilkan antara lain:

| Komponen | Tag contoh |
|---|---|
| Web | `web-main` |
| Web | `web-sha-f7353e3` |
| Nginx | `nginx-main` |
| Nginx | `nginx-sha-f7353e3` |

Tag SHA bersifat penanda versi commit yang dapat ditelusuri. Tag `main` adalah penunjuk branch yang dapat berubah ketika ada publikasi baru.

Untuk tag rilis semver seperti `v1.0.1`, metadata menghasilkan tag dengan pola `web-v1.0.1` dan `nginx-v1.0.1`.

### 5.2 Bukti publikasi yang sudah diperiksa

Pada 16 Desember 2026, run GitHub Actions akibat merge PR #54 berhasil pada seluruh job. Screenshot Docker Hub menunjukkan tag `web-main`, `web-sha-f7353e3`, `nginx-main`, dan `nginx-sha-f7353e3` pada repository `chi404/albis-antique`.

Hasil tersebut membuktikan publikasi kedua image berhasil. Hasil itu **tidak** membuktikan deployment production sudah berjalan.

---

## 6. Local CI pada Windows

Script pipeline:

```text
albis-ci.sh
albis-ci.ps1
```

Jalankan dari root repository menggunakan PowerShell:

```powershell
# Seluruh stage default: lint, dockerfile-lint, test, build, smoke
.\albis-ci.ps1

# Stage tertentu
.\albis-ci.ps1 lint
.\albis-ci.ps1 test
.\albis-ci.ps1 build
.\albis-ci.ps1 smoke

# Beberapa stage sekaligus
.\albis-ci.ps1 lint dockerfile-lint test
.\albis-ci.ps1 build smoke
```

Untuk pemeriksaan sintaks Bash di Windows melalui Git Bash:

```powershell
bash -n ./albis-ci.sh
```

Untuk pemeriksaan workflow:

```powershell
actionlint .\.github\workflows\albis-ci.yml
```

Untuk memeriksa whitespace diff:

```powershell
git diff --check
```

### 6.1 JUnit XML

Dalam implementasi lokal JOB 4, fungsi `test_unit()`:

1. Menghapus `laporan-test.xml` lama.
2. Menyiapkan virtual environment.
3. Memasang dependency development.
4. Menjalankan `pip-audit`.
5. Menjalankan pytest dengan `--junitxml=laporan-test.xml`.
6. Merapikan indentasi XML dengan `xml.etree.ElementTree.indent()`.
7. Mengembalikan status exit asli pytest agar kegagalan test tetap menggagalkan pipeline.

File `laporan-test.xml` ditambahkan ke `.gitignore` karena merupakan hasil generate, bukan source file.

Contoh pemeriksaan:

```powershell
.\albis-ci.ps1 test
Get-Content .\laporan-test.xml -TotalCount 10
```

Hasil lokal yang diperiksa pada 16 Desember 2026:

```text
201 passed, 2 skipped
0 failures
0 errors
```

Jumlah test keseluruhan adalah 203; dua test PostgreSQL dilewati pada eksekusi lokal tanpa `TEST_DATABASE_URL`. Job `postgres-test` di GitHub menjalankannya dengan PostgreSQL service container.

### 6.2 Upload artifact dan Job Summary — status pengerjaan

Perubahan JOB 4 pada branch `feat/ci-test-artifacts` mencakup:

- Upload laporan XML dari setiap matrix Python dengan `actions/upload-artifact@v7`.
- Nama artifact: `laporan-test-py3.11`, `laporan-test-py3.13`, `laporan-test-py3.14`, dan `laporan-test-py3.15`.
- `if: always()` agar upload tetap dicoba ketika test step gagal.
- `retention-days: 7`.
- Job `ringkasan` yang mengunduh laporan, menghitung total, passed, failed, errors, dan skipped, lalu menulis tabel ke `$GITHUB_STEP_SUMMARY`.

**Status dokumentasi saat ini:** perubahan tersebut telah diedit dan lolos pemeriksaan lokal `git diff --check`, `actionlint`, serta `bash -n`. PR JOB 4 belum dibuat/di-merge pada saat dokumentasi ini ditulis. Verifikasi upload artifact dan tampilan Summary pada GitHub Actions masih harus dilakukan setelah perubahan di-push.

---

## 7. GitHub Rulesets dan Pull Request

Required status checks yang digunakan untuk melindungi `main` meliputi:

- `lint-test (Python 3.11)`
- `lint-test (Python 3.13)`
- `lint-test (Python 3.14)`
- `lint-test (Python 3.15)`
- `postgres-migration`
- `postgres-test`
- `image`

Job `ringkasan` merupakan job pelaporan dan tidak ditetapkan sebagai required check pada perubahan JOB 4 saat ini.

Alur kontribusi:

```text
main
  |
  +-- buat feature branch
         |
         +-- edit dan validasi lokal
         +-- commit dan push
         +-- buat Pull Request ke main
         +-- tunggu required checks
         +-- review/approval sesuai ruleset
         +-- merge
```

Jangan menghapus required check inti hanya untuk membuat PR dapat di-merge. Ketika nama job diubah, required check pada Rulesets harus diperbarui agar sesuai nama check baru.

---

## 8. Batas keamanan production

Arsitektur production Albis Antique menggunakan server web/container dan database PostgreSQL yang dipisahkan. Pipeline CI tidak boleh menggunakan database production untuk unit test, integration test, migrasi, atau smoke test.

Aturan wajib:

1. Tidak memasukkan `.env`, database password, token Docker Hub, API key, atau private key ke Git.
2. Tidak mengirim secret production ke GitHub Actions pada tahap CI.
3. Tidak menjalankan migration test pada database production.
4. Tidak menganggap image yang berhasil di-push sebagai bukti aplikasi sudah ter-deploy.
5. Deployment ke production harus memakai image dengan tag/digest yang telah lolos pengujian.
6. Perubahan deployment harus memiliki health check dan prosedur pemulihan bila deployment gagal.

Smoke test CI saat ini memakai lingkungan container sementara dan database lokal/SQLite untuk memeriksa endpoint health. Ia tidak menguji koneksi ke database production dan bukan pengganti end-to-end test terhadap seluruh layanan.

---

## 9. Roadmap CD berikutnya

Tahapan berikutnya mengikuti tujuan M10 dan kebutuhan integrasi production:

### JOB 4 — Artifact dan Job Summary

- [x] Generate JUnit XML secara lokal.
- [x] Tambahkan `laporan-test.xml` ke `.gitignore`.
- [x] Rapikan format XML agar mudah dibaca.
- [x] Tambahkan konfigurasi upload artifact pada branch pengerjaan.
- [x] Tambahkan konfigurasi job `ringkasan` pada branch pengerjaan.
- [ ] Commit, push, dan buka PR.
- [ ] Verifikasi empat artifact tersedia pada GitHub Actions.
- [ ] Verifikasi tabel ringkasan muncul, termasuk saat ada job gagal.

### JOB 5 — Promotion dan deployment

- [ ] Membuat GitHub Environment `staging`.
- [ ] Mempromosikan image berdasarkan commit SHA ke tag staging tanpa rebuild.
- [ ] Membuktikan digest image hasil promosi sama dengan digest image asal.
- [ ] Menyiapkan versi rilis semver dan mendorong Git tag.
- [ ] Menghubungkan deployment staging ke server target.
- [ ] Menyiapkan deployment production dengan persetujuan yang sesuai kemampuan paket/repository GitHub.
- [ ] Menjalankan health check pasca-deployment.
- [ ] Menyiapkan rollback ke image versi sebelumnya.

Detail teknis deployment harus disesuaikan dengan mekanisme operasional server dan Portainer yang benar-benar dipakai. Jangan menambahkan kredensial production ke workflow sebelum desain secret, akses jaringan, dan cakupan deployment ditetapkan.

---

## 10. Troubleshooting

### `actionlint` gagal

Periksa indentasi YAML, nama job, step ID yang duplikat, dan expression GitHub Actions. Step ID harus unik dalam satu job.

### `git diff --check` menemukan trailing whitespace

Periksa spasi di akhir baris dan line ending file. Pertahankan newline akhir file dan konsistensi line ending, terutama pada file yang diedit lewat PowerShell.

### Artifact JUnit tidak ditemukan

Periksa apakah pytest benar-benar menghasilkan `laporan-test.xml`, apakah path upload sesuai root workspace, dan apakah nama artifact sesuai matrix Python. `if: always()` tidak dapat mengunggah file yang tidak pernah terbentuk.

### Login/push Docker Hub gagal

Pastikan repository `chi404/albis-antique` masih tersedia dan private, variable `DOCKERHUB_USERNAME` benar, secret `DOCKERHUB_TOKEN` valid, serta token memiliki izin push. Jangan menampilkan nilai token pada log.

### Smoke test gagal

Periksa status dan log kedua container. Pastikan image Web/Nginx menggunakan tag commit yang sama, jaringan container terbentuk, reverse proxy mengarah ke service Web, dan endpoint `/health` mengembalikan status sehat.

### Migration job gagal

Periksa readiness PostgreSQL service, nilai `MIGRATION_DATABASE_URL`, `CI_POSTGRES_DISPOSABLE`, dan pesan Alembic. Jangan mengatasi kegagalan dengan mengarahkan job ke database production.

---

## 11. Ringkasan

Per 16 Desember 2026, Albis Antique telah memiliki CI multi-Python, PostgreSQL migration dan test job terpisah, build serta smoke test image, dan publikasi image Web/Nginx ke private Docker Hub repository. Publikasi image dari merge ke `main` telah dibuktikan berhasil.

JOB 4 M10 sedang disiapkan untuk menyimpan laporan JUnit XML sebagai artifact dan menampilkan Job Summary. Tahap promosi staging dan deployment production belum aktif. Dengan demikian, status proyek saat ini adalah **CI + container image publication**, bukan full automatic production deployment.
