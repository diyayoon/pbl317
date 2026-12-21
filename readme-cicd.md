# Albis Antique — CI/CD Pipeline

> **Dokumentasi diperbarui:** 21 Desember 2026<br>
> **Repository:** `diyayoon/pbl317`<br>
> **Status:** CI, JUnit artifacts, Job Summary, publikasi Docker image, staging promotion, dan production delivery melalui Portainer telah diterapkan. Production menggunakan image rilis `v1.2.1`; deployment dipicu manual melalui Portainer Git Stack.

Dokumen ini menjelaskan pipeline Continuous Integration dan tahapan Continuous Delivery/Deployment Albis Antique. Status setiap fitur dibedakan secara eksplisit agar dokumentasi tidak menyamakan publikasi image dengan deployment aplikasi.

---

## 1. Tujuan pipeline

Pipeline dirancang untuk memastikan perubahan kode Albis Antique melewati pemeriksaan kualitas, pengujian aplikasi dan PostgreSQL, build container, serta smoke test sebelum image dipublikasikan ke registry.

Tujuan utamanya:

1. Menjalankan quality gate secara konsisten di lokal dan GitHub Actions.
2. Menguji kompatibilitas pada beberapa versi Python.
3. Memastikan migrasi dan pengujian PostgreSQL memakai database sementara khusus CI, bukan database production.
4. Membangun image Web dan Nginx, menguji image tersebut, lalu menerbitkan image yang sama ke Docker Hub.
5. Menyimpan laporan pengujian sebagai JUnit XML dan menampilkan ringkasan workflow.
6. Mempromosikan image yang sudah diuji ke staging tanpa rebuild.
7. Mengirim image rilis yang dipin dengan tag versi ke production melalui Portainer Git Stack, dengan pemicu deployment manual.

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
| JUnit XML artifact | Selesai | Empat artifact laporan tersedia dari matrix Python; isi XML diperiksa. |
| Job Summary | Selesai | Job `ringkasan` menampilkan hasil job dan ringkasan laporan test. |
| Staging promotion | Selesai | Job `promote-staging` mempromosikan image berdasarkan SHA tanpa rebuild dan membandingkan digest. |
| Rilis semver | Selesai | Git tag `v1.2.1` diterbitkan; tag image Web dan Nginx tersedia di Docker Hub. |
| Production deployment | Selesai — pemicu manual | Portainer Git Stack `pbl-ecommerce` menarik image rilis `v1.2.1` dan melakukan redeploy ke `WAF-DMZ`. |
| Production approval | Selesai melalui PR | Perubahan Compose production masuk melalui PR #58, required checks, dan approval reviewer. |
| Rollback | Belum diuji | Rencana pemulihan adalah mengembalikan pin image ke rilis sebelumnya lalu melakukan redeploy melalui Portainer. |

**Catatan status CD:** image production sudah dipublikasikan dan berhasil dideploy, tetapi deployment belum sepenuhnya otomatis dari GitHub Actions. Operator masih memicu **Pull and redeploy** pada Portainer. Karena itu statusnya adalah **CI + image publication + staging promotion + controlled/manual production delivery**, bukan automatic production deployment end-to-end.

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

### 3.2 Alur CD yang sudah diterapkan

```text
Merge Pull Request ke main
          |
          v
GitHub Actions: lint, test, migration test,
PostgreSQL test, build + smoke test image
          |
          v
Docker Hub private repository
chi404/albis-antique
          |
          +--> tag commit SHA / branch
          |
          +--> promote-staging (tanpa rebuild,
          |    verifikasi digest sumber dan target)
          |
          v
Git tag rilis v1.2.1
          |
          v
Image rilis:
  web-v1.2.1
  nginx-v1.2.1
          |
          v
PR perubahan pin image Compose production
(PR #58, review + required checks)
          |
          v
Portainer Git Stack: pbl-ecommerce
Repository: diyayoon/pbl317, branch main
Compose: docker_compose.portainer.yml
Target: WAF-DMZ
          |
          v
Operator menjalankan Pull and redeploy
          |
          v
Web + Nginx diperbarui, PostgreSQL tetap eksternal
          |
          v
Verifikasi status Healthy dan target tersinkron
```

