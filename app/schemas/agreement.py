from datetime import date
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator
from app.services.transfer_quote import Buyer, quote_transfer

Money = Annotated[int, Field(strict=True, gt=0, le=999999999999999)]
Points = Annotated[int, Field(strict=True, gt=0, le=10000)]
Access = Literal["remove", "limited", "until_paid"]
Key = Annotated[str, Field(min_length=8, max_length=80)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Due(Input):
    kind: Literal["date", "signature", "open"] = "date"
    due: date | None = None
    amount: Money | None = None

    @model_validator(mode="after")
    def dated(self):
        if (self.kind == "date") != bool(self.due):
            raise ValueError("Revisá el vencimiento")
        return self


class Purchase(Input):
    uid: int | None = None
    email: EmailStr | None = None
    name: str = Field(default="", max_length=180)
    points: Points
    discounted: bool = True
    fixed_capital: Money | None = None
    manual_price: Money | None = None
    early: bool = False
    plan: list[Due] = Field(min_length=1, max_length=240)

    @property
    def key(self):
        return str(self.uid) if self.uid else str(self.email).lower()

    @model_validator(mode="after")
    def identity(self):
        if bool(self.uid) == bool(self.email) or (self.email and not self.name):
            raise ValueError("Elegí un socio o ingresá nombre y correo")
        return self


def schedule(plan, price):
    dates = [x.due for x in plan if x.due]
    if dates != sorted(set(dates)) or any(
        x.kind == "signature" and i or x.kind == "open" and i != len(plan) - 1
        for i, x in enumerate(plan)
    ):
        raise ValueError(
            "Ordená las cuotas por fecha. La firma va primero y el saldo sin plazo al final."
        )
    base, extra = divmod(price, len(plan))
    explicit = any(x.amount for x in plan)
    rows = [
        dict(
            kind=x.kind,
            due=x.due.isoformat() if x.due else None,
            amount=x.amount if explicit else base + int(i < extra),
        )
        for i, x in enumerate(plan)
    ]
    if any(not r["amount"] for r in rows) or sum(r["amount"] for r in rows) != price:
        raise ValueError(
            "Las cuotas deben sumar el precio individual o quedar todas en automático"
        )
    return rows


class Terms(Input):
    seller: int
    agreed: date
    signed: date | None = None
    effective: date
    reason: str = Field(min_length=3, max_length=1000)
    currency: Literal["ARS", "USD"]
    points: Points
    capital: Money
    price: Money
    access: Access = "until_paid"
    buyers: list[Purchase] = Field(min_length=1, max_length=100)

    def quote(self):
        manual = any(b.manual_price for b in self.buyers)
        if manual and sum(b.manual_price or 0 for b in self.buyers) != self.price:
            raise ValueError(
                "La suma de los precios individuales debe coincidir con el acuerdo"
            )
        parts = quote_transfer(
            self.points,
            self.capital,
            self.capital if manual else self.price,
            [
                Buyer(b.key, b.points, b.discounted, fixed_capital=b.fixed_capital)
                for b in self.buyers
            ],
        )
        result = []
        for b in self.buyers:
            part = parts[b.key]
            price = b.manual_price if manual else part.price
            if not price or (not b.discounted and price != part.capital):
                raise ValueError(
                    "Completá todos los precios y respetá las exclusiones de descuento"
                )
            result.append(
                dict(
                    points=b.points,
                    capital=part.capital,
                    discount=part.capital - price,
                    price=price,
                    plan=schedule(b.plan, price),
                )
            )
        return result


class Save(Input):
    request_key: Key
    terms: Terms
    draft_id: int | None = None
    version: int | None = None


class Action(Input):
    version: int
    action: Literal[
        "confirm",
        "cancel",
        "sign",
        "document",
        "access",
        "report",
        "approve",
        "reject",
        "reverse_payment",
        "reschedule",
        "reverse",
        "invite",
    ]
    uid: int | None = None
    payment: Key | None = None
    amount: Money | None = None
    currency: Literal["ARS", "USD"] | None = None
    rate: Money | None = None
    when: date | None = None
    access: Access | None = None
    reason: str = Field(default="", max_length=500)
    method: str = Field(default="", max_length=80)
    proof: str | None = Field(default=None, max_length=4200000)
    plan: list[Due] | None = Field(default=None, min_length=1, max_length=240)
    installment: int | None = Field(default=None, ge=0)
