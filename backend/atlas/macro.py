"""Public economic releases. Observation dates and first-seen revisions are distinct."""

import asyncio
import csv
import io
import logging
import os
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import httpx

from . import fred
from .capacity import wait_for_space
from .market import now, number
from .store import connect

ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"
TREASURY_ARCHIVE = (
    TREASURY + "/daily-treasury-rate-archives/par-yield-curve-rates-{year}.csv"
)
BLS = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
NYFED = "https://markets.newyorkfed.org/api/rates/"
EIA = "https://www.eia.gov/dnav/pet/hist_xls/"
GLOBAL = "https://api.coingecko.com/api/v3/global"
FEEDS = {
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
    "ECB Press": "https://www.ecb.europa.eu/rss/press.html",
}
# id, Chinese name, category, unit, periodicity, source, canonical reference
CATALOG = {}


def register(provider, group, frequency, url, rows):
    for key, name, unit in rows:
        CATALOG[key] = dict(
            id=key,
            name=name,
            group=group,
            unit=unit,
            frequency=frequency,
            provider=provider,
            url=url,
        )


register(
    "ECB",
    "外汇",
    "日",
    ECB,
    [
        ("EURUSD", "欧元兑美元", "USD"),
        ("USDJPY", "美元兑日元", "JPY"),
        ("USDCNY", "美元兑人民币", "CNY"),
        ("GBPUSD", "英镑兑美元", "USD"),
    ],
)
register(
    "Treasury",
    "利率",
    "日",
    TREASURY + "/TextView?type=daily_treasury_yield_curve",
    [
        ("US2Y", "美国国债 · 2 年", "%"),
        ("US10Y", "美国国债 · 10 年", "%"),
        ("US30Y", "美国国债 · 30 年", "%"),
        ("T10Y2Y", "美债 10Y − 2Y", "bp"),
    ],
)
register(
    "BLS",
    "经济",
    "月",
    BLS,
    [
        ("CPI", "美国消费价格指数", "指数"),
        ("CPIYOY", "美国 CPI 同比", "%"),
        ("UNRATE", "美国失业率", "%"),
        ("PAYEMS", "美国非农就业人数", "千人"),
    ],
)
for k in ("SOFR", "EFFR"):
    register(
        k,
        "利率",
        "日",
        NYFED + ("secured/sofr" if k == "SOFR" else "unsecured/effr") + "/last/30.json",
        [(k, "隔夜担保融资利率" if k == "SOFR" else "有效联邦基金利率", "%")],
    )
for k, name, file in [
    ("DCOILWTICO", "WTI 原油", "RWTCd.xls"),
    ("DCOILBRENTEU", "布伦特原油", "RBRTEd.xls"),
]:
    register("EIA", "商品", "日", EIA + file, [(k, name, "USD/桶")])
register(
    "CoinGecko",
    "数字资产",
    "日内快照",
    GLOBAL,
    [
        ("TOTAL", "全球加密市值", "USD"),
        ("VOL", "全球加密成交额 · 24h", "USD"),
        ("BTC.D", "比特币市占率", "%"),
    ],
)
FRED_SERIES = {
    "SP500": "标普 500 指数",
    "VIXCLS": "VIX 恐慌指数",
    "NASDAQCOM": "纳斯达克综合指数",
    "DJIA": "道琼斯工业指数",
    "DTWEXBGS": "广义美元指数",
}
FRED_JOBS = {"FRED/" + key: key for key in FRED_SERIES}
for key, label in FRED_SERIES.items():
    register(
        "FRED",
        "指数",
        "日",
        "https://fred.stlouisfed.org/series/" + key,
        [(key, label, "点")],
    )
register(
    "Alternative.me",
    "数字资产",
    "日",
    "https://alternative.me/crypto/fear-and-greed-index/",
    [("FNG", "加密恐惧与贪婪指数", "分")],
)
BLS_IDS = {"CUUR0000SA0": "CPI", "LNS14000000": "UNRATE", "CES0000000001": "PAYEMS"}


async def response(client, url, **kwargs):
    res = await client.get(url, **kwargs)
    res.raise_for_status()
    return res


