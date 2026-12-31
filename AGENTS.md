# pacabot

Pacabot's public home: the README (the app and its downloads), the Mac app's releases (added by the apps' release
workflow) and the public spec of the Pacabot server API: what a server must answer for the apps to use it. Public and
Apache 2.0, so write nothing here about any one person's deployment (accounts, names; the product page's address is
fine) or private extensions.

```
README.md              the app first, then the API; the product page and privacy policy are linked, never copied
images/                the README's picture (demo accounts only)
openapi.yaml           the spec (OpenAPI 3.1); every operation has x-tier: required, control or experimental
compatible-server.md   what the spec can't say: pairing, headers, freshness, order rules
fixtures/              inputs and expected results for what a server and an app both work out; both sides' tests run them
tests/                 checks the spec against the reference server (pacabot-core, private for now, installed alongside)
```

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -e ../pacabot-core pytest pyyaml openapi-spec-validator
.venv/bin/python -m pytest -q tests      # spec is valid OpenAPI, paths are routes, real answers validate
```

## Rules

- **The spec follows the reference server.** When a core change alters an endpoint here (a field added, renamed,
  made nullable; a route changed), open a PR here too, and bump `info.version`: minor for additions, major for
  anything an existing server or app would break on. `experimental` endpoints may break in a minor version.
- **Every endpoint the apps use is here, or left out on purpose.** A new one starts as `x-tier: experimental`; move
  it to `required` or `control` once it's stable. A server route that doesn't belong here goes in `LEFT_OUT` in
  `tests/test_openapi.py` with the reason: a test fails for any route in neither place.
- **Lenient by design.** The apps decode leniently: say which fields may be missing or null rather than
  requiring everything the reference server happens to send.
- **A calculation both sides make starts with its case in `fixtures/`** (its README has the rules), then changes in core
  and the apps on branches of the same name. Expected results are what a person should see, not a copy of one side's output.
- These tests also run in core's CI on every core PR. A core change to an endpoint here comes with a PR here on a
  branch of the same name: each side's check uses the other's same-named branch when it exists, else main.
- **Only the apps' release workflow makes releases here.** The Mac download link is this repo's newest release, so a
  release for a spec version would break it: `info.version` is enough.
- Every change is a PR, squash merged.
