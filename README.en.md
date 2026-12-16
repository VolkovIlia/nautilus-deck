# Nautilus Deck

[Русский](README.md) · [Offline demo](https://github.com/VolkovIlia/nautilus-deck/releases/download/v0.1.0-beta.3/preview.html) · [License](LICENSE) · [Security](SECURITY.md)

Self-hosted, single-owner dashboard for [NautilusTrader](https://nautilustrader.io/) with a mobile layout, Russian and English UI, and support for the [MOEX and T-Bank fork](https://github.com/VolkovIlia/nautilus_trader/tree/f4e7f84d4dacefcf36c3fc287107fd5bd629a26e). Independent community project.

**Beta.** Live is disabled by default. Testing has included native backtests, synthetic fills and Debian guests on x86_64 and emulated ARM64. Physical Raspberry Pi 4 and real broker accounts remain unverified.

![Robot orders, fills and price changes](docs/orders-en.png)

## Explore orders offline

Download [preview.html](https://github.com/VolkovIlia/nautilus-deck/releases/download/v0.1.0-beta.3/preview.html), open it locally and choose English. Select an order to inspect the strategy decision, limit changes, fills and cancellation. The preview uses synthetic examples, works offline and cannot submit trades.

## Linux without Node.js

Download [the prebuilt web panel](https://github.com/VolkovIlia/nautilus-deck/releases/download/v0.1.0-beta.3/nautilus-deck-web.tar.gz) and [checksums](https://github.com/VolkovIlia/nautilus-deck/releases/download/v0.1.0-beta.3/SHA256SUMS) to an empty directory. Install uv, CPython 3.14 and timezone data. The installer uses wheels for Linux ARM64 and x86_64. Without the MOEX fork it installs the standard engine for synthetic backtests and Training. The broker adapter requires the separate fork.

```sh
grep '  nautilus-deck-web.tar.gz$' SHA256SUMS | sha256sum -c - &&
tar -xzf nautilus-deck-web.tar.gz &&
cd nautilus-deck &&
./deploy/install.sh --prebuilt &&
./deploy/start.sh demo
```

Open [the dashboard](http://127.0.0.1:8787). Keep this unauthenticated demo on loopback.

## Run locally

On 64-bit Linux install Git, uv, Node.js 22.12 or newer and npm. The installer uses Python 3.14. Without a local MOEX fork it installs the standard engine for backtests.

```sh
git clone https://github.com/VolkovIlia/nautilus-deck.git
cd nautilus-deck
./deploy/install.sh
./deploy/start.sh demo
```

Open [the dashboard](http://127.0.0.1:8787) and select English. The demo has no authentication. Keep it on loopback. Stop with Ctrl+C.

## Broker integration and deployment

The MOEX integration targets TQBR equities and hourly bars. It requires the separately built fork with the Russian adapters and weekly examples. Use a sibling checkout named `nautilus_trader-moex-tbank` or set `FORK` to its absolute path. Check the [server guide](docs/server.md) before provisioning the owner, HTTPS, two-factor login, PostgreSQL and risk limits. The public source release includes no engine binaries or credentials.

The detailed guides are in Russian. See [operator guide](docs/guide.md), [adapters](docs/adapters.md), [tests](docs/development.md), [performance](docs/performance.md) and [contributing](CONTRIBUTING.md).

## License

[GNU LGPL v3 only](LICENSE) · [Third-party notices](NOTICE.md) · [Lightweight Charts™ by TradingView](https://www.tradingview.com/)
