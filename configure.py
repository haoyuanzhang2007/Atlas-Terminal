"""Local configuration API. No account access, exchange credentials or orders."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import sys
import urllib.request

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / "local"
INFO = "https://fapi.binance.com/fapi/v1/exchangeInfo"


def write(path, data, mode=0o600):
    # Config bind mounts are read by different non-root UIDs, inside a private directory.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data.encode())
        os.fchmod(f.fileno(), mode)
    os.replace(f.name, path)


def checked(symbol, info):
    if not re.fullmatch("[A-Z0-9]{1,32}USDT", symbol):
        raise ValueError("Expected a USDT symbol")
    for row in info["symbols"]:
        if (row["symbol"] == symbol and row["status"] == "TRADING"
                and row["contractType"] in {"PERPETUAL", "TRADIFI_PERPETUAL"}
                and row["marginAsset"] == row["quoteAsset"] == "USDT"
                and row["baseAsset"] + "USDT" == symbol):
            return dict(name=row["baseAsset"], aliases=[], featured=True,
                        group="股票" if row["contractType"] == "TRADIFI_PERPETUAL" else "加密")
    raise ValueError("Not an active USDT perpetual")


def prepare(action, symbol=None):
    LOCAL.mkdir(mode=0o700, exist_ok=True)
    LOCAL.chmod(0o700)
    if action == "x-token":
        if not sys.stdin.isatty():
            raise ValueError("Interactive terminal required")
        token = getpass.getpass("X bearer token (hidden): ").strip()
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise ValueError("Invalid token")
        write(LOCAL / "x_bearer_token", token, 0o444)
        return
    private = LOCAL / "contracts.json"
    catalog = json.loads(private.read_text()) if private.exists() else {}
    if action == "add":
        code = symbol.upper()
        with urllib.request.urlopen(INFO, timeout=15) as response:
            catalog[code] = checked(code, json.load(response))
    elif action == "remove":
        catalog.pop(symbol.upper(), None)
    elif action == "demo":
        catalog = json.loads((ROOT / "backend/atlas/demo.json").read_text())
    if action == "remove" and not catalog:
        raise ValueError("At least one contract required")
    if action in ("add", "remove"):
        write(private, json.dumps(catalog, ensure_ascii=False))
    if not catalog:
        raise ValueError("No live contracts left. Run demo or add before rebuilding.")
    mode = "fixture" if action == "demo" else "binance"
    password = LOCAL / (mode + "_password")
    if not password.exists():
        write(password, secrets.token_urlsafe(36), 0o444)
    public = json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"
    write(LOCAL / (mode + ".json"), public, 0o444)
    write(ROOT / "frontend/instruments.json", public)
    print(f"{mode}: {len(catalog)} instruments. Rebuild the frontend and recreate services.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("demo", "live", "x-token", "add", "remove"):
        sub = actions.add_parser(name)
        if name in ("add", "remove"):
            sub.add_argument("symbol")
    args = parser.parse_args()
    try:
        prepare(args.action, getattr(args, "symbol", None))
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f"Configuration failed ({type(error).__name__}). Check inputs, connectivity and local files.\n")
