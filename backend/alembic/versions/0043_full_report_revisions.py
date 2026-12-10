"""Add isolated immutable Full report revisions.

Revision ID: 0043_full_report_revisions
Revises: 0042_sandbox_qa_scan_grants
"""
from alembic import op
import sqlalchemy as sa

revision = "0043_full_report_revisions"
down_revision = "0042_sandbox_qa_scan_grants"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "full_report_revisions",
        sa.Column("revision_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(50), sa.ForeignKey("tenants.tenant_id"), nullable=False),
        sa.Column("company_id", sa.String(64), nullable=False),
        sa.Column("scan_id", sa.String(50), sa.ForeignKey("scans.scan_id"), nullable=False),
        sa.Column("scope_snapshot_id", sa.Integer(), sa.ForeignKey("assessment_scope_snapshots.id"), nullable=False),
        sa.Column("scope_version", sa.Integer(), nullable=False),
        sa.Column("calculation_version", sa.String(80), nullable=False),
        sa.Column("catalog_version", sa.String(80), nullable=False),
        sa.Column("catalog_sha256", sa.String(64), nullable=False),
        sa.Column("contract_version", sa.String(80), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("created_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(200), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.UniqueConstraint("tenant_id", "scan_id", "idempotency_key", name="uq_full_revision_request"),
        sa.CheckConstraint("scope_version > 0", name="ck_full_revision_scope_version"),
        sa.CheckConstraint("length(payload_sha256) = 64 AND length(catalog_sha256) = 64 AND length(request_fingerprint) = 64", name="ck_full_revision_hash_lengths"),
    )
    op.create_index("ix_full_report_revisions_tenant_id", "full_report_revisions", ["tenant_id"])
    op.create_index("ix_full_report_revisions_scan_id", "full_report_revisions", ["scan_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION full_revision_binding() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM scans s JOIN tenants t ON t.tenant_id=s.tenant_id
          JOIN assessment_scope_snapshots a ON a.scan_id=s.scan_id AND a.tenant_id=s.tenant_id
          WHERE s.scan_id=NEW.scan_id AND s.tenant_id=NEW.tenant_id
          AND s.bc_company_id=NEW.company_id AND t.bc_company_id=NEW.company_id
          AND a.id=NEW.scope_snapshot_id AND a.version=NEW.scope_version
          AND a.state='confirmed' AND a.confirmed_at_utc IS NOT NULL)
        THEN RAISE EXCEPTION 'full revision binding mismatch'; END IF; RETURN NEW; END $$""")
        op.execute("CREATE TRIGGER full_revision_binding BEFORE INSERT ON full_report_revisions FOR EACH ROW EXECUTE FUNCTION full_revision_binding()")
        op.execute("CREATE FUNCTION full_revision_immutable() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'full revision is immutable'; END $$")
        op.execute("CREATE TRIGGER full_revision_immutable BEFORE UPDATE OR DELETE ON full_report_revisions FOR EACH ROW EXECUTE FUNCTION full_revision_immutable()")


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM full_report_revisions LIMIT 1")).first():
        raise RuntimeError("Refusing to drop nonempty full report revisions")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER full_revision_immutable ON full_report_revisions")
        op.execute("DROP FUNCTION full_revision_immutable()")
        op.execute("DROP TRIGGER full_revision_binding ON full_report_revisions")
        op.execute("DROP FUNCTION full_revision_binding()")
    op.drop_table("full_report_revisions")