async def observations(client, name):
    if name == "ECB":
        root = ET.fromstring((await response(client, ECB)).content)
        for day in root.findall(".//{*}Cube[@time]"):
            rates = {r.get("currency"): number(r.get("rate")) for r in day}
            usd = rates["USD"]
            for key, val in [
                ("EURUSD", usd),
                ("USDJPY", rates["JPY"] / usd),
                ("USDCNY", rates["CNY"] / usd),
                ("GBPUSD", usd / rates["GBP"]),
            ]:
                yield key, day.get("time"), val
    elif name == "Treasury":
        today = datetime.now(UTC).date()
        for year in [today.year - 1, today.year] if today.month == 1 else [today.year]:
            result = await response(client, TREASURY_ARCHIVE.format(year=year))
            records = csv.DictReader(io.StringIO(result.content.decode("utf-8-sig")))
            terms = {"US2Y": "2 Yr", "US10Y": "10 Yr", "US30Y": "30 Yr"}
            if not {"Date", *terms.values()}.issubset(records.fieldnames or ()):
                raise ValueError("unexpected Treasury yield curve columns")
            found = False
            for record in records:
                day = datetime.strptime(record["Date"], "%m/%d/%Y").date()
                if day.year != year:
                    raise ValueError("unexpected Treasury observation year")
                values = {}
                for key, term in terms.items():
                    val = record[term]
                    if val and val.strip() not in ("", "N/A"):
                        values[key] = number(val)
                        yield key, day.isoformat(), values[key]
                        found = True
                if "US10Y" in values and "US2Y" in values:
                    yield (
                        "T10Y2Y",
                        day.isoformat(),
                        (values["US10Y"] - values["US2Y"]) * 100,
                    )
            if not found:
                raise ValueError("empty Treasury yield curve")
    elif name == "BLS":
        for ident, key in BLS_IDS.items():
            body = (await response(client, BLS + ident)).json()
            if body.get("status") != "REQUEST_SUCCEEDED":
                raise ValueError("BLS status")
            by_month = {}
            for r in body["Results"]["series"][0]["data"]:
                m = int(r["period"][1:])
                if 1 <= m <= 12 and r["value"] not in ("-", "", "—"):
                    day = date(int(r["year"]), m, 1)
                    by_month[day] = number(r["value"])
                    yield key, day.isoformat(), by_month[day]
            if key == "CPI":
                for d, v in by_month.items():
                    prev = by_month.get(d.replace(year=d.year - 1))
                    if prev:
                        yield "CPIYOY", d.isoformat(), 100 * (v / prev - 1)
    elif name in ("SOFR", "EFFR"):
        for r in (await response(client, CATALOG[name]["url"])).json()["refRates"]:
            yield name, r["effectiveDate"], number(r["percentRate"])
    elif name == "EIA":
        import xlrd

        for k in ("DCOILWTICO", "DCOILBRENTEU"):
            raw = await response(client, CATALOG[k]["url"], timeout=45)
            wb = xlrd.open_workbook(file_contents=raw.content)
            sheet = wb.sheet_by_name("Data 1")
            for i in range(max(0, sheet.nrows - 380), sheet.nrows):
                day, price = sheet.cell(i, 0), sheet.cell(i, 1)
                if (
                    day.ctype == xlrd.XL_CELL_DATE
                    and price.ctype == xlrd.XL_CELL_NUMBER
                ):
                    yield (
                        k,
                        xlrd.xldate_as_datetime(day.value, wb.datemode)
                        .date()
                        .isoformat(),
                        number(price.value),
                    )
    elif name == "FRED" or name in FRED_JOBS:
        keys = FRED_SERIES if name == "FRED" else [FRED_JOBS[name]]
        today = datetime.now(UTC).date()
        for key in keys:
            for point in await fred.read(client, key, today):
                yield point
    elif name == "Alternative.me":
        body = (
            await response(
                client, "https://api.alternative.me/fng/", params={"limit": 90}
            )
        ).json()
        if body["metadata"]["error"]:
            raise ValueError("fear and greed API error")
        for row in body["data"]:
            score = int(row["value"])
            if not 0 <= score <= 100:
                raise ValueError("fear and greed score outside 0–100")
            day = datetime.fromtimestamp(int(row["timestamp"]), UTC).date()
            yield "FNG", day.isoformat(), score
    elif name == "CoinGecko":
        g = (await response(client, GLOBAL)).json()["data"]
        d = datetime.fromtimestamp(g["updated_at"], UTC).date().isoformat()
        for k, v in [
            ("TOTAL", g["total_market_cap"]["usd"]),
            ("VOL", g["total_volume"]["usd"]),
            ("BTC.D", g["market_cap_percentage"]["btc"]),
        ]:
            yield k, d, number(v)


async def headlines(client, name):
    root = ET.fromstring((await response(client, FEEDS[name])).content)
    for r in root.findall(".//item")[:80]:
        url = r.findtext("link", "").strip()
        if url.startswith("https://"):
            yield (
                url,
                r.findtext("title", "").strip(),
                int(parsedate_to_datetime(r.findtext("pubDate")).timestamp() * 1000),
            )


