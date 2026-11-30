from cryptography.fernet import Fernet
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import FieldCipher
from app.db.base import Base
from app.db.models import Business, Product, Transaction
from app.db.seed.loader import add_demo_reference_prices, seed_demo_data


def test_demo_reference_prices_are_labeled_idempotent_and_not_transactions() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    settings = Settings(_env_file=None, SEED_DEMO=True)
    with Session(engine, autoflush=False) as db:
        assert seed_demo_data(db, settings, FieldCipher(Fernet.generate_key()))
        products = db.scalars(select(Product)).all()
        assert len(products) == 51
        assert all(
            product.reference_price_source == "DEMO"
            and product.reference_price_unit == product.display_unit
            and product.reference_purchase_paise is not None
            and product.reference_sale_paise is not None
            for product in products
        )
        assert db.scalar(select(func.count()).select_from(Transaction).where(
            Transaction.kind.in_(("SALE", "PURCHASE")),
        )) == 0

        chosen = products[0]
        chosen.reference_sale_paise = 12345
        missing = products[1]
        missing.reference_purchase_paise = None
        missing.reference_sale_paise = None
        missing.reference_price_unit = None
        missing.reference_price_source = None
        other = Business(name="Other")
        db.add(other)
        db.flush()
        unrelated = Product(
            business_id=other.id, name=missing.name, aliases=[], dimension=missing.dimension,
            display_unit=missing.display_unit,
        )
        db.add(unrelated)
        db.commit()
        assert add_demo_reference_prices(db, settings) == 1
        assert add_demo_reference_prices(db, settings) == 0
        assert chosen.reference_sale_paise == 12345
        assert missing.reference_price_source == "DEMO"
        assert unrelated.reference_sale_paise is None
