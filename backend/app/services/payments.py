"""Payment providers. Day one only `manual` exists: staff takes cash (or a card-machine payment)
and records it. To add JazzCash / Easypaisa / a card gateway later:
  1. write a class with the same two methods,
  2. register it in PROVIDERS under a key,
  3. create a payment_methods row (kind='online', provider=<key>) from the admin API.
Nothing else in the API changes."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from app.core.errors import AppException
from app.models.billing import PaymentMethod


@dataclass
class ChargeResult:
    status: str                      # succeeded | pending | failed
    provider_ref: str | None = None
    redirect_url: str | None = None  # online providers: where to send the guest


class PaymentProvider(Protocol):
    async def charge(self, *, method: PaymentMethod, amount: Decimal, bill_id: int) -> ChargeResult: ...
    async def refund(self, *, method: PaymentMethod, amount: Decimal, provider_ref: str | None) -> None: ...


class ManualProvider:
    """Staff records money that was handed over in person."""
    async def charge(self, *, method, amount, bill_id) -> ChargeResult:
        return ChargeResult(status="succeeded")

    async def refund(self, *, method, amount, provider_ref) -> None:
        return None   # the cash is given back by hand


PROVIDERS: dict[str, PaymentProvider] = {"manual": ManualProvider()}


def get_provider(method: PaymentMethod) -> PaymentProvider:
    p = PROVIDERS.get(method.provider)
    if p is None:
        raise AppException(501, "PROVIDER_NOT_CONFIGURED",
                           f"Payment provider '{method.provider}' is not installed on this server",
                           {"method": method.code})
    return p