async def collect(client, name, interval):
    await wait_for_space()
    with connect() as db:
        last = db.execute(
            "SELECT next_run FROM provider_runs WHERE name=%s", (name,)
        ).fetchone()
    if last and last["next_run"] > now():
        return
    ts = now()
    try:
        if name == "Binance Status":
            body = (
                await response(client, "https://api.binance.com/sapi/v1/system/status")
            ).json()
            if body["status"] not in (0, 1):
                raise ValueError("maintenance endpoint")
            await wait_for_space()
            with connect() as db:
                db.execute("DELETE FROM maintenance_windows")
                if body["status"] == 1:
                    db.execute(
                        "INSERT INTO maintenance_windows VALUES(%s,%s,%s,%s,%s,%s)",
                        ("system", ts, None, "币安系统维护中", "system", None),
                    )
        elif name == "Treasury Auctions":
            url = "https://www.treasurydirect.gov/TA_WS/securities/upcoming?format=json"
            auctions = (await response(client, url)).json()
            await wait_for_space()
            with connect() as db:
                for r in auctions:
                    if not r.get("competitiveAuctionCloseTime"):
                        continue
                    dt = (
                        r["competitiveAuctionCloseDate"][:10]
                        + " "
                        + r["competitiveAuctionCloseTime"]
                    )
                    at = int(
                        datetime.strptime(dt, "%Y-%m-%d %I:%M %p")
                        .replace(tzinfo=ZoneInfo("America/New_York"))
                        .timestamp()
                        * 1000
                    )
                    title = (
                        "美国国债拍卖 · "
                        + r["securityTerm"]
                        + " "
                        + r["securityType"]
                        + " · "
                        + r["cusip"]
                    )
                    db.execute(
                        """INSERT INTO event_items(source,external_id,title,symbol,published,received,url,author,scheduled)
                        VALUES('Calendar',%s,%s,'MACRO',%s,%s,%s,'TreasuryDirect',%s)
                        ON CONFLICT(source,external_id) DO UPDATE SET scheduled=excluded.scheduled,title=excluded.title WHERE (event_items.scheduled,event_items.title) IS DISTINCT FROM (excluded.scheduled,excluded.title)""",
                        (r["cusip"] + ":" + dt[:10], title, ts, ts, url, at),
                    )
        elif name in FEEDS:
            items = [r async for r in headlines(client, name)]
            if not items:
                raise ValueError("empty feed")
            await wait_for_space()
            with connect() as db, db.cursor() as cur:
                cur.executemany(
                    """INSERT INTO event_items(source,external_id,title,symbol,published,received,url,author)
                    VALUES ('Official',%s,%s,'MACRO',%s,%s,%s,%s) ON CONFLICT(source,external_id) DO UPDATE SET
                    title=excluded.title,published=excluded.published WHERE event_items.title IS DISTINCT FROM excluded.title""",
                    [(url, title, at, ts, url, name) for url, title, at in items],
                )
        else:
            rows = [
                (k, date.fromisoformat(d), v, ts)
                async for k, d, v in observations(client, name)
            ]
            if not rows:
                raise ValueError("empty observations")
            await wait_for_space()
            with connect() as db, db.cursor() as cur:
                cur.executemany(
                    """WITH changed AS (INSERT INTO macro_observations VALUES(%s,%s,%s,%s)
                    ON CONFLICT(series,period) DO UPDATE SET value=excluded.value,retrieved=excluded.retrieved
                    WHERE macro_observations.value<>excluded.value RETURNING *)
                    INSERT INTO macro_revisions SELECT * FROM changed ON CONFLICT DO NOTHING""",
                    rows,
                )
        error = None
    except Exception as exc:
        error = (type(exc).__name__ + ": " + str(exc))[:240]
        logging.warning("%s: %s", name, error)
    retry = 6 * 3600 if name == "BLS" else 300
    await wait_for_space()
    with connect() as db:
        db.execute(
            """INSERT INTO provider_runs VALUES(%s,%s,%s,%s,%s) ON CONFLICT(name) DO UPDATE
            SET attempted=excluded.attempted, success=coalesce(excluded.success,provider_runs.success),
            error=excluded.error,next_run=excluded.next_run""",
            (
                name,
                ts,
                None if error else ts,
                error,
                ts + 1000 * (retry if error else interval),
            ),
        )


async def providers(client):
    intervals = {v["provider"]: 21600 for v in CATALOG.values()}
    fred_interval = intervals.pop("FRED")
    intervals.update(dict.fromkeys(FRED_JOBS, fred_interval))
    intervals.update({k: 900 for k in FEEDS})
    intervals.update(
        {"CoinGecko": 900, "Binance Status": 600, "Treasury Auctions": 21600}
    )
    while True:
        await asyncio.gather(*(collect(client, k, v) for k, v in intervals.items()))
        await asyncio.sleep(60)


async def main():
    if os.environ.get("MARKET_MODE") != "binance":
        raise RuntimeError("public mode required")
    from .depth import run

    async with httpx.AsyncClient(
        timeout=35,
        follow_redirects=True,
        headers={"User-Agent": "AtlasTerminal/1.0"},
    ) as client:
        await asyncio.gather(run(client), providers(client))


def dashboard(db):
    status = {r["name"]: r for r in db.execute("SELECT * FROM provider_runs")}
    rows = {k: [] for k in CATALOG}
    for r in db.execute("""SELECT series,period,value,retrieved FROM (SELECT *,
            row_number() OVER(PARTITION BY series ORDER BY period DESC) AS rank FROM macro_observations) s
            WHERE rank<=90 ORDER BY period"""):
        if r["series"] in rows:
            rows[r["series"]].append(
                {
                    "date": r["period"].isoformat(),
                    "value": r["value"],
                    "retrieved": r["retrieved"],
                }
            )
    return [
        dict(
            **v,
            points=rows[k],
            status=status.get("FRED/" + k) or status.get(v["provider"]),
        )
        for k, v in CATALOG.items()
    ]


if __name__ == "__main__":
    asyncio.run(main())
