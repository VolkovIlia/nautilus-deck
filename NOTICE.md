# Nautilus Deck

Copyright © 2026 Ilia Volk and Nautilus Deck contributors.

Original Deck code and documentation are available under the GNU Lesser General Public License, version 3 only (`LGPL-3.0-only`). See [LICENSE](LICENSE) and the [GNU GPL v3 terms incorporated by reference](COPYING).

Nautilus Deck is an independent project. NautilusTrader, MOEX, T-Bank and TradingView are referenced for interoperability. Their names and marks belong to their respective owners.

## Software used with Deck

[Upstream NautilusTrader](https://github.com/nautechsystems/nautilus_trader) and the [MOEX and T-Bank fork](https://github.com/VolkovIlia/nautilus_trader/tree/f4e7f84d4dacefcf36c3fc287107fd5bd629a26e) are separate projects under LGPL-3.0-only. The Git repository contains integration code and test fixtures. Engine binaries are built or installed separately.

The following components retain their own licenses.

- [clsx](licenses/clsx.txt), [fancy-canvas](licenses/fancy-canvas.txt) and the [Vite runtime](licenses/vite.txt) use the MIT license. The web build includes a `THIRD_PARTY.txt` file.
- [Svelte](licenses/svelte.txt) and [Lucide](licenses/lucide.txt) are used in the web UI and the offline order preview.
- [Lightweight Charts™ by TradingView](https://www.tradingview.com/) © 2026 TradingView, Inc. is distributed under [Apache 2.0](licenses/lightweight-charts.txt).
- [Inter](licenses/inter.txt) and [IBM Plex Mono](licenses/ibm-plex-mono.txt) are distributed under the SIL Open Font License.

Dependency versions are recorded in [web/package-lock.json](web/package-lock.json) and [requirements.lock](requirements.lock). Review dependency notices before redistributing a bundled build.
