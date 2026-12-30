#!/usr/bin/env bash
# ci.sh - satu sumber pipeline CI untuk lokal dan GitHub Actions.
# Pemakaian:
#   ./ci.sh                    # lint -> test -> build -> smoke
#   ./ci.sh lint test          # hanya lint dan test
#   ./ci.sh build smoke        # hanya build dan smoke
#
# CI Minggu 9: lint -> test -> build -> smoke.
# Tidak melakukan push image, deploy, atau promote.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

IMAGE_WEB="${IMAGE_WEB:-albis-web}"
IMAGE_NGINX="${IMAGE_NGINX:-albis-nginx}"
TAG="${TAG:-$(git rev-parse --short HEAD 2>/dev/null || echo dev)}"
HADOLINT_IMAGE="${HADOLINT_IMAGE:-hadolint/hadolint:v2.15.1}"
PORT_UJI="${PORT_UJI:-18080}"
MIGRATION_DOWN_REVISION="${MIGRATION_DOWN_REVISION:-20261124_0013}"

NAMA_WEB="albis-ci-web-$$"
NAMA_NGINX="albis-ci-nginx-$$"
NAMA_NETWORK="albis-ci-net-$$"

RINGKASAN=()
VENV_DIR="${VENV_DIR:-.venv}"
VENV_PYTHON=""
PIP_AUDIT_BIN=""
PYTHON_BIN=""
DEV_DEPENDENCIES_READY=false

cari_python() {
    if [[ -n "${PYTHON:-}" ]] && command -v "$PYTHON" >/dev/null 2>&1; then
        PYTHON_BIN="$PYTHON"
    elif command -v python >/dev/null 2>&1; then
        PYTHON_BIN="python"
    elif command -v python3 >/dev/null 2>&1; then
        PYTHON_BIN="python3"
    else
        echo "Python tidak ditemukan. Pasang Python lalu coba kembali." >&2
        return 1
    fi
}

siapkan_venv() {
    cari_python || return 1

    if [[ -x "$VENV_DIR/bin/python" ]]; then
        VENV_PYTHON="$VENV_DIR/bin/python"
        PIP_AUDIT_BIN="$VENV_DIR/bin/pip-audit"
    elif [[ -x "$VENV_DIR/Scripts/python.exe" ]]; then
        # Git Bash di Windows menggunakan Scripts/python.exe.
        VENV_PYTHON="$VENV_DIR/Scripts/python.exe"
        PIP_AUDIT_BIN="$VENV_DIR/Scripts/pip-audit.exe"
    else
        "$PYTHON_BIN" -m venv "$VENV_DIR" || return 1
        if [[ -x "$VENV_DIR/bin/python" ]]; then
            VENV_PYTHON="$VENV_DIR/bin/python"
            PIP_AUDIT_BIN="$VENV_DIR/bin/pip-audit"
        elif [[ -x "$VENV_DIR/Scripts/python.exe" ]]; then
            VENV_PYTHON="$VENV_DIR/Scripts/python.exe"
            PIP_AUDIT_BIN="$VENV_DIR/Scripts/pip-audit.exe"
        else
            echo "Gagal membuat virtual environment di $VENV_DIR." >&2
            return 1
        fi
    fi
}

siapkan_dependency_dev() {
    if [[ "$DEV_DEPENDENCIES_READY" == "true" ]]; then
        return 0
    fi

    siapkan_venv || return 1

    echo "Memperbarui pip dan setuptools..."
    "$VENV_PYTHON" -m pip install --upgrade pip setuptools || return 1

    echo "Memasang development dependencies..."
    "$VENV_PYTHON" -m pip install -r requirements-dev.txt || return 1

    DEV_DEPENDENCIES_READY=true
}

bersihkan() {
    docker rm -f "$NAMA_NGINX" "$NAMA_WEB" >/dev/null 2>&1 || true
    docker network rm "$NAMA_NETWORK" >/dev/null 2>&1 || true
}
trap bersihkan EXIT

