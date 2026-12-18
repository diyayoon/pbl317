"""audit terstruktur dan pengiriman sertifikat

Revision ID: d6e4584a4f85
Revises: 20261105_0011
Create Date: 2026-11-25 20:28:55.275497
"""

from alembic import op
import sqlalchemy as sa


revision = "d6e4584a4f85"
down_revision = "20261105_0011"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "certificate_email_deliveries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("attachment_count", sa.Integer(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", name="uq_certificate_email_order"),
    )

    op.create_index(
        op.f("ix_certificate_email_deliveries_status"),
        "certificate_email_deliveries",
        ["status"],
        unique=False,
    )

    # Tambahkan kolom audit terstruktur.
    op.add_column(
        "audit_logs",
        sa.Column("event_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("event_category", sa.String(length=40), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("event_action", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("outcome", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("severity", sa.String(length=12), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("actor_role", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("request_id", sa.String(length=36), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("context_data", sa.JSON(), nullable=True),
    )

    # Isi nilai default untuk data audit yang sudah ada.
    # CAST AS JSON digunakan pada PostgreSQL.
    # SQLite menggunakan literal JSON '{}' agar tidak dikonversi
    # menjadi nilai numerik.
    bind = op.get_bind()

    if bind.dialect.name == "sqlite":
        empty_json = "'{}'"
    else:
        empty_json = "CAST('{}' AS JSON)"

    op.execute(
        sa.text(
            f"""
            UPDATE audit_logs
            SET
                event_category = COALESCE(
                    event_category,
                    'application'
                ),
                event_action = COALESCE(
                    event_action,
                    'application.legacy'
                ),
                outcome = COALESCE(
                    outcome,
                    'success'
                ),
                severity = COALESCE(
                    severity,
                    'info'
                ),
                context_data = COALESCE(
                    context_data,
                    {empty_json}
                )
            """
        )
    )

    # Setelah data lama terisi, terapkan NOT NULL.
    # Batch operation mendukung SQLite dan PostgreSQL.
    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.alter_column(
            "event_category",
            existing_type=sa.String(length=40),
            nullable=False,
        )
        batch_op.alter_column(
            "event_action",
            existing_type=sa.String(length=100),
            nullable=False,
        )
        batch_op.alter_column(
            "outcome",
            existing_type=sa.String(length=20),
            nullable=False,
        )
        batch_op.alter_column(
            "severity",
            existing_type=sa.String(length=12),
            nullable=False,
        )
        batch_op.alter_column(
            "context_data",
            existing_type=sa.JSON(),
            nullable=False,
        )

    # Buat index setelah kolom siap.
    op.create_index(
        op.f("ix_audit_logs_event_category"),
        "audit_logs",
        ["event_category"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_logs_event_id"),
        "audit_logs",
        ["event_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_audit_logs_outcome"),
        "audit_logs",
        ["outcome"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_logs_request_id"),
        "audit_logs",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_logs_severity"),
        "audit_logs",
        ["severity"],
        unique=False,
    )

    # Kolom sertifikat produk.
    op.add_column(
        "products",
        sa.Column("certificate_path", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "products",
        sa.Column(
            "certificate_original_filename",
            sa.String(length=255),
            nullable=True,
        ),
    )
    op.add_column(
        "products",
        sa.Column(
            "certificate_uploaded_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade():
    # Hapus kolom sertifikat produk.
    with op.batch_alter_table("products") as batch_op:
        batch_op.drop_column("certificate_uploaded_at")
        batch_op.drop_column("certificate_original_filename")
        batch_op.drop_column("certificate_path")

    # Hapus index audit.
    op.drop_index(
        op.f("ix_audit_logs_severity"),
        table_name="audit_logs",
    )
    op.drop_index(
        op.f("ix_audit_logs_request_id"),
        table_name="audit_logs",
    )
    op.drop_index(
        op.f("ix_audit_logs_outcome"),
        table_name="audit_logs",
    )
    op.drop_index(
        op.f("ix_audit_logs_event_id"),
        table_name="audit_logs",
    )
    op.drop_index(
        op.f("ix_audit_logs_event_category"),
        table_name="audit_logs",
    )

    # Hapus kolom audit terstruktur.
    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.drop_column("context_data")
        batch_op.drop_column("request_id")
        batch_op.drop_column("actor_role")
        batch_op.drop_column("severity")
        batch_op.drop_column("outcome")
        batch_op.drop_column("event_action")
        batch_op.drop_column("event_category")
        batch_op.drop_column("event_id")

    # Hapus tabel pengiriman sertifikat.
    op.drop_index(
        op.f("ix_certificate_email_deliveries_status"),
        table_name="certificate_email_deliveries",
    )
    op.drop_table("certificate_email_deliveries")
