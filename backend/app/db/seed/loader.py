"""Idempotent seed data loader from demo.yaml."""

from __future__ import annotations

import argparse
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from argon2 import PasswordHasher
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings, get_settings
from app.core.crypto import FieldCipher
from app.core.logging import get_logger
from app.core.secrets import load_or_generate_secrets
from app.db.engine import create_db_engine, create_session_factory
from app.db.models import (
    AppUser,
    Business,
    Firm,
    FirmCounter,
    LedgerEntry,
    Party,
    Product,
    ProductPack,
    StockMovement,
    Transaction,
)
from app.domain.money import parse_rupees
from app.domain.units import GLOBAL_UNITS

log = get_logger(__name__)
_ph = PasswordHasher()


def _unit_factor(unit: str) -> int:
    udef = GLOBAL_UNITS.get(unit)
    return udef.factor_to_base if udef else 1


def seed_demo_data(db: Session, settings: Settings, cipher: FieldCipher) -> bool:
    """Load demo.yaml into the DB only when SEED_DEMO=true and no business exists.

    Returns:
        True if seed data was inserted, False if skipped.
    """
    if not settings.SEED_DEMO:
        return False

    existing = db.scalar(select(Business.id).limit(1))
    if existing is not None:
        return False

    yaml_path = Path(__file__).parent / "demo.yaml"
    data: dict[str, Any] = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    clock = Clock(settings.APP_TIMEZONE)
    now = clock.now_utc()

    biz = Business(id=uuid.uuid4(), name=data["business_name"])
    db.add(biz)
    db.flush()

    owner = AppUser(
        id=uuid.uuid4(),
        business_id=biz.id,
        username=settings.DEMO_USERNAME,
        password_hash=_ph.hash(settings.DEMO_PASSWORD),
        role="OWNER",
    )
    db.add(owner)

    firms_by_code: dict[str, Firm] = {}
    for f_data in data["firms"]:
        firm = Firm(
            id=uuid.uuid4(),
            business_id=biz.id,
            name=f_data["name"],
            short_code=f_data["short_code"],
            aliases=f_data.get("aliases", []),
        )
        db.add(firm)
        db.flush()
        db.add(FirmCounter(firm_id=firm.id, last_txn_no=0))
        firms_by_code[firm.short_code] = firm

    parties_by_key: dict[tuple[str, str | None], Party] = {}
    for p_data in data["parties"]:
        phone = p_data.get("phone") or ""
        party = Party(
            id=uuid.uuid4(),
            business_id=biz.id,
            name=p_data["name"],
            kind=p_data["kind"],
            aliases=p_data.get("aliases", []),
            locality=p_data.get("locality"),
            phone_enc=cipher.encrypt(phone) if phone else None,
            phone_last4=phone[-4:] if len(phone) >= 4 else None,
        )
        db.add(party)
        parties_by_key[(p_data["name"], p_data.get("locality"))] = party

    db.flush()

    for ob in data.get("opening_balances", []):
        firm = firms_by_code[ob["firm"]]
        party = parties_by_key[(ob["party"], ob.get("locality"))]
        raw_dec = Decimal(str(ob["balance_rupees"]))
        sign = -1 if raw_dec < 0 else 1
        paise = sign * parse_rupees(abs(raw_dec))
        counter = db.get(FirmCounter, firm.id)
        assert counter is not None
        counter.last_txn_no += 1
        txn_no = f"{firm.short_code}-OP-{counter.last_txn_no:04d}"
        txn = Transaction(
            id=uuid.uuid4(),
            business_id=biz.id,
            firm_id=firm.id,
            party_id=party.id,
            kind="OPENING",
            txn_no=txn_no,
            status="POSTED",
            total_paise=abs(paise),
            idempotency_key=f"seed:opening:{firm.short_code}:{party.id}",
            confirmed_at=now,
            created_by_user=owner.id,
        )
        db.add(txn)
        db.flush()
        db.add(
            LedgerEntry(
                id=uuid.uuid4(),
                business_id=biz.id,
                firm_id=firm.id,
                party_id=party.id,
                transaction_id=txn.id,
                entry_type="OPENING",
                amount_signed=paise,
            )
        )

    for pr_data in data["products"]:
        prices = data.get("reference_prices", {}).get(pr_data["name"])
        prod = Product(
            id=uuid.uuid4(),
            business_id=biz.id,
            name=pr_data["name"],
            aliases=pr_data.get("aliases", []),
            category=pr_data.get("category"),
            dimension=pr_data["dimension"],
            display_unit=pr_data["display_unit"],
            is_loose=pr_data.get("is_loose", False),
            reorder_level_base=10 * _unit_factor(pr_data["display_unit"]),
            reference_purchase_paise=parse_rupees(prices["buy"]) if prices else None,
            reference_sale_paise=parse_rupees(prices["sell"]) if prices else None,
            reference_price_unit=pr_data["display_unit"] if prices else None,
            reference_price_source="DEMO" if prices else None,
        )
        db.add(prod)
        db.flush()
        for pk in pr_data.get("packs", []):
            db.add(
                ProductPack(
                    id=uuid.uuid4(),
                    product_id=prod.id,
                    pack_code=pk["pack_code"],
                    size_base=int(pk["qty"]) * _unit_factor(pk["unit"]),
                )
            )
        disp_factor = _unit_factor(pr_data["display_unit"])
        for fcode, qty in pr_data.get("opening_stock", {}).items():
            firm = firms_by_code[fcode]
            db.add(
                StockMovement(
                    id=uuid.uuid4(),
                    business_id=biz.id,
                    firm_id=firm.id,
                    product_id=prod.id,
                    qty_base_signed=int(qty) * disp_factor,
                    reason="OPENING",
                )
            )

    db.commit()
    log.info("seed.completed", firms=len(firms_by_code), parties=len(parties_by_key))
    return True


