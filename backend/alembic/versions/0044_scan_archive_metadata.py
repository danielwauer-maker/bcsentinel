"""Add presentation-only scan archive metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0044_scan_archive_metadata"
down_revision = "0043_full_report_revisions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("scans", sa.Column("archived_at_utc", sa.DateTime(timezone=True), nullable=True))
    op.add_column("scans", sa.Column("archived_by", sa.String(200), nullable=True))
    op.add_column("scans", sa.Column("archive_reason", sa.String(250), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM scans WHERE archived_at_utc IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Refusing to discard active scan archive metadata")
    op.drop_column("scans", "archive_reason")
    op.drop_column("scans", "archived_by")
    op.drop_column("scans", "archived_at_utc")
