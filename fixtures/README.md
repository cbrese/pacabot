# Shared fixtures

Inputs and expected results for what a server and an app both work out. The apps can read Alpaca directly, without a
server, and must then show the same numbers and names a server would. One set of cases, run by both:

- the reference server: its own tests (`tests/test_shared_fixtures.py` in pacabot-core), which the check here runs too
- the apps: their own tests, which get this folder first

A change to one of these calculations starts with its case here, on a branch of the same name in each repo.

| File | What it covers |
|---|---|
| `outside.json` | Outside accounts: months, returns, fees, holdings, moved accounts, the market's line, what is refused |
| `names.json` | Company and fund names, option contracts in words, coins, what an order's key says it did |
| `prices.json` | Today's change, the buys behind a holding, jumps taken out of a paper account's value chart, deposits and withdrawals |

Rules for reading them:

- An expected object names only the fields that matter; other fields may be there too. `null` means missing or null.
- Lists match in full: same length, same order. Numbers match to 0.000001.
- All data is made up. Months are in the past, so no case depends on today's date.

In `outside.json` each case is a story: `steps` run in order on an empty list of accounts, then `expect` is checked per
account. A step is a request (`create`, `month`, `remove`, `rename` or `continue`), and one with `error` must be refused
with exactly that message and change nothing. `closes` are month-end closes of the benchmarks; `market` is the change since the start.
In `prices.json` the `position`, `orders` and `snapshot` are Alpaca's own JSON. `session` says whether `dailyBar` is today's. `deposits`: `transfers` are
Alpaca's account activities, `points` are [time, value], and `expect` is the values once every point before a transfer is
moved by its amount. A transfer has only a date, a day in New York. `moved` is the total after the day `asof`.
