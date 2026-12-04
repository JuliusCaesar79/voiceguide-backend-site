"""prezzi del sito nuovo (lancio 2026-12)

Listino approvato da Stefano il 2026-12-03 (stesso del sito, app/lib/site-copy.ts):
  licenze singole 5/10/15/25/35/50/100 ospiti: 4,99 8,99 12,99 19,99 26,99 34,99 59,99
  5 Tour x 25/35/50 ospiti: 79,99 105,99 139,99
  Tour Operator 10 licenze x 25 ospiti: 159,99
  Scuole 5 licenze x 100 ospiti: 239,99

Per ogni prodotto: se esiste gia' una riga attiva, aggiorna il prezzo (e gli
ospiti per TO/Scuole); se non esiste, la crea. Le altre righe non si toccano.
Il checkout calcola l'importo da packages.price, quindi Stripe non cambia.

Revision ID: c7d1e4f2a9b3
Revises: b5e2a7c91d04
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c7d1e4f2a9b3"
down_revision: Union[str, Sequence[str], None] = "b5e2a7c91d04"
branch_labels = None
depends_on = None

# (package_type, num_licenses, max_guests, prezzo, nome)
LISTINO = [
    ("SINGLE", 1, 5, "4.99", "Licenza singola — 5 ospiti"),
    ("SINGLE", 1, 10, "8.99", "Licenza singola — 10 ospiti"),
    ("SINGLE", 1, 15, "12.99", "Licenza singola — 15 ospiti"),
    ("SINGLE", 1, 25, "19.99", "Licenza singola — 25 ospiti"),
    ("SINGLE", 1, 35, "26.99", "Licenza singola — 35 ospiti"),
    ("SINGLE", 1, 50, "34.99", "Licenza singola — 50 ospiti"),
    ("SINGLE", 1, 100, "59.99", "Licenza singola — 100 ospiti"),
    ("TO", 5, 25, "79.99", "5 Tour — 25 ospiti a licenza"),
    ("TO", 5, 35, "105.99", "5 Tour — 35 ospiti a licenza"),
    ("TO", 5, 50, "139.99", "5 Tour — 50 ospiti a licenza"),
    ("TO", 10, 25, "159.99", "Tour Operator — 10 licenze da 25 ospiti"),
    ("SCHOOL", 5, 100, "239.99", "Scuole — 5 licenze da 100 ospiti"),
]


T = "CAST(:t AS packagetype)"  # colonna Enum di Postgres (nome di default di SQLAlchemy)


def _t() -> str:
    return T if op.get_bind().dialect.name == "postgresql" else ":t"


def _match_sql(ptype: str, n: int) -> str:
    T = _t()
    # Singole e "5 Tour" si distinguono per ospiti; Tour Operator e Scuole
    # il checkout le cerca per numero di licenze.
    if ptype == "SINGLE" or (ptype == "TO" and n == 5):
        return f"package_type = {T} AND num_licenses = :n AND max_guests = :g AND is_active = true"
    return f"package_type = {T} AND num_licenses = :n AND is_active = true"


def upgrade() -> None:
    conn = op.get_bind()
    T = _t()
    for ptype, n, g, price, name in LISTINO:
        where = _match_sql(ptype, n)
        found = conn.execute(sa.text(f"SELECT count(*) FROM packages WHERE {where}"), {"t": ptype, "n": n, "g": g}).scalar()
        if found:
            conn.execute(
                sa.text(f"UPDATE packages SET price = :p, max_guests = :g WHERE {where}"),
                {"p": price, "t": ptype, "n": n, "g": g},
            )
        else:
            conn.execute(
                sa.text(
                    "INSERT INTO packages (name, description, package_type, num_licenses, max_guests, price, is_active) "
                    f"VALUES (:name, :name, {T}, :n, :g, :p, true)"
                ),
                {"name": name, "t": ptype, "n": n, "g": g, "p": price},
            )


def downgrade() -> None:
    # I prezzi precedenti non erano in nessuna migrazione: si ripristinano a mano.
    pass
