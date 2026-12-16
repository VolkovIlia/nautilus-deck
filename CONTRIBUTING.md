# Contributing to Nautilus Deck

Issues and pull requests in English or Russian are welcome. Use synthetic data, keep Live disabled and remove account details from screenshots. For vulnerabilities follow [SECURITY.md](SECURITY.md).

1. Follow the [installation instructions](README.en.md#run-locally). Keep your fork of Deck separate from the trading engine checkout.
2. Add a regression test for behavior changes. For interface work include both languages and check desktop and mobile layouts.
3. Run the relevant [development checks](docs/development.md). State which engines and architectures you tested and which checks you skipped.
4. Keep secrets, databases, dependencies and built engines out of Git. Use a pull request with a short explanation and reproducible steps.

Contributions are accepted under [LGPL-3.0-only](LICENSE).
