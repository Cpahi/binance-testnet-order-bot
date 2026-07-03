# Binance Futures Testnet Order Bot

A small Python CLI that places MARKET, LIMIT, and STOP-LIMIT orders on the
Binance USDT-M Futures **Testnet** (paper money, no real funds).

Built for the Anything.ai Round-0 task.

## Design

Two layers, kept deliberately separate:

```
main.py               entry point (loads .env, sets up logging, runs the CLI)
bot/
  cli.py              command layer: argparse, input validation, user-facing output
  client.py           API layer: REST calls, HMAC-SHA256 signing, error handling
  logging_conf.py     console + file logging setup
logs/
  bot.log             full request/response log (the assignment's evidence)
```

The client talks to the REST API directly with `requests` and signs every
private call with HMAC-SHA256, instead of pulling in a large SDK. That keeps
the dependency list to two packages and makes the auth flow visible and
reviewable.

## Setup

1. Python 3.10+.

2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Get testnet API keys. Two routes, same code path either way:

   **Route 1: futures testnet** (the task's stated venue). https://testnet.binancefuture.com
   now requires signing in with a regular Binance account. In India, creating a
   Binance account is KYC-gated (Aadhaar/PAN under FIU rules), which is heavy for
   a sandbox exercise. If you already have a Binance account, log in and copy the
   key/secret from the **API Key** tab at the bottom of the page.

   **Route 2: spot testnet, no account and no KYC** (used for the demo logs in
   this repo). Go to https://testnet.binance.vision, sign in with GitHub, click
   **Generate HMAC-SHA256 Key**, and copy the key/secret. Run the bot with the
   `--spot` flag.

   The client implements the USDT-M futures endpoints exactly as specified
   (`/fapi/v1`, type `STOP` for stop-limit); `--spot` swaps only the base URL,
   the endpoint prefix (`/api/v3`) and the stop-limit type name
   (`STOP_LOSS_LIMIT`). Signing, validation, logging, and error handling are
   identical across both venues.

4. Put the keys in a `.env` file:

```bash
cp .env.example .env    # then paste your key + secret into it
```

`.env` is gitignored. The keys are testnet-only and cannot touch real funds.

## Usage

```bash
# market order
python main.py --symbol BTCUSDT --side BUY --type MARKET --quantity 0.002

# limit order (GTC)
python main.py --symbol BTCUSDT --side SELL --type LIMIT --quantity 0.002 --price 125000

# bonus: stop-limit (STOP maps to the venue's stop-limit type)
python main.py --symbol BTCUSDT --side SELL --type STOP --quantity 0.002 --price 95000 --stop-price 96000

# same commands against the no-KYC spot testnet: add --spot
python main.py --spot --symbol BTCUSDT --side BUY --type MARKET --quantity 0.002

# help
python main.py --help
```

Each run prints an order request summary, then the exchange's response
(orderId, status, executedQty, avgPrice when available) and a clear
SUCCESS / FAILED line. The full API interaction is appended to `logs/bot.log`.

## Validation

- `--side` and `--type` are restricted to valid choices at the parser level.
- Quantity and prices must be positive numbers (rejected before any API call).
- Cross-field rules: LIMIT and STOP require `--price`, STOP requires
  `--stop-price`, MARKET rejects a stray `--price`.
- The symbol is checked against the exchange's live `exchangeInfo`, and
  quantity/price are quantized DOWN to the symbol's `stepSize`/`tickSize`
  so the exchange never rejects on precision.

## Error handling

- API errors (bad symbol, insufficient margin, filter violations) are caught
  and shown with Binance's error code and message, and logged.
- Network failures and timeouts are caught separately.
- Exit code is 0 on success, 1 on any failure, so the CLI is scriptable.

## Assumptions

- Testnet only. Both base URLs are hard-coded to testnets so the bot cannot
  accidentally hit the live exchange.
- LIMIT and STOP orders default to `timeInForce=GTC`.
- STOP means stop-limit (futures `STOP` / spot `STOP_LOSS_LIMIT`; both take a
  trigger `stopPrice` and a limit `price`).
- Quantities/prices are handled as `Decimal` end to end to avoid float drift.
- The demo logs were produced on the spot testnet (`--spot`) because the
  futures testnet's login is gated behind a KYC'd Binance account in my region.
  The futures implementation is the default code path and is exercised by the
  same commands without the flag.

## Log evidence

`logs/bot.log` in this repo contains the runs required by the task: at least
one MARKET order and one LIMIT order (plus a bonus stop-limit), each with the
full request parameters and the exchange's response (orderId, status).
