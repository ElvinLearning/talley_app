"""Validated decimal calculations and immutable estimate documents."""
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from fastapi import HTTPException

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class Line(StrictModel):
    description: str = Field(min_length=1, max_length=500)
    kind: Literal["labor", "material", "subcontractor"]
    quantity: Decimal = Field(gt=0, le=1000000, decimal_places=3, allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=30)
    unit_cost: Decimal = Field(ge=0, le=10000000, decimal_places=2, allow_inf_nan=False)

    quote_rate: Decimal | None = Field(default=None, ge=0, le=10000000, decimal_places=2, allow_inf_nan=False)
    remove_rate: Decimal = Field(default=Decimal("0"), ge=0, le=10000000, decimal_places=2, allow_inf_nan=False)
    line_tax: Decimal = Field(default=Decimal("0"), ge=0, le=10000000, decimal_places=2, allow_inf_nan=False)
    line_op: Decimal = Field(default=Decimal("0"), ge=0, le=10000000, decimal_places=2, allow_inf_nan=False)

class Section(StrictModel):
    name: str = Field(min_length=1, max_length=150)
    lines: list[Line] = Field(min_length=1, max_length=100)

class EstimateIn(StrictModel):
    version: int = Field(ge=1)
    estimate_format: Literal["legacy", "standard", "restoration", "trade"] = "legacy"
    markup_percent: Decimal = Field(ge=0, le=1000, decimal_places=2, allow_inf_nan=False)
    tax_percent: Decimal = Field(ge=0, le=100, decimal_places=2, allow_inf_nan=False)
    tax_basis: Literal["none", "materials", "all"]
    sections: list[Section] = Field(min_length=1, max_length=30)
    notes: str = Field(default="", max_length=5000)
    scope: str | None = Field(default=None, min_length=1, max_length=10000)

    @model_validator(mode="after")
    def format_pricing(self):
        lines = [l for s in self.sections for l in s.lines]
        if self.estimate_format in ("standard", "restoration"):
            if self.markup_percent:
                raise ValueError("Quoted customer rates already include pricing; global markup must be zero.")
            if any(l.quote_rate is None for l in lines):
                raise ValueError("Enter a quoted customer rate for every line.")
        elif any(l.quote_rate is not None for l in lines):
            raise ValueError("Quoted customer rates require standard or restoration format.")
        if self.estimate_format == "restoration":
            if self.markup_percent or self.tax_percent or self.tax_basis != "none":
                raise ValueError("Restoration uses explicit line tax and O&P; global markup and tax must be zero.")
        elif any(l.remove_rate or l.line_tax or l.line_op for s in self.sections for l in s.lines):
            raise ValueError("Restoration-only amounts cannot be used in another format.")
        return self

def rounded(value):
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))

def calculate(payload: EstimateIn):
    document = payload.model_dump(mode="json", exclude={"version", "scope"})
    cost = markup = taxable = explicit_tax = 0
    restoration = payload.estimate_format == "restoration"
    for section, source in zip(document["sections"], payload.sections):
        for line, original in zip(section["lines"], source.lines):
            line["cost_cents"] = rounded(original.quantity * original.unit_cost * 100)
            if payload.estimate_format in ("standard", "restoration"):
                quoted = rounded(original.quantity * (original.quote_rate + (original.remove_rate if restoration else 0)) * 100)
                line["price_cents"] = quoted + (rounded(original.line_op * 100) if restoration else 0)
                line["markup_cents"] = line["price_cents"] - line["cost_cents"]
            else:
                line["markup_cents"] = rounded(Decimal(line["cost_cents"]) * payload.markup_percent / 100)
                line["price_cents"] = line["cost_cents"] + line["markup_cents"]
            if restoration:
                line["tax_cents"] = rounded(original.line_tax * 100)
                explicit_tax += line["tax_cents"]
            cost += line["cost_cents"]
            markup += line["markup_cents"]
            if payload.tax_basis == "all" or (payload.tax_basis == "materials" and original.kind == "material"):
                taxable += line["price_cents"]
        section["price_cents"] = sum(line["price_cents"] for line in section["lines"])
    tax = explicit_tax if restoration else rounded(Decimal(taxable) * payload.tax_percent / 100)
    if cost + markup + tax > 1000000000000:
        raise HTTPException(422, "Estimate exceeds the supported $10 billion limit")
    document["totals"] = dict(cost_cents=cost, markup_cents=markup, subtotal_cents=cost+markup,
                              taxable_cents=taxable, tax_cents=tax, total_cents=cost+markup+tax)
    return document

def client_document(document):
    # Legacy estimates remain redacted. Detailed pricing is exposed only in the
    # two explicitly selected disclosure formats, never by default.
    fmt = document.get("estimate_format", "legacy")
    sections = []
    for section in document["sections"]:
        lines = []
        for line in section["lines"]:
            view = {k: line[k] for k in ("description", "quantity", "unit", "price_cents")}
            if fmt == "restoration":
                view.update(remove_rate=line["remove_rate"], replace_rate=line["quote_rate"],
                            op_cents=rounded(Decimal(line["line_op"]) * 100), tax_cents=line["tax_cents"],
                            total_cents=line["price_cents"]+line["tax_cents"])
            elif fmt == "standard":
                view["selling_rate_cents"] = rounded(Decimal(line["quote_rate"]) * 100)
            elif fmt == "trade":
                view["direct_cents"] = line["cost_cents"]
            lines.append(view)
        view = {"name": section["name"], "price_cents": section["price_cents"], "lines": lines}
        if fmt == "trade":
            view["direct_cents"] = sum(l["direct_cents"] for l in lines)
        if fmt == "restoration":
            view["total_cents"] = sum(l["total_cents"] for l in lines)
        sections.append(view)
    totals = {k: document["totals"][k] for k in ("subtotal_cents", "tax_cents", "total_cents")}
    if fmt == "trade":
        totals.update(direct_cents=document["totals"]["cost_cents"], op_cents=document["totals"]["markup_cents"])
    return {"job": document["job"], "notes": document["notes"], "estimate_format": fmt,
            "sections": sections, "totals": totals}