Alur production menggunakan Git sebagai sumber konfigurasi dan Portainer sebagai deployment controller. Image dipin ke tag rilis, bukan `latest`, `web-main`, atau `nginx-main`. Deployment dipicu manual dari Portainer CE melalui **Pull and redeploy**; GitHub Actions tidak mengakses Portainer production secara langsung.

### 3.3 Development and Operations Lifecycle

DevOps pada Albis Antique tidak berhenti pada CI/CD. Lifecycle menghubungkan perencanaan dan pengembangan aplikasi dengan proses deployment, operasi, monitoring, dan feedback yang menjadi masukan untuk iterasi berikutnya.

```text
PLAN → CODE → BUILD → TEST → RELEASE → DEPLOY
  ↑                                           |
  |                                           v
FEEDBACK ← MONITOR ← OPERATE ←────────────────┘
```

| Tahap lifecycle | Penerapan pada Albis Antique | Tools / bukti |
|---|---|---|
| **Plan** | Menentukan kebutuhan fitur, bug, prioritas, dan pekerjaan keamanan. Hasilnya menjadi tugas yang dikerjakan tim. | GitHub Issues atau backlog dan diskusi tim. |
| **Code** | Developer membuat feature branch, mengubah aplikasi Flask/Nginx, menjalankan pemeriksaan lokal, lalu mengirim Pull Request. | Git, GitHub, VS Code, `albis-ci.ps1`, `albis-ci.sh`. |
| **Build** | Workflow membangun image Web dan Nginx dari source yang di-checkout. | GitHub Actions, Dockerfile, Docker Buildx. |
| **Test** | Menjalankan lint, unit test, dependency audit, PostgreSQL migration/integration test, dan smoke test `/health`. | Python matrix, ShellCheck, Hadolint, `pip-audit`, pytest, PostgreSQL 16 service container. |
| **Release** | Menandai versi source dengan Git tag dan menerbitkan image rilis ke registry privat. Image SHA dapat dipromosikan ke tag staging tanpa rebuild. | Git tag `v1.2.1`, GitHub Actions, Docker Hub `chi404/albis-antique`. |
| **Deploy** | Memperbarui stack production melalui konfigurasi Compose yang dikelola Git. Untuk deployment pertama, image Web/Nginx dipin ke rilis `v1.2.1`; operator menjalankan Pull and redeploy di Portainer. | Portainer CE, Git Stack `pbl-ecommerce`, environment `WAF-DMZ`, `docker_compose.portainer.yml`. |
| **Operate** | Menjaga container Web/Nginx, aplikasi Flask/Gunicorn, reverse proxy/WAF, dan PostgreSQL terpisah tetap berfungsi. Melakukan backup serta maintenance sesuai prosedur operasional. | Portainer, Docker, Ubuntu, BunkerWeb, Nginx, PostgreSQL. |
| **Monitor** | Memeriksa status dan health container, logs aplikasi/proxy/WAF, serta security events dari host/agent yang telah terhubung. | Portainer, Docker logs, BunkerWeb/WAF logs, Wazuh. |
| **Feedback** | Mengubah temuan bug, alert, atau masalah operasional menjadi issue/prioritas baru, lalu memulai iterasi Plan–Code berikutnya. | GitHub Issues/PR dan hasil analisis logs/alerts. |

#### Contoh alur perubahan fitur

