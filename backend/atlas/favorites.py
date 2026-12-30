"""Contract favorites shared with the owner's daily digest."""
from fastapi import APIRouter
from pydantic import BaseModel, Field

from .market import MarketSymbol
from .store import connect

router = APIRouter(prefix="/workspace/favorites")


def selected(db):
    return [r["symbol"] for r in db.execute(
        "SELECT symbol FROM digest_favorites WHERE starred ORDER BY symbol"
    )]


@router.get("")
def favorites():
    with connect() as db:
        return selected(db)


@router.post("/import")
def import_desktop(symbols: list[MarketSymbol]):
    with connect() as db:
        with db.cursor() as cur:
            cur.executemany(
                "INSERT INTO digest_favorites VALUES(%s,true) ON CONFLICT DO NOTHING",
                [(s,) for s in set(symbols)],
            )
        return selected(db)


class Choice(BaseModel):
    starred: bool = Field(strict=True)


@router.put("/{symbol}")
def choose(symbol: MarketSymbol, choice: Choice):
    with connect() as db:
        db.execute("""INSERT INTO digest_favorites VALUES(%s,%s) ON CONFLICT(symbol)
                    DO UPDATE SET starred=excluded.starred""", (symbol, choice.starred))
        return selected(db)