laporan() {
    local baris nama status durasi
    local pertama=1

    # Generate JSON report.
    if ! {
        printf '[\n'

        for baris in "${RINGKASAN[@]}"; do
            IFS='|' read -r nama status durasi <<< "$baris"

            if (( pertama == 0 )); then
                printf ',\n'
            fi

            printf '  {"name":"%s","status":"%s","duration":%s}' \
                "$nama" "$status" "$durasi"

            pertama=0
        done

        printf '\n]\n'
    } > ci-report.json; then
        echo "Gagal membuat ci-report.json." >&2
        return 1
    fi

    # Ringkasan terminal.
    printf '\n===== RINGKASAN PIPELINE (%s:%s) =====\n' "$IMAGE_WEB" "$TAG"

    for baris in "${RINGKASAN[@]}"; do
        IFS='|' read -r nama status durasi <<< "$baris"
        printf '%s|%s|%ss\n' "$nama" "$status" "$durasi"
    done

    printf '==============================================\n'

    # Ringkasan GitHub Actions.
    if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
        {
            printf '## Albis Antique CI - %s:%s\n\n' "$IMAGE_WEB" "$TAG"
            printf '| Stage | Status | Durasi |\n|---|---:|---:|\n'

            for baris in "${RINGKASAN[@]}"; do
                IFS='|' read -r nama status durasi <<< "$baris"
                printf '| %s | %s | %ss |\n' "$nama" "$status" "$durasi"
            done

            printf '\n'
        } >> "$GITHUB_STEP_SUMMARY"
    fi
}

