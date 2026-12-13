from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class MappingRow:

    account_code: str
    account_name: str
    prefix: str
    element: str
    statement: str
    period_type: str
    sign: int
    parent_element: str

    @property
    def qname(self) -> str:
        return f"{self.prefix}:{self.element}"


@dataclass(frozen=True)
class TBRow:

    account_code: str
    account_name: str
    amount_current: int
    amount_prior: int | None


@dataclass(frozen=True)
class Period:

    label: str
    start: str
    end: str
    instant: str | None = None

    @property
    def instant_date(self) -> str:
        return self.instant or self.end


@dataclass(frozen=True)
class Fact:

    qname: str
    context_id: str
    unit_id: str | None
    value: int | str
    decimals: str | None = "0"


@dataclass(frozen=True)
class DimContext:

    id: str
    period_key: str
    period_type: str
    dims: tuple[tuple[str, str], ...]


@dataclass
class Entity:

    entity_name: str
    corp_code: str
    identifier_scheme: str
    currency: str
    schema_ref: str
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_config(cls, cfg: dict) -> "Entity":
        return cls(
            entity_name=cfg["entity_name"],
            corp_code=cfg["corp_code"],
            identifier_scheme=cfg["identifier_scheme"],
            currency=cfg["currency"],
            schema_ref=cfg.get("taxonomy", {}).get("schema_ref", ""),
            extra=cfg,
        )