1. Tim merencanakan fitur atau perbaikan berdasarkan kebutuhan dan temuan operasional.
2. Developer membuat feature branch, mengembangkan perubahan, dan melakukan validasi lokal.
3. Pull Request menjalankan quality gates GitHub Actions. Reviewer memeriksa perubahan sebelum merge ke `main`.
4. Setelah merge atau rilis, workflow membangun dan menguji image Web/Nginx, lalu memublikasikannya ke Docker Hub. Image yang telah diuji dipromosikan ke staging tanpa rebuild sesuai trigger workflow.
5. Untuk production, perubahan pin image dilakukan pada `docker_compose.portainer.yml` melalui Pull Request terpisah. Setelah merge, operator menggunakan **Pull and redeploy** pada Portainer.
6. Tim memeriksa status stack/container, health check, fungsi aplikasi, dan logs yang relevan.
7. Temuan selama operasi menjadi feedback dan pekerjaan baru pada backlog.

#### Status lifecycle saat ini

- **Sudah diterapkan:** alur planning/kontribusi melalui branch dan PR, CI otomatis, build dan publikasi image, JUnit artifacts dan Job Summary, staging image promotion, serta production delivery manual melalui Portainer.
- **Sudah tersedia sebagai fondasi operasi/monitoring:** Portainer untuk status dan logs container, BunkerWeb/WAF logs, serta Wazuh untuk security events dari agent/host yang terhubung. Cakupan dashboard, alert, dan prosedur respons tetap mengikuti integrasi yang benar-benar aktif.
- **Belum otomatis:** GitHub Actions belum memicu deployment production secara langsung. Operator masih menjalankan Pull and redeploy di Portainer setelah perubahan Compose di-merge.
- **Belum dibuktikan selesai:** rollback production belum diuji. Rencana rollback adalah mengembalikan pin image ke tag rilis sebelumnya melalui perubahan Compose yang direview, lalu redeploy dan verifikasi.
- **Catatan staging:** job promosi tag staging dan pemeriksaan digest sudah aktif. Hal ini tidak dengan sendirinya membuktikan adanya environment aplikasi staging terpisah yang sudah dideploy dan diuji end-to-end.

Lifecycle ini bersifat berulang. Monitoring dan operasi bukan tahap akhir yang terpisah dari development; hasilnya menjadi feedback untuk perencanaan dan pengembangan versi berikutnya.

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

### 5.1 Pola tag image

Untuk publikasi dari branch `main`, workflow menghasilkan tag yang dapat berubah mengikuti branch, misalnya:

| Komponen | Pola tag |
|---|---|
| Web | `web-main` |
| Web | `web-sha-<short-sha>` |
| Nginx | `nginx-main` |
| Nginx | `nginx-sha-<short-sha>` |

Tag SHA mengidentifikasi image berdasarkan commit. Tag `main` adalah penunjuk branch yang dapat berubah ketika ada publikasi baru.

Untuk Git tag rilis semver, pola tag registry adalah `web-v<version>` dan `nginx-v<version>`.

### 5.2 Rilis `v1.2.1`

Pada 18 Desember 2026, rilis `v1.2.1` telah dibuat dan dipush ke GitHub. Docker Hub private repository `chi404/albis-antique` memuat:

| Komponen | Image rilis |
|---|---|
| Web | `chi404/albis-antique:web-v1.2.1` |
| Nginx | `chi404/albis-antique:nginx-v1.2.1` |

Run GitHub Actions yang dipicu oleh tag rilis berhasil untuk job CI, PostgreSQL migration/test, image build-publication, dan ringkasan. Job `promote-staging` dilewati pada event tag sesuai trigger job tersebut; promosi staging dijalankan pada push ke branch `main`.

### 5.3 Credential registry

Repository Docker Hub bersifat **Private**. GitHub Actions menggunakan `DOCKERHUB_USERNAME` dan secret `DOCKERHUB_TOKEN` dengan izin push. Portainer memiliki registry entry bernama `dockerhub-chi404` dengan autentikasi yang berhasil diuji. Untuk Portainer, gunakan token terpisah dengan izin **Read Only**. Token tidak boleh ditulis di Compose, README, Git, atau screenshot.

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

