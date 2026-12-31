# Pacabot

An app for iPhone, iPad and Mac that shows your Alpaca accounts: what they're worth, what they hold and how they
compare with the S&P 500 and Nasdaq. It's in beta. The app connects straight to Alpaca with your own API keys and only
reads your accounts, or it can show and control a trading bot on a server you run.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/duo-open-all-accounts-dark.webp">
  <img src="images/duo-open-all-accounts-light.webp" alt="All accounts in Pacabot on an open iPhone Duo (demo accounts)">
</picture>

- **iPhone and iPad**: [join the beta on TestFlight](https://testflight.apple.com/join/2pFkXWq8)
- **Mac**: [download Pacabot.zip](https://github.com/cbrese/pacabot/releases/latest/download/Pacabot.zip), unzip it and
  move Pacabot to Applications
- **More about the app**: [pacabot.cbrese.com](https://pacabot.cbrese.com), and its
  [privacy policy](https://pacabot.cbrese.com/privacy)

Please use paper (simulated) account keys while it's in beta. Found a problem or missing something?
[Open an issue](https://github.com/cbrese/pacabot/issues), without keys or account numbers: issues are public.

## Not affiliated with Alpaca

Pacabot is an independent project. It isn't made, endorsed or supported by Alpaca, and isn't affiliated with
AlpacaDB, Inc., Alpaca Securities LLC or Alpaca Crypto LLC. "Alpaca" is a trademark of AlpacaDB, Inc., used here
only to say which broker Pacabot works with.

Pacabot isn't a broker or financial adviser and holds no one's money: each person uses their own brokerage
account and API keys. Nothing here is investment advice. Automated trading can lose money; paper (simulated)
accounts are the default.

## The server API

The apps talk to a Pacabot server over the JSON API described here, so others can build servers that work with them.

- [openapi.yaml](openapi.yaml): the endpoints the apps use (OpenAPI 3.1), each marked `x-tier`: `required` for
  the apps to connect and show accounts, `control` to change settings from the app, `experimental` for extras
  that may still change.
- [compatible-server.md](compatible-server.md): pairing and tokens, headers, freshness, and the order rules a
  server that trades must enforce.

### How it's kept true

The spec is checked against Pacabot's own server (not public yet) on every change here and on every change to
that server: every path must be a route there with the same methods, and its answers for a test paper account,
with the broker faked out, must validate against the spec. [tests/](tests/) shows what is covered; the tests need
that server's code, so they can't be run from this repo alone yet.

### Versioning

`info.version` follows semver. A minor version adds endpoints or optional fields; a major version would change
or remove something the apps depend on. `experimental` endpoints are the exception: they may change or go in
a minor version. The apps decode leniently: a field a server leaves out gets a default.

A server says its major version, and the oldest one it still works with, in two headers on every answer
([compatible-server.md](compatible-server.md#headers)). The apps compare them with their own and say which side needs
an update.

## License

[Apache License 2.0](LICENSE).
