"""Operations own a fresh session transaction and return detached response models."""
from datetime import UTC, datetime
from functools import wraps
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Business, Product, User, Utterance
from app.schemas.business import (
    BusinessCreate, BusinessResponse, OpeningCashConfirm, ProductCreate, ProductResponse,
    UtteranceCreate, UtteranceResponse,
)
from app.services.ledger import LedgerError


def transactional(operation):
    @wraps(operation)
    def execute(self, *args, **kwargs):
        try:
            with self.db.begin():
                return operation(self, *args, **kwargs)
        except IntegrityError as exc:
            if exc.orig.sqlstate == "23505":
                raise LedgerError(409, "duplicate", "Record already exists") from exc
            raise
    return execute


class BusinessService:
    def __init__(self, db: Session, owner_id: UUID):
        self.db = db
        self.owner_id = owner_id

    def _business(self, *, lock=False) -> Business:
        query = select(Business).where(Business.owner_id == self.owner_id).limit(2)
        rows = self.db.scalars(query.with_for_update() if lock else query).all()
        if not rows:
            raise LedgerError(404, "missing_business", "Business not found")
        if len(rows) > 1:
            raise LedgerError(409, "multiple_businesses", "Multiple businesses require selection")
        return rows[0]

    def _owned(self, model, business_id, row_id, *, lock=False):
        query = select(model).filter_by(business_id=business_id, id=row_id)
        row = self.db.scalar(query.with_for_update() if lock else query)
        if row is None:
            raise LedgerError(404, "not_found", "Resource not found")
        return row

    def _active(self, business_id):
        product = self.db.scalar(select(Product).filter_by(business_id=business_id, is_active=True))
        if product is None:
            raise LedgerError(404, "missing_product", "Active product not found")
        return product

    def _insert(self, row):
        self.db.add(row)
        self.db.flush()
        return row

    @transactional
    def create_business(self, body: BusinessCreate):
        owner = self.db.scalar(select(User.id).filter_by(id=self.owner_id).with_for_update())
        if owner is None:
            raise LedgerError(404, "missing_owner", "User not found")
        if self.db.scalar(select(Business.id).filter_by(owner_id=owner)):
            raise LedgerError(409, "business_exists", "Owner already has a business")
        row = self._insert(Business(owner_id=owner, name=body.name))
        return BusinessResponse.model_validate(row, from_attributes=True)

    @transactional
    def get_business(self):
        return BusinessResponse.model_validate(self._business(), from_attributes=True)

    @transactional
    def initialize_cash(self, body: OpeningCashConfirm):
        business = self._business(lock=True)
        if business.opening_cash is not None:
            raise LedgerError(409, "cash_initialized", "Opening cash has already been confirmed")
        business.opening_cash = body.opening_cash
        business.opening_cash_confirmed_at = datetime.now(UTC)
        business.opening_cash_confirmed_by = self.owner_id
        return BusinessResponse.model_validate(business, from_attributes=True)

    @transactional
    def register_product(self, body: ProductCreate):
        business = self._business(lock=True)
        if self.db.scalar(select(Product.id).filter_by(business_id=business.id, is_active=True)):
            raise LedgerError(409, "active_product", "An active product already exists")
        row = self._insert(Product(business_id=business.id, **body.model_dump()))
        return ProductResponse.model_validate(row, from_attributes=True)

    @transactional
    def get_product(self):
        return ProductResponse.model_validate(self._active(self._business().id), from_attributes=True)

    @transactional
    def list_products(self) -> list[ProductResponse]:
        business = self._business()
        products = self.db.scalars(
            select(Product).filter_by(business_id=business.id)
            .order_by(Product.is_active.desc(), Product.name, Product.id)
        )
        return [ProductResponse.model_validate(row, from_attributes=True) for row in products]

    @transactional
    def save_utterance(self, body: UtteranceCreate):
        business = self._business(lock=True)
        row = self._insert(Utterance(business_id=business.id, **body.model_dump()))
        return UtteranceResponse(id=row.id, created_at=row.created_at, business_id=business.id,
                                 draft_ids=[], **body.model_dump())
