"""Hook for tax-authority invoice reporting (e.g. SRB / FBR POS integration).

TableTap does NOT integrate with any authority yet: that needs registration with the authority
and its API credentials/spec. This is only the place where it plugs in: every paid bill's
invoice is passed through `submit()` and the result is stored on the invoice
(`fiscal_status`, `fiscal_ref`). Implement `submit`, register it in FISCAL_PROVIDERS and set
FISCAL_PROVIDER=<key> in the environment."""
import logging
from dataclasses import dataclass
from typing import Protocol

from app.core.config import settings

log = logging.getLogger("tabletap.fiscal")


@dataclass
class FiscalResult:
    status: str            # not_configured | submitted | failed
    ref: str | None = None


class FiscalProvider(Protocol):
    async def submit(self, *, invoice_no: str, total: str, tax: str, issued_at: str) -> FiscalResult: ...


class NoFiscal:
    async def submit(self, *, invoice_no, total, tax, issued_at) -> FiscalResult:
        return FiscalResult(status="not_configured")


FISCAL_PROVIDERS: dict[str, FiscalProvider] = {"none": NoFiscal()}


def get_fiscal_provider() -> FiscalProvider:
    try:
        return FISCAL_PROVIDERS[settings.FISCAL_PROVIDER]
    except KeyError:
        raise RuntimeError(f"Unknown FISCAL_PROVIDER '{settings.FISCAL_PROVIDER}'")


async def submit_invoice(**kw) -> FiscalResult:
    """Never lets a reporting failure block the sale; the failure is stored and logged."""
    try:
        return await get_fiscal_provider().submit(**kw)
    except Exception:
        log.exception("fiscal submission failed for %s", kw.get("invoice_no"))
        return FiscalResult(status="failed")