### 6.2 Upload artifact dan Job Summary

JOB 4 sudah di-merge ke `main` melalui PR #56. Implementasinya mencakup:

- Upload laporan XML dari setiap matrix Python dengan `actions/upload-artifact@v7`.
- Nama artifact: `laporan-test-py3.11`, `laporan-test-py3.13`, `laporan-test-py3.14`, dan `laporan-test-py3.15`.
- `if: always()` agar upload tetap dicoba ketika test step gagal.
- `retention-days: 7`.
- Job `ringkasan` mengunduh laporan, menghitung total, passed, failed, errors, dan skipped, lalu menulis tabel ke `$GITHUB_STEP_SUMMARY`.

Verifikasi GitHub Actions menunjukkan empat artifact berhasil diunggah. Salah satu XML yang diperiksa berisi 203 test: 201 passed, 2 skipped, 0 failures, dan 0 errors. Job `ringkasan` juga tampil berhasil pada run pipeline.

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

Job `ringkasan` merupakan job pelaporan. Required checks inti mencakup matrix `lint-test`, `postgres-migration`, `postgres-test`, `image`, serta CodeQL sesuai ruleset repository. Job `promote-staging` berjalan pada push ke `main`; ia memang dilewati pada event Pull Request. PR perubahan konfigurasi production #58 juga memerlukan approval dari reviewer selain pusher terakhir.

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

## 8. Production deployment melalui Portainer

### 8.1 Arsitektur target

| Komponen | Konfigurasi |
|---|---|
| Deployment environment | `WAF-DMZ` |
| Stack | `pbl-ecommerce` |
| Git repository | `https://github.com/diyayoon/pbl317` |
| Branch | `main` |
| Compose path | `docker_compose.portainer.yml` |
| Docker Hub repository | `chi404/albis-antique` (Private) |
| Web image | `chi404/albis-antique:web-v1.2.1` |
| Nginx image | `chi404/albis-antique:nginx-v1.2.1` |
| Database | PostgreSQL eksternal, di luar stack Web/Nginx |

Portainer Server dan Agent telah diperbarui ke versi `2.45.5`. Stack dikelola dari Git dan target deployment-nya adalah environment `WAF-DMZ`.

### 8.2 Registry dan secret

Registry Docker Hub ditambahkan di Portainer dengan nama `dockerhub-chi404`. Pengujian koneksi menampilkan `Registry connection successful`. Credential Portainer sebaiknya menggunakan token Docker Hub terpisah dengan izin **Read Only**. Jangan menaruh token atau credential registry di file Compose maupun README.

GitHub Actions menggunakan secret `DOCKERHUB_TOKEN` untuk push image. Credential push GitHub dan credential pull Portainer dipisahkan berdasarkan fungsi dan least privilege.

### 8.3 Konfigurasi Compose production

File khusus Portainer adalah `docker_compose.portainer.yml`. File `docker-compose.yml` untuk development/local build tetap dipertahankan dan tidak digantikan oleh konfigurasi production.

Konfigurasi production yang diterapkan:

```yaml
services:
  web:
    image: chi404/albis-antique:web-v1.2.1
    pull_policy: always
    environment:
      APP_ENV: production
    volumes:
      - instance_data:/app/instance

  nginx:
    image: chi404/albis-antique:nginx-v1.2.1
    pull_policy: always
```

Snippet di atas hanya menunjukkan properti deployment utama; pengaturan environment, health check, security options, ports, dan networks lainnya tetap berada di file Compose lengkap.

Ketentuan yang dipertahankan:

