#!/usr/bin/env python3
"""Idempotent seed of the Curated Baskets from `curated_baskets.json`.

Curated Baskets have no admin UI: the JSON file next to this module is their
source of truth. Each entry is reconciled **by slug** — created if missing,
otherwise its name, description, Style and members are brought in line with the
file — so it is safe to run on every container start:

    python -m asistrader.db.seed_baskets

The file is authoritative: a Curated Basket whose slug has left it is deleted,
together with its Vigor history (ADR 0006). Personal Baskets — including
earlier copies of Curated ones — are never touched.

Unknown member symbols get a bare `tickers` row without any network call;
their metadata and history arrive with the next market-data sync (every DB
ticker is in the radar universe).

Honors DATABASE_URL.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import NamedTuple

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from asistrader.models.basket_style import BasketStyle
from asistrader.models.db import Base, Basket, BasketKind, BasketMember, Ticker
from asistrader.services.vigor import history

SEED_FILE = Path(__file__).parent / "curated_baskets.json"

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://asistrader:asistrader@localhost:5432/asistrader",
)


def load_curated_baskets(path: Path = SEED_FILE) -> list[dict]:
    """The Curated Basket specs: {slug, name, description?, style?, members: [symbol]}.

    `style` is a BasketStyle value; a Basket without one (the country ones)
    has no Style.
    """
    return json.loads(path.read_text())["baskets"]


class SeedResult(NamedTuple):
    created: int  # Curated Baskets inserted because no row had that slug
    updated: int  # existing ones whose name, description, Style or members changed
    deleted: int  # Curated Baskets whose slug left the file


def _ensure_tickers(session: Session, symbols: set[str]) -> None:
    known = {s for (s,) in session.query(Ticker.symbol).filter(Ticker.symbol.in_(symbols))}
    session.add_all(Ticker(symbol=s) for s in sorted(symbols - known))


def seed_baskets(session: Session, specs: list[dict] | None = None) -> SeedResult:
    """Create missing Curated Baskets, reconcile existing ones by slug and
    delete the ones whose slug is not in `specs`, with their Vigor history."""
    if specs is None:
        specs = load_curated_baskets()
    _ensure_tickers(session, {s for spec in specs for s in spec["members"]})

    created = 0
    updated = 0
    for spec in specs:
        members = list(dict.fromkeys(spec["members"]))  # dedupe, keep order
        description = spec.get("description")
        style = BasketStyle(spec["style"]).value if spec.get("style") else None
        basket = session.query(Basket).filter_by(slug=spec["slug"]).first()
        if basket is None:
            session.add(
                Basket(
                    kind=BasketKind.CURATED.value,
                    owner_user_id=None,
                    slug=spec["slug"],
                    name=spec["name"],
                    description=description,
                    style=style,
                    members=[BasketMember(ticker=s) for s in members],
                )
            )
            created += 1
            continue

        changed = False
        if (basket.name, basket.description, basket.style) != (spec["name"], description, style):
            basket.name = spec["name"]
            basket.description = description
            basket.style = style
            changed = True
        current = {m.ticker for m in basket.members}
        wanted = set(members)
        if current != wanted:
            basket.members = [m for m in basket.members if m.ticker in wanted] + [
                BasketMember(ticker=s) for s in members if s not in current
            ]
            changed = True
        updated += changed

    deleted = _delete_removed(session, {spec["slug"] for spec in specs})

    if created or updated or deleted:
        session.commit()
    return SeedResult(created, updated, deleted)


def _delete_removed(session: Session, slugs: set[str]) -> int:
    gone = (
        session.query(Basket)
        .filter(Basket.kind == BasketKind.CURATED.value, Basket.slug.notin_(slugs))
        .all()
    )
    history.forget(session, [history.basket(b.id) for b in gone])
    for b in gone:
        session.delete(b)
    return len(gone)


def main() -> None:
    engine = create_engine(DATABASE_URL)
    Base.metadata.create_all(bind=engine)  # no-op when alembic already built the schema
    session = sessionmaker(bind=engine)()
    try:
        result = seed_baskets(session)
        total = len(load_curated_baskets())
        print(
            f"Curated Basket seed: {result.created} created, {result.updated} updated, "
            f"{total - result.created - result.updated} unchanged, {result.deleted} deleted."
        )
    finally:
        session.close()


if __name__ == "__main__":
    main()
