"""partner level SENIOR (programma partner 2026-12)

Revision ID: b5e2a7c91d04
Revises: a6d4e1f08c32
"""
from typing import Sequence, Union

from alembic import op

revision: str = "b5e2a7c91d04"
down_revision: Union[str, Sequence[str], None] = "a6d4e1f08c32"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Solo aggiunta di un valore: non tocca i partner esistenti.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE partnertype ADD VALUE IF NOT EXISTS 'SENIOR'")


def downgrade() -> None:
    # Postgres non rimuove valori da un enum: nessuna azione.
    pass