- `instance_data:/app/instance` tetap digunakan agar data upload aplikasi persisten saat container diganti.
- Network `app_net` dan external network `bw-services` tetap digunakan.
- Nginx tetap bind ke `127.0.0.1:8081` pada host dan dilayani dari jalur BunkerWeb.
- PostgreSQL tidak ditambahkan ke stack ini dan tetap berada di server database terpisah.
- Service `migrate` memakai image Web yang sama dan profile `tools`; migrasi tidak berjalan otomatis hanya karena stack utama dideploy.
- `APP_ENV` untuk `web` dan `migrate` ditetapkan literal `production` agar nilai environment Portainer tidak mengubah mode aplikasi.
- `pull_policy: always` meminta Docker Compose menarik image yang dirujuk sebelum menjalankan service.

### 8.4 Prosedur deployment

1. Buat feature branch untuk perubahan `docker_compose.portainer.yml`.
2. Pin image Web dan Nginx ke tag rilis semver yang sudah diterbitkan.
3. Validasi Compose secara lokal menggunakan `docker compose -f .\docker_compose.portainer.yml config --quiet`. Untuk validasi, variabel wajib dapat diberi nilai dummy sementara; jangan menyimpan nilai dummy tersebut ke environment production.
4. Jalankan `git diff --check`, commit, push, lalu buat Pull Request ke `main`.
5. Tunggu required checks dan approval reviewer. Jangan bypass proteksi branch.
6. Setelah PR di-merge, buka Portainer → environment `WAF-DMZ` → Stacks → `pbl-ecommerce`.
7. Pastikan source Git mengarah ke repository `diyayoon/pbl317`, branch `main`, dan file `docker_compose.portainer.yml`.
8. Jalankan **Pull and redeploy** untuk menarik Compose terbaru dan image versi yang dipin.
9. Periksa status stack/container dan health check Web serta Nginx.

Deployment pertama dengan image `v1.2.1` telah dilakukan setelah PR #58 digabungkan. Portainer menampilkan stack `pbl-ecommerce` berstatus **Healthy**, target **1/1 synced**, source Git sehat, branch `main`, dan Compose path yang benar. Status ini adalah bukti sinkronisasi stack; pemeriksaan lanjutan pada halaman Containers tetap disarankan untuk mencocokkan image tag yang sedang berjalan.

### 8.5 Isolasi database dan keamanan

Arsitektur production Albis Antique menggunakan server Web/container dan PostgreSQL yang dipisahkan. Pipeline CI tidak boleh menggunakan database production untuk unit test, integration test, migrasi, atau smoke test.

Aturan wajib:

1. Tidak memasukkan `.env`, database password, token Docker Hub, API key, atau private key ke Git.
2. Tidak mengirim secret production ke GitHub Actions pada tahap CI.
3. Tidak menjalankan migration test pada database production.
4. Tidak menganggap image yang berhasil di-push sebagai bukti aplikasi sudah ter-deploy.
5. Production menggunakan tag versi yang eksplisit, bukan tag mutable `latest`.
6. Jangan menghapus volume `instance_data` atau stack/database eksternal saat melakukan pembaruan aplikasi.
7. Jalankan migrasi production secara terencana menggunakan service `migrate`/profile `tools` hanya bila release memerlukan perubahan skema dan setelah backup serta pengecekan koneksi.

Smoke test CI memakai lingkungan container sementara dan tidak menguji koneksi ke database production. Health check `/health` aplikasi tidak membuktikan seluruh alur bisnis atau koneksi database telah diuji end-to-end.

---

## 9. Status pekerjaan M10 dan tindak lanjut

### JOB 4 — Artifact dan Job Summary

- [x] Generate JUnit XML secara lokal.
- [x] Tambahkan `laporan-test.xml` ke `.gitignore`.
- [x] Rapikan format XML agar mudah dibaca.
- [x] Upload empat artifact JUnit dari matrix Python ke GitHub Actions.
- [x] Buat job `ringkasan` dan tampilkan hasil di GitHub Step Summary.
- [x] Verifikasi artifact dan ringkasan pada run GitHub Actions.
- [x] Merge PR #56 ke `main`.

### JOB 5 — Promotion, release, dan production delivery