lint_code() {
    local -a shell_files=()
    local file

    echo "Memeriksa shell scripts dengan ShellCheck..."

    if ! command -v shellcheck >/dev/null 2>&1; then
        echo "ShellCheck tidak ditemukan." >&2
        return 1
    fi

    for file in ./*.sh hooks/*.sh; do
        [[ -f "$file" ]] && shell_files+=("$file")
    done

    if ((${#shell_files[@]} > 0)); then
        shellcheck "${shell_files[@]}" || return 1
    fi

    echo "Menyiapkan development dependencies..."

    siapkan_dependency_dev || return 1

    echo "Memeriksa sintaks Python..."
    "$VENV_PYTHON" -m compileall -q app tests run.py || return 1

    echo "Menjalankan Ruff..."
    "$VENV_PYTHON" -m ruff check app tests run.py || return 1

    echo "Menjalankan Bandit..."
    "$VENV_PYTHON" -m bandit -q -r app -ll || return 1

    echo "Lint berhasil."
}

lint_dockerfiles() {
    if ! docker info >/dev/null 2>&1; then
        echo "Docker Engine tidak aktif. Jalankan Docker Desktop." >&2
        return 1
    fi

    echo "Memeriksa Dockerfile aplikasi..."

    docker run --rm -i \
        --network none \
        "$HADOLINT_IMAGE" < Dockerfile || return 1

    echo "Memeriksa Dockerfile Nginx..."

    docker run --rm -i \
        --network none \
        "$HADOLINT_IMAGE" < nginx/Dockerfile || return 1

    echo "Semua Dockerfile lolos Hadolint."
}

test_unit() {
    # Hapus laporan lama agar tidak mengunggah hasil test sebelumnya.
    rm -f laporan-test.xml

    siapkan_dependency_dev || return 1

    echo "Menjalankan pip-audit..."
    "$PIP_AUDIT_BIN" --ignore-vuln CVE-2026-137940 || return 1

    echo "Menjalankan pytest dengan coverage gate 80%..."
    local status=0

    "$VENV_PYTHON" -m pytest -v \
        --cov=app \
        --cov-report=term-missing \
        --cov-fail-under=80 \
        --junitxml=laporan-test.xml || status=$?

    # Rapikan XML agar setiap testcase berada di baris tersendiri.
    if [[ -s laporan-test.xml ]]; then
        "$VENV_PYTHON" - <<'PY' || return 1
from pathlib import Path
import xml.etree.ElementTree as ET

laporan = Path("laporan-test.xml")
tree = ET.parse(laporan)

ET.indent(tree, space="  ")

tree.write(
    laporan,
    encoding="utf-8",
    xml_declaration=True
)
PY
    fi

    # Pertahankan status asli pytest, termasuk ketika test gagal.
    return "$status"
}

test_javascript() {
    siapkan_dependency_dev || return 1

    local node_bin
    node_bin="$(command -v node || command -v node.exe || true)"

    if [[ -z "$node_bin" ]]; then
        echo "ERROR: Node.js belum tersedia." >&2
        return 1
    fi

    if ! "$node_bin" -e "require('jsdom')" >/dev/null 2>&1; then
        echo "ERROR: jsdom belum terpasang." >&2
        return 1
    fi

    echo "Node.js: $("$node_bin" --version)"
    echo "Membuat fixture dengan SQLite in-memory..."
    TEST_DATABASE_URL=sqlite:// "$VENV_PYTHON" tests/js/buat_fixture.py || return 1

    echo "Menjalankan tes galeri admin..."
    "$node_bin" tests/js/uji_galeri_admin.js || return 1

    echo "Menjalankan tes katalog..."
    "$node_bin" tests/js/uji_katalog.js || return 1

    echo "Menjalankan tes verifikasi kode..."
    "$node_bin" tests/js/uji_verifikasi_kode.js || return 1
}

validasi_database_migrasi() {
    if [[ -z "${MIGRATION_DATABASE_URL:-}" ]]; then
        echo "ERROR: MIGRATION_DATABASE_URL belum diatur." >&2
        return 1
    fi

    if [[ "${CI_POSTGRES_DISPOSABLE:-}" != "true" ]]; then
        echo "ERROR: Migration test hanya boleh menggunakan disposable PostgreSQL." >&2
        return 1
    fi

    "$VENV_PYTHON" - <<'PY'
import os
import sys
from urllib.parse import unquote, urlsplit

url = os.environ.get("MIGRATION_DATABASE_URL", "")

try:
    parsed = urlsplit(url)
    port = parsed.port
except ValueError:
    print("ERROR: Format URL migration database tidak valid.", file=sys.stderr)
    sys.exit(1)

valid = (
    parsed.scheme == "postgresql+psycopg"
    and parsed.hostname == "127.0.0.1"
    and port == 5432
    and unquote(parsed.username or "") == "ci"
    and unquote(parsed.password or "") == "ci"
    and parsed.path == "/albis_ci"
    and not parsed.query
    and not parsed.fragment
)

if not valid:
    print(
        "ERROR: Target database ditolak. "
        "Hanya PostgreSQL disposable CI yang diizinkan.",
        file=sys.stderr,
    )
    sys.exit(1)

print("Target database tervalidasi sebagai PostgreSQL disposable CI.")
PY
}

migration_test() {
    siapkan_venv || return 1

    # Validasi dilakukan sebelum instalasi atau koneksi database.
    validasi_database_migrasi || return 1

    echo "Memasang dependency aplikasi untuk migration test..."
    "$VENV_PYTHON" -m pip install --upgrade pip setuptools || return 1
    "$VENV_PYTHON" -m pip install -r requirements.txt || return 1

    export APP_ENV=development
    export DATABASE_URL="$MIGRATION_DATABASE_URL"

    echo "Menjalankan validasi migrasi PostgreSQL..."

    "$VENV_PYTHON" -m flask --app run:app db heads || return 1
    "$VENV_PYTHON" -m flask --app run:app db upgrade || return 1
    "$VENV_PYTHON" -m flask --app run:app db current || return 1

    "$VENV_PYTHON" -m flask --app run:app db downgrade "$MIGRATION_DOWN_REVISION" || return 1

    "$VENV_PYTHON" -m flask --app run:app db upgrade || return 1
    "$VENV_PYTHON" -m flask --app run:app db current || return 1

    echo "PostgreSQL migration test berhasil."
}

build_image() {
    docker info >/dev/null 2>&1 || {
        echo "Docker Engine tidak aktif. Jalankan Docker Desktop terlebih dahulu." >&2
        return 1
    }

    # Tidak memakai --pull: CI tidak memaksa pembaruan base image.
    docker build -t "$IMAGE_WEB:$TAG" -f Dockerfile . || return 1
    docker build -t "$IMAGE_NGINX:$TAG" -f nginx/Dockerfile ./nginx || return 1

    echo "Image siap untuk smoke test:"
    echo "  $IMAGE_WEB:$TAG"
    echo "  $IMAGE_NGINX:$TAG"
}

smoke_test() {
    local url="http://127.0.0.1:${PORT_UJI}/health"
    local respons=""

    docker network create "$NAMA_NETWORK" >/dev/null || return 1

    # Smoke menggunakan SQLite lokal di container untuk boot aplikasi saja.
    # Endpoint /health memang tidak mengakses DB; tidak ada koneksi ke DB production.
    docker run -d \
        --name "$NAMA_WEB" \
        --network "$NAMA_NETWORK" \
        --network-alias web \
        -e APP_ENV=development \
        -e SECRET_KEY=ci-smoke-only-not-for-production \
        -e DATABASE_URL=sqlite:////tmp/albis-ci-smoke.db \
        -e APP_BASE_URL="http://localhost:${PORT_UJI}" \
        "$IMAGE_WEB:$TAG" >/dev/null || return 1

    docker run -d \
        --name "$NAMA_NGINX" \
        --network "$NAMA_NETWORK" \
        -p "127.0.0.1:${PORT_UJI}:80" \
        "$IMAGE_NGINX:$TAG" >/dev/null || return 1

    for _ in $(seq 1 30); do
        if respons="$(curl --silent --show-error --fail --max-time 5 "$url" 2>/dev/null)"; then
            if grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"' <<< "$respons"; then
                echo "Smoke test OK: GET $url"
                echo "Response: $respons"
                return 0
            fi
        fi
        sleep 1
    done

    echo "Smoke test gagal: $url tidak mengembalikan status ok." >&2
    echo "--- log Nginx ---" >&2
    docker logs "$NAMA_NGINX" 2>&1 | tail -n 30 >&2 || true
    echo "--- log Flask/Gunicorn ---" >&2
    docker logs "$NAMA_WEB" 2>&1 | tail -n 30 >&2 || true
    return 1
}

stage() {
    local nama="$1"
    local fungsi="$2"
    local mulai
    local durasi

    printf '\n==> [%s]\n' "$nama"
    mulai="$(date +%s)"

    # Stage dipanggil dalam kondisi if; setiap command di fungsi stage wajib
    # meneruskan kegagalan dengan '|| return 1' agar tidak terjadi false green.
    if "$fungsi"; then
        durasi=$(( $(date +%s) - mulai ))
        RINGKASAN+=("${nama}|LULUS|${durasi}")
        echo "[$nama] LULUS (${durasi}s)"
    else
        durasi=$(( $(date +%s) - mulai ))
        RINGKASAN+=("${nama}|GAGAL|${durasi}")
        echo "[$nama] GAGAL (${durasi}s)" >&2
        laporan
        echo "Pipeline BERHENTI di stage '$nama' (fail fast)." >&2
        return 1
    fi
}

if [[ $# -eq 0 ]]; then
    set -- lint dockerfile-lint test js-test build smoke
fi

for nama_stage in "$@"; do
    case "$nama_stage" in
        lint)   stage lint lint_code || exit 1 ;;
        dockerfile-lint) stage dockerfile-lint lint_dockerfiles || exit 1 ;;
        test)   stage test test_unit || exit 1 ;;
        js-test) stage js-test test_javascript || exit 1 ;;
        migration-test) stage migration-test migration_test || exit 1 ;;
        build)  stage build build_image || exit 1 ;;
        smoke)  stage smoke smoke_test || exit 1 ;;
        *)
            echo "Stage tidak dikenal: $nama_stage" >&2
            echo "Gunakan: lint, dockerfile-lint, test, js-test, migration-test, build, smoke" >&2
            exit 64
            ;;
    esac
done

laporan
echo "Pipeline LULUS."