def add_demo_reference_prices(db: Session, settings: Settings) -> int:
    """Add missing sample prices to the existing demo business without changing transactions."""
    data: dict[str, Any] = yaml.safe_load(
        (Path(__file__).parent / "demo.yaml").read_text(encoding="utf-8")
    )
    businesses = db.scalars(
        select(Business).join(AppUser, AppUser.business_id == Business.id).where(
            Business.name == data["business_name"],
            AppUser.username == settings.DEMO_USERNAME,
            AppUser.role == "OWNER",
        )
    ).all()
    if len(businesses) != 1:
        raise ValueError("Expected exactly one matching demo business and owner.")
    business = businesses[0]
    firm_codes = set(db.scalars(select(Firm.short_code).where(Firm.business_id == business.id)))
    if not {firm["short_code"] for firm in data["firms"]}.issubset(firm_codes):
        raise ValueError("The demo firms do not match the seed data.")
    units = {product["name"]: product["display_unit"] for product in data["products"]}
    updated = 0
    for name, price in data.get("reference_prices", {}).items():
        matches = db.scalars(select(Product).where(
            Product.business_id == business.id, Product.name == name,
        )).all()
        if len(matches) != 1:
            continue
        product = matches[0]
        if product.display_unit != units.get(name) or any(
            value is not None for value in (
                product.reference_purchase_paise, product.reference_sale_paise,
                product.reference_price_unit, product.reference_price_source,
            )
        ):
            continue
        product.reference_purchase_paise = parse_rupees(price["buy"])
        product.reference_sale_paise = parse_rupees(price["sell"])
        product.reference_price_unit = product.display_unit
        product.reference_price_source = "DEMO"
        updated += 1
    db.commit()
    log.info("seed.reference_prices_added", products=updated)
    return updated


def main() -> None:
    """CLI entrypoint for seeding demo data."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--add-reference-prices", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    secrets = load_or_generate_secrets(settings.DATA_DIR)
    cipher = FieldCipher(secrets.field_encryption_key)
    engine = create_db_engine(settings.DATABASE_URL)
    factory = create_session_factory(engine)
    with factory() as db:
        if args.add_reference_prices:
            add_demo_reference_prices(db, settings)
        else:
            seed_demo_data(db, settings, cipher)
    engine.dispose()


if __name__ == "__main__":
    main()
