"""
cli.py - the command layer.

Parses and validates user input, then hands clean values to the API layer.
All user-facing printing lives here; client.py only logs.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from decimal import Decimal, InvalidOperation

import requests

from .client import BinanceAPIError, BinanceFuturesClient

log = logging.getLogger("bot.cli")

VALID_SIDES = ("BUY", "SELL")
VALID_TYPES = ("MARKET", "LIMIT", "STOP")  # STOP = stop-limit (bonus)


# ---------------------------------------------------------------------- #
# validation
# ---------------------------------------------------------------------- #

def positive_decimal(raw: str) -> Decimal:
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"'{raw}' is not a number")
    if value <= 0:
        raise argparse.ArgumentTypeError(f"must be positive, got {raw}")
    return value


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python main.py",
        description="Place MARKET / LIMIT / STOP-LIMIT orders on Binance USDT-M Futures Testnet.",
        epilog=(
            "examples:\n"
            "  python main.py --symbol BTCUSDT --side BUY  --type MARKET --quantity 0.002\n"
            "  python main.py --symbol BTCUSDT --side SELL --type LIMIT  --quantity 0.002 --price 125000\n"
            "  python main.py --symbol BTCUSDT --side SELL --type STOP   --quantity 0.002 --price 95000 --stop-price 96000\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--symbol", required=True, help="trading pair, e.g. BTCUSDT")
    p.add_argument("--side", required=True, type=str.upper, choices=VALID_SIDES)
    p.add_argument("--type", required=True, type=str.upper, choices=VALID_TYPES,
                   dest="order_type", help="MARKET, LIMIT, or STOP (stop-limit)")
    p.add_argument("--quantity", required=True, type=positive_decimal)
    p.add_argument("--price", type=positive_decimal,
                   help="required for LIMIT and STOP orders")
    p.add_argument("--stop-price", type=positive_decimal,
                   help="trigger price, required for STOP orders")
    p.add_argument("--spot", action="store_true",
                   help="use the SPOT testnet (testnet.binance.vision) instead of the "
                        "futures testnet. The spot testnet needs no Binance account or "
                        "KYC, only a GitHub sign-in. Same code path, same signing.")
    return p


def validate_args(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    """Cross-field rules that argparse can't express on its own."""
    if args.order_type in ("LIMIT", "STOP") and args.price is None:
        parser.error(f"--price is required for {args.order_type} orders")
    if args.order_type == "STOP" and args.stop_price is None:
        parser.error("--stop-price is required for STOP orders")
    if args.order_type == "MARKET" and args.price is not None:
        parser.error("--price does not apply to MARKET orders")
    if not args.symbol.isalnum():
        parser.error(f"'{args.symbol}' does not look like a valid symbol")


# ---------------------------------------------------------------------- #
# output helpers
# ---------------------------------------------------------------------- #

def print_summary(args: argparse.Namespace) -> None:
    print("\n=== Order request ===")
    print(f"  network   : {'SPOT testnet' if args.spot else 'USDT-M FUTURES testnet'}")
    print(f"  symbol    : {args.symbol.upper()}")
    print(f"  side      : {args.side}")
    print(f"  type      : {args.order_type}")
    print(f"  quantity  : {args.quantity}")
    if args.price is not None:
        print(f"  price     : {args.price}")
    if args.stop_price is not None:
        print(f"  stopPrice : {args.stop_price}")


def print_response(order: dict) -> None:
    print("\n=== Order response ===")
    for label, key in (("orderId", "orderId"), ("status", "status"),
                       ("executedQty", "executedQty"), ("avgPrice", "avgPrice"),
                       ("price", "price"), ("stopPrice", "stopPrice"),
                       ("type", "type"), ("side", "side")):
        if key in order and order[key] not in (None, "", "0", "0.00000"):
            print(f"  {label:<12}: {order[key]}")
    print("\nSUCCESS: order accepted by the exchange.\n")


# ---------------------------------------------------------------------- #
# entry point
# ---------------------------------------------------------------------- #

def run(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    validate_args(args, parser)

    api_key = os.environ.get("BINANCE_TESTNET_API_KEY", "")
    api_secret = os.environ.get("BINANCE_TESTNET_API_SECRET", "")

    print_summary(args)
    log.info("Order requested | %s %s %s qty=%s price=%s stop=%s",
             args.symbol.upper(), args.side, args.order_type,
             args.quantity, args.price, args.stop_price)

    try:
        client = BinanceFuturesClient(api_key, api_secret,
                                      mode="spot" if args.spot else "futures")
        client.ping()
        order = client.place_order(
            symbol=args.symbol, side=args.side, order_type=args.order_type,
            quantity=args.quantity, price=args.price, stop_price=args.stop_price,
        )
    except BinanceAPIError as e:
        print(f"\nFAILED: the exchange rejected the request.\n  {e}\n", file=sys.stderr)
        return 1
    except (ValueError, requests.exceptions.RequestException) as e:
        print(f"\nFAILED: {e}\n", file=sys.stderr)
        log.exception("Unrecoverable error")
        return 1

    print_response(order)
    return 0
