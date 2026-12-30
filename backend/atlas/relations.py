"""Owner-defined relationship models and reproducible observation-only readings."""

import itertools
from math import log
from statistics import fmean, pstdev
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, FiniteFloat, model_validator

from .automatic_relations import overview
from .market import MINUTE, SYMBOLS, now
from .research import corr, covariance, ranks
from .store import connect

router = APIRouter(prefix="/relationships")


class Model(BaseModel):
    name: str = Field(min_length=1, max_length=64, pattern=r"\S")
    instrument_a: str = Field(
        pattern=r"^[a-z][a-z0-9-]{1,19}:[A-Z0-9][A-Z0-9.-]{1,49}$"
    )
    instrument_b: str = Field(
        pattern=r"^[a-z][a-z0-9-]{1,19}:[A-Z0-9][A-Z0-9.-]{1,49}$"
    )
    relationship_type: Literal[
        "positive", "negative", "beta", "theme", "premium", "spread", "basket"
    ]
    expected_direction: Literal["positive", "negative", "either"]
    lookback_window: int = Field(ge=30, le=1440)
    sampling_interval: Literal[1, 5, 15, 60]
    min_correlation: FiniteFloat = Field(ge=0, le=1)
    max_residual_z: FiniteFloat = Field(gt=0, le=20)
    weight_a: FiniteFloat = Field(default=0.5, gt=0, lt=1)
    enabled: bool = True

    @model_validator(mode="after")
    def scope(self):
        if (
            self.instrument_a == self.instrument_b
            or self.lookback_window * self.sampling_interval > 10080
        ):
            raise ValueError("两标的须不同，历史范围最多 7 天")
        if (
            self.relationship_type in ("positive", "negative")
            and self.expected_direction != self.relationship_type
        ):
            raise ValueError("方向与关系类型不一致")
        if self.relationship_type == "premium" and (
            self.instrument_a not in ["binance:" + s for s in SYMBOLS]
            or self.instrument_b
            != self.instrument_a.replace("binance:", "binance-index:")
        ):
            raise ValueError("基差使用同一合约及其交易所指数")
        if (
            self.relationship_type == "spread"
            and self.instrument_a.split(":")[0] == self.instrument_b.split(":")[0]
        ):
            raise ValueError("跨所价差需要不同交易所")
        return self


@router.get("")
def models():
    with connect() as db:
        return db.execute(
            "SELECT id,revision,config,updated FROM relationship_models WHERE NOT archived ORDER BY config->>'name',id"
        ).fetchall()


@router.get("/automatic")
def automatic():
    with connect() as db:
        return overview(db, now())


@router.put("/{key}")
def save(key: UUID, model: Model, revision: int = Query(0, ge=0)):
    with connect() as db:
        data = Jsonb(model.model_dump())
        if revision == 0:
            row = db.execute(
                "INSERT INTO relationship_models VALUES(%s,1,%s,%s,false) ON CONFLICT DO NOTHING RETURNING revision",
                (key, data, now()),
            ).fetchone()
        else:
            row = db.execute(
                "UPDATE relationship_models SET config=%s,updated=%s,revision=revision+1 WHERE id=%s AND revision=%s AND NOT archived RETURNING revision",
                (data, now(), key, revision),
            ).fetchone()
        if not row:
            raise HTTPException(409, "关系版本已变化，请重新载入")
        db.execute(
            "INSERT INTO relationship_versions VALUES(%s,%s,%s,'workspace-owner','save',%s)",
            (key, row["revision"], now(), data),
        )
        return row


@router.delete("/{key}")
def archive(key: UUID, revision: int = Query(ge=1)):
    with connect() as db:
        r = db.execute(
            "UPDATE relationship_models SET archived=true,revision=revision+1,updated=%s WHERE id=%s AND revision=%s AND NOT archived RETURNING revision,config",
            (now(), key, revision),
        ).fetchone()
        if not r:
            raise HTTPException(409, "关系版本已变化，请重新载入")
        db.execute(
            "INSERT INTO relationship_versions VALUES(%s,%s,%s,'workspace-owner','archive',%s)",
            (key, r["revision"], now(), Jsonb(r["config"])),
        )
    return {"ok": True}


@router.get("/{key}/versions")
def versions(key: UUID):
    with connect() as db:
        return db.execute(
            "SELECT revision,updated,actor,action,config FROM relationship_versions WHERE id=%s ORDER BY revision DESC LIMIT 30",
            (key,),
        ).fetchall()


