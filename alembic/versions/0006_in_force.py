"""statutes and regulations: documents.in_force, text_status, pending_amendments

in_force is NULL for every document that is not a statute or a regulation; lagasafn and
reglugerdir keep repealed acts with in_force = false instead of deleting them.
text_status ('unamended' | 'consolidated' | 'pending' | 'original') says how far the
stored text has its amendments worked in; pending_amendments lists the amending acts
that are not (["504/2025", …]). See docs/reglugerdir-aaetlun.md.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_DOC_COLS = [
    sa.Column("in_force", sa.Boolean(), nullable=True),
    sa.Column("text_status", sa.Text(), nullable=True),
    sa.Column("pending_amendments", JSONB(), nullable=True),
]


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    doc_cols = {c["name"] for c in insp.get_columns("documents")}
    for col in _DOC_COLS:
        if col.name not in doc_cols:
            op.add_column("documents", col)
    # Every law in lagasafn today is in force: sync pruned repealed ones until now.
    op.execute(
        "UPDATE documents SET in_force = true WHERE in_force IS NULL AND source_id IN "
        "(SELECT id FROM sources WHERE short_name LIKE 'lagasafn\\_%')"
    )
    op.create_index(
        "ix_doc_text_status", "documents", ["text_status"],
        postgresql_where=sa.text("text_status IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_doc_text_status", table_name="documents")
    for col in reversed(_DOC_COLS):
        op.drop_column("documents", col.name)
