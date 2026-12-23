# app/utils/money.py

from decimal import Decimal, ROUND_HALF_UP

TWO = Decimal("0.01")

def money(v) -> Decimal:
    return Decimal(str(v)).quantize(TWO, rounding=ROUND_HALF_UP)

def money_str(v) -> str:
    return str(money(v))