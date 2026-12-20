# asn-aux

A tiny, dependency-free Python helper that annotates an ASN with a soft
**bonus / warn / neutral / unknown** signal: does this network look like a
residential access provider, or like backbone/hosting infrastructure?

It combines two public datasets:

| Source | What it contributes | License |
|---|---|---|
| [OpenASN](https://github.com/openasn/openasn) `asn-categories.csv` | category + network role for ~120k ASNs; `access_provider` leans residential, `*_transit` roles warn backbone | Data CC0, code MIT |
| [residential-asn-dataset](https://github.com/nanoip-org/residential-asn-dataset) | curated residential ASN list (~1,390 ASNs, 33 countries) | CC BY 4.0 (NanoIP) |

## ⚠️ Auxiliary signal, not a whitelist

This tool is an annotation layer, **not an acceptance gate**:

- A `bonus` means "worth a closer look", not "verified residential".
  The residential dataset has uneven regional coverage and known false
  positives; OpenASN's own docs note that residential classification is
  largely absence-of-evidence and cannot defeat residential proxies.
- A `warn` (transit role, hosting category, or a configured hard-warn
  ASN) always overrides a `bonus`.
- A miss in either dataset means nothing — `neutral` is not a rejection.
- Pair this with direct per-IP checks (hosting/proxy flags from an IP
  intelligence source, reverse DNS, latency probes) before trusting an
  endpoint for anything that matters.

## Usage

No installation needed — Python 3.8+, standard library only. Copy
`asn_aux.py` into your project, or run it directly:

```sh
python3 asn_aux.py AS64500 US AS64501 DE
```

```json
{"asn": 64500, "residential_dataset": ["US"], "openasn_category": "isp", "openasn_role": "access_provider", "verdict": "bonus", "notes": ["residential dataset hit US", "openasn isp/mobile access_provider"]}
```

As a library:

```python
from asn_aux import asn_aux

info = asn_aux("AS64500 Example ISP", country="US")
if info["verdict"] == "warn":
    ...  # backbone/hosting smell — investigate before use
elif info["verdict"] == "bonus":
    ...  # residential-leaning — still verify the actual IP
```

The optional `country` argument matters: a residential-dataset hit only
counts as a bonus when the dataset's country matches where the IP is
expected to be. A hit in a different country is reported in `notes`
without granting the bonus.

## How it works

1. Downloads both CSVs (cached in `asn_cache/` next to the module,
   refreshed after 7 days; a stale cache is used if a refresh fails,
   and total failure yields `verdict: "unknown"` instead of raising).
2. Looks the ASN up in both sources.
3. Applies the rules:
   - configured `HARD_WARN_ASNS` → warn
   - residential-dataset hit in the expected country → bonus
   - OpenASN `*_transit` role or `hosting` category → warn
   - OpenASN `isp`/`mobile` + `access_provider` → bonus
   - warn beats bonus; otherwise neutral

## Configuration

Edit the constants at the top of `asn_aux.py`:

| Constant | Meaning |
|---|---|
| `HARD_WARN_ASNS` | ASNs that always warn, whatever the datasets say (e.g. `{3356, 10753}` to flag a specific backbone) |
| `EXCLUDED_CC` | Country codes whose residential-dataset hits never count as a bonus |

## Data sources & attribution

- **OpenASN** — https://github.com/openasn/openasn — data released under
  CC0, code under MIT. This project consumes the published
  `asn-categories.csv` release artifact directly and runs no upstream code.
- **residential-asn-dataset** by NanoIP —
  https://github.com/nanoip-org/residential-asn-dataset — licensed under
  CC BY 4.0; attribution: NanoIP
  (https://www.nanoip.net/tools/residential-asn-directory).

Dataset contents belong to their respective publishers; check upstream
for freshness and coverage before relying on either.

## License

MIT (this code only; datasets keep their own licenses above).
