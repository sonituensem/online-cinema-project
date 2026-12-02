from datetime import datetime

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cinema.models.base import ID, Base, utcnow
from cinema.models.commerce import PaymentStatus


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    status: Mapped[str] = mapped_column(String(16), default=PaymentStatus.SUCCESSFUL)
    amount_cents: Mapped[int] = mapped_column(ID)
    currency: Mapped[str] = mapped_column(String(3))
    external_payment_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    refund_requested_at: Mapped[datetime | None]
    external_refund_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    items: Mapped[list["PaymentItem"]] = relationship(cascade="all, delete-orphan", order_by="PaymentItem.id")


class PaymentItem(Base):
    __tablename__ = "payment_items"

    id: Mapped[int] = mapped_column(ID, primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"), index=True)
    order_item_id: Mapped[int] = mapped_column(ForeignKey("order_items.id"), unique=True)
    price_cents: Mapped[int] = mapped_column(ID)


class StripeEvent(Base):
    __tablename__ = "stripe_events"

    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    type: Mapped[str] = mapped_column(String(80))
    processed_at: Mapped[datetime] = mapped_column(default=utcnow)
