"""Pure private transfer quotes. Amounts in cents, shares in basis points."""
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Buyer:
    key: str
    points: int
    discounted: bool
    # None represents an installment due at signing.
    due_dates: tuple[date | None, ...] = (None,)
    fixed_capital: int | None = None


@dataclass(frozen=True)
class Quote:
    capital: int
    discount: int
    installments: tuple[tuple[date | None, int], ...]

    @property
    def price(self):
        return self.capital - self.discount


def _split(amount, weights):
    """Largest remainder, stable tie break by key."""
    total = sum(weights.values())
    if not total:
        if amount:
            raise ValueError("Faltan beneficiarios del descuento")
        return {}
    parts = {k: divmod(amount * w, total) for k, w in weights.items()}
    result = {k: q for k, (q, _) in parts.items()}
    order = sorted(parts, key=lambda k: (-parts[k][1], k))
    for k in order[:amount - sum(result.values())]:
        result[k] += 1
    return result


def quote_transfer(points: int, capital: int, price: int, buyers: list[Buyer]) -> dict[str, Quote]:
    if any(type(n) is not int for n in (points, capital, price)) or not (
        0 < points <= 10000 and 0 < price and 0 < capital
    ):
        raise ValueError("Revisá el porcentaje, el capital y el precio de venta")
    weights = {b.key: b.points for b in buyers}
    if len(weights) != len(buyers) or any(
        not b.key.strip() or type(b.points) is not int or b.points <= 0
        or type(b.discounted) is not bool for b in buyers
    ) or sum(weights.values()) != points:
        raise ValueError("Revisá los compradores y la suma de participaciones")
    fixed = {b.key: b.fixed_capital for b in buyers if b.fixed_capital is not None}
    if any(type(v) is not int or v <= 0 for v in fixed.values()) or sum(fixed.values()) > capital:
        raise ValueError("Capital individual inválido")
    remaining = {k: w for k, w in weights.items() if k not in fixed}
    if not remaining and sum(fixed.values()) != capital:
        raise ValueError("El capital asignado no coincide con el total")
    capitals = fixed | _split(capital - sum(fixed.values()), remaining)
    discounts = _split(abs(capital - price), {b.key: b.points for b in buyers if b.discounted})
    result = {}
    for b in buyers:
        dates = b.due_dates
        if not dates or (dates != (None,) and (
            any(type(d) is not date for d in dates) or sorted(set(dates)) != list(dates)
        )):
            raise ValueError("Indicá la firma o vencimientos en orden creciente")
        discount = discounts.get(b.key, 0) * (1 if capital >= price else -1)
        net = capitals[b.key] - discount
        if net < len(dates):
            raise ValueError("El importe no alcanza para cubrir las cuotas")
        base, extra = divmod(net, len(dates))
        installments = tuple((d, base + int(i < extra)) for i, d in enumerate(dates))
        result[b.key] = Quote(capitals[b.key], discount, installments)
    return result
