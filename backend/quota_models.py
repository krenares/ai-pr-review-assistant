"""Additive developer policies and permanently consumed monthly reservations."""
from datetime import datetime
from uuid import UUID
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from models import Base, uuid_column
from auth_models import utc_now

class DeveloperPolicy(Base):
    __tablename__ = 'developer_policies'
    __table_args__ = (CheckConstraint('monthly_reviews >= 0 AND monthly_usd >= 0 AND input_tokens >= 0 AND output_tokens >= 0', name='limits'),)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), primary_key=True)
    fetch_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    static_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default='false')
    providers: Mapped[str] = mapped_column(String(80), default='', server_default='')
    monthly_reviews: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    monthly_usd: Mapped[float] = mapped_column(Numeric(14,8), default=0, server_default='0')
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default='0')

class UsageReservation(Base):
    __tablename__ = 'usage_reservations'
    __table_args__ = (UniqueConstraint('user_id','request_key'), CheckConstraint("state IN ('uncertain','completed')",name='state'), CheckConstraint('hold_usd >= 0 AND input_bound > 0 AND output_cap > 0',name='bounds'),)
    id: Mapped[UUID] = uuid_column()
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id',ondelete='RESTRICT'),index=True)
    request_key: Mapped[str] = mapped_column(String(36))
    month: Mapped[str] = mapped_column(String(7),index=True)
    provider: Mapped[str] = mapped_column(String(10))
    model: Mapped[str] = mapped_column(String(100))
    payload_hash: Mapped[str] = mapped_column(String(64))
    hold_usd: Mapped[float] = mapped_column(Numeric(14,8))
    input_bound: Mapped[int] = mapped_column(Integer)
    output_cap: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(12),default='uncertain')
    pricing_json: Mapped[str] = mapped_column(String(2000))
    usage_json: Mapped[str | None] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=utc_now)