- [x] Membuat GitHub Environment `staging`.
- [x] Mempromosikan image berdasarkan commit SHA ke tag staging tanpa rebuild.
- [x] Memverifikasi kesamaan digest image sumber dan target pada job promosi.
- [x] Membuat dan push Git tag rilis `v1.2.1`.
- [x] Memastikan tag Docker Hub `web-v1.2.1` dan `nginx-v1.2.1` tersedia.
- [x] Mengonfigurasi registry Docker Hub private di Portainer dengan autentikasi yang berhasil diuji.
- [x] Mengubah Compose production agar memakai image rilis, `pull_policy: always`, dan `APP_ENV: production`.
- [x] Merge PR #58 setelah required checks dan approval.
- [x] Menjalankan **Pull and redeploy** stack `pbl-ecommerce` di environment `WAF-DMZ`.
- [x] Memeriksa status stack Portainer: Healthy dan target 1/1 synced.
- [ ] Memeriksa kembali halaman Containers dan mencocokkan image aktif dengan tag `v1.2.1`.
- [ ] Menulis dan menguji prosedur rollback ke tag rilis sebelumnya.

**Batas implementasi saat ini:** pipeline GitHub Actions membangun, menguji, memublikasikan, dan mempromosikan image ke staging. Production deployment sudah berjalan melalui Portainer, tetapi pemicunya masih manual melalui UI Portainer, bukan job GitHub Actions otomatis. Deployment production berikutnya dilakukan dengan mengubah pin tag image melalui PR, kemudian Pull and redeploy di Portainer.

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

### Portainer gagal menarik private image

Periksa apakah registry `dockerhub-chi404` masih tersimpan, uji koneksi registry, dan pastikan stack menggunakan registry credential tersebut. Periksa juga ejaan repository serta tag image (`web-vX.Y.Z` atau `nginx-vX.Y.Z`). Jangan memasukkan token Docker Hub ke file Compose.

### Smoke test gagal

Periksa status dan log kedua container. Pastikan image Web/Nginx menggunakan tag commit yang sama, jaringan container terbentuk, reverse proxy mengarah ke service Web, dan endpoint `/health` mengembalikan status sehat.

### Migration job gagal

Periksa readiness PostgreSQL service, nilai `MIGRATION_DATABASE_URL`, `CI_POSTGRES_DISPOSABLE`, dan pesan Alembic. Jangan mengatasi kegagalan dengan mengarahkan job ke database production.

---

## 11. Ringkasan

Per 18 Desember 2026, Albis Antique telah menerapkan CI multi-Python, PostgreSQL migration dan integration test terpisah, Docker build + smoke test, publikasi image Web/Nginx ke private Docker Hub, JUnit XML artifact, Job Summary, promosi image staging tanpa rebuild, dan rilis semver `v1.2.1`.

Production delivery sudah berhasil dilakukan melalui Portainer CE Git Stack. Stack `pbl-ecommerce` pada environment `WAF-DMZ` menggunakan repository `diyayoon/pbl317`, branch `main`, dan file `docker_compose.portainer.yml`. Compose production mem-pin image ke `web-v1.2.1` dan `nginx-v1.2.1`, menggunakan `pull_policy: always`, dan mempertahankan volume upload serta database PostgreSQL eksternal. Setelah **Pull and redeploy**, Portainer menampilkan status stack **Healthy** dan target **1/1 synced**.

Status keseluruhan adalah **Development and Operations Lifecycle dengan CI + Docker image publication + staging promotion + controlled/manual production delivery**. Siklus Plan–Code–Build–Test–Release–Deploy–Operate–Monitor–Feedback telah didokumentasikan; deployment production belum otomatis dipicu oleh GitHub Actions. Pekerjaan lanjutan yang masih terbuka adalah verifikasi akhir image aktif di halaman Containers serta prosedur rollback yang terdokumentasi dan teruji.
