"""Sizing rules share the execution ledger's lock. Drafts cannot overwrite a live binding."""

import hashlib
import json
from decimal import ROUND_DOWN, Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .market import PRIMARY_SYMBOL


class Discipline(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    enabled: bool
    mode: Literal["fixed", "percent"]
    capital: str = Field(pattern=r"^[0-9]{1,14}(\.[0-9]{1,8})?$")
    parts: int = Field(ge=1, le=1000)
    percent: float = Field(ge=0.01, le=100)
    primary_leverage: int = Field(ge=1, le=125)
    other_leverage: int = Field(ge=1, le=125)
    version: int = Field(ge=0, le=2**53 - 1)

    @property
    def per_order(self):
        return (Decimal(self.capital) / self.parts).quantize(
            Decimal("0.00000001"), rounding=ROUND_DOWN
        )

    @model_validator(mode="after")
    def positive_share(self):
        if not self.per_order:
            raise ValueError("分份金额须大于零")
        return self


DEFAULT = Discipline(
    enabled=False,
    mode="percent",
    capital="1000",
    parts=3,
    percent=1,
    primary_leverage=1,
    other_leverage=1,
    version=0,
)

STALE = "开仓纪律已变化，请刷新纪律后重新预览。"


def binding(config):
    if config is None:
        return ""
    return hashlib.sha256(config.model_dump_json().encode()).hexdigest()


def read(db, config):
    # A first live configuration can adopt a draft only via authenticated PUT.
    # Later temporary disarmament never replaces the last authenticated rules.
    row = db.execute(
        "SELECT * FROM discipline WHERE live<=? ORDER BY live DESC LIMIT 1",
        (int(config is not None),),
    ).fetchone()
    if row is None:
        return DEFAULT, False
    try:
        rules = Discipline(**json.loads(row["rules"]), version=row["version"])
    except (ValidationError, TypeError, ValueError):
        raise HTTPException(503, "开仓纪律记录异常，请先核对执行账本。") from None
    return rules, rules.enabled and row["binding"] == binding(config)


def save(db, config, rules):
    current, _ = read(db, config)
    if rules.version != current.version:
        raise HTTPException(409, STALE)
    db.execute(
        """INSERT INTO discipline(live,binding,version,rules)
           VALUES(?,?,(SELECT COALESCE(MAX(version),0)+1 FROM discipline),?)
           ON CONFLICT(live) DO UPDATE SET binding=excluded.binding,
               version=excluded.version, rules=excluded.rules""",
        (
            int(config is not None),
            binding(config),
            rules.model_dump_json(exclude={"version"}),
        ),
    )


def view(db, config):
    rules, active = read(db, config)
    return {**rules.model_dump(), "live": config is not None, "active": active}


def apply(db, config, intent):
    """Resolve sizing from the server even for clients without a discipline field."""
    rules, active = read(db, config)
    if (
        intent.discipline_version is not None
        and intent.discipline_version != rules.version
    ):
        raise HTTPException(409, STALE)
    if rules.enabled and not active:
        raise HTTPException(409, "请先在仓位与纪律中用交易口令确认当前配置。")
    percent, budget = intent.percent, None
    if active:
        limit = (
            rules.primary_leverage if intent.symbol == PRIMARY_SYMBOL else rules.other_leverage
        )
        if intent.leverage > limit:
            raise HTTPException(409, f"当前合约的纪律杠杆上限为 {limit} 倍。")
        if rules.mode == "fixed":
            percent, budget = None, rules.per_order
        else:
            if percent is None:
                percent = rules.percent
            if percent > rules.percent:
                raise HTTPException(409, "比例超过已保存的开仓纪律上限。")
    if percent is None and budget is None:
        raise HTTPException(422, "请输入本次开仓占可用余额的比例。")
    return intent.model_copy(
        update={"percent": percent, "discipline_version": rules.version}
    ), budget