def evaluate(config, series, end):
    step = config.sampling_interval * MINUTE
    window = config.lookback_window
    premium = config.relationship_type == "premium"
    needed = window if premium else window + 1
    data = []
    ts = end
    while ts in series and len(data) < needed:
        data.append(series[ts])
        ts -= step
    data.reverse()
    samples = len(data) if premium else max(0, len(data) - 1)
    out = {
        "state": "insufficient",
        "samples": samples,
        "required": window,
        "end": end,
        "start": ts + step if data else None,
        "metrics": {},
        "flags": [],
    }
    if len(data) != needed:
        return out
    m = out["metrics"]
    if premium:
        values = [a for a, _ in data]
        m["basis_bp"] = values[-1]
        baseline = values[:-1]
        held = values[-1]
    else:
        x = [log(c / a) for (a, _), (c, _) in itertools.pairwise(data)]
        y = [log(d / b) for (_, b), (_, d) in itertools.pairwise(data)]
        pearson = corr(x, y)
        m.update(pearson=pearson, spearman=corr(ranks(x), ranks(y)))
        if pearson is not None:
            score = {"positive": pearson, "negative": -pearson, "either": abs(pearson)}[
                config.expected_direction
            ]
            if score < config.min_correlation:
                out["flags"].append("相关性低于设定门槛")
        var = covariance(x[:-1], x[:-1])
        if config.relationship_type == "basket":
            weight = config.weight_a
            # Fixed initial weights, constant units through this window.
            values = [
                100 * (weight * a / data[0][0] + (1 - weight) * b / data[0][1])
                for a, b in data
            ]
            m["basket_return_pct"] = values[-1] - 100
            moves = [log(b / a) for a, b in itertools.pairwise(values)]
            baseline, held = moves[:-1], moves[-1]
        elif config.relationship_type == "spread":
            values = [10000 * (a / b - 1) for a, b in data]
            m["spread_bp"] = values[-1]
            baseline, held = values[:-1], values[-1]
        elif var:
            beta = covariance(x[:-1], y[:-1]) / var
            intercept = fmean(y[:-1]) - beta * fmean(x[:-1])
            residual = [b - intercept - beta * a for a, b in zip(x, y)]
            m.update(beta=beta, residual_bp=10000 * residual[-1])
            baseline, held = residual[:-1], residual[-1]
        else:
            out["state"] = "undefined"
            return out
    vol = pstdev(baseline)
    m["z"] = (held - fmean(baseline)) / vol if vol else None
    if m["z"] is not None and abs(m["z"]) >= config.max_residual_z:
        out["flags"].append("偏离超过设定阈值")
    out["state"] = "outside" if out["flags"] else "undefined" if not vol else "within"
    return out


@router.get("/{key}/reading")
def reading(key: UUID):
    with connect() as db:
        row = db.execute(
            "SELECT config,revision FROM relationship_models WHERE id=%s AND NOT archived",
            (key,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "关系不存在")
        m = Model(**row["config"])
        meta = {"revision": row["revision"], "config": row["config"]}
        if not m.enabled:
            return dict(**meta, state="disabled")
        step = m.sampling_interval * MINUTE
        end = now() // step * step - step
        low = end - m.lookback_window * step
        if m.relationship_type == "premium":
            rows = db.execute(
                """SELECT bucket/%s*%s AS slot,(array_agg((payload->>'bp')::float ORDER BY bucket DESC))[1] AS a FROM derivative_minutes
            WHERE symbol=%s AND name='basis' AND bucket BETWEEN %s AND %s GROUP BY slot HAVING count(*)=%s""",
                (
                    step,
                    step,
                    m.instrument_a.split(":")[1],
                    low,
                    end + step - MINUTE,
                    m.sampling_interval,
                ),
            ).fetchall()
            series = {r["slot"]: (r["a"], None) for r in rows}
        else:
            available = {"binance:" + s: s for s in SYMBOLS}
            if any(k not in available for k in (m.instrument_a, m.instrument_b)):
                return dict(**meta, state="source_unavailable")
            a, b = available[m.instrument_a], available[m.instrument_b]
            rows = db.execute(
                """SELECT symbol,ts/%s*%s AS slot,(array_agg(c ORDER BY ts DESC))[1] AS close FROM candles
                WHERE closed AND symbol IN (%s,%s) AND ts BETWEEN %s AND %s GROUP BY symbol,slot HAVING count(*)=%s""",
                (step, step, a, b, low, end + step - MINUTE, m.sampling_interval),
            ).fetchall()
            aa = {r["slot"]: r["close"] for r in rows if r["symbol"] == a}
            series = {
                r["slot"]: (aa[r["slot"]], r["close"])
                for r in rows
                if r["symbol"] == b and r["slot"] in aa
            }
    return dict(**meta, **evaluate(m, series, end))
