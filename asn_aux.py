#!/usr/bin/env python3
"""Auxiliary ASN annotation: bonus / warn / neutral / unknown.

Combines two public datasets to annotate an ASN with a soft signal about
whether it looks like a residential access network or a backbone/hosting
network:

1. nanoip-org/residential-asn-dataset (CC BY 4.0, attribution: NanoIP
   https://www.nanoip.net/tools/residential-asn-directory)
   - ~1,390 ASNs across 33 countries.
   - Coverage is uneven (some regions are absent entirely), and the data
     contains known false positives, so a hit alone is never proof and a
     miss means nothing.
2. openasn/openasn asn-categories.csv (data CC0, code MIT)
   - Nightly release artifact, ~120k ASNs: category + network_role.
   - The `access_provider` role is the useful residential-leaning signal;
     `tier1_transit` / `major_transit` / `midsize_transit` roles are a
     backbone warning even when the category says `isp`.
   - Consumed as a plain CSV artifact; no upstream code is run.

IMPORTANT: this is an auxiliary signal only. It is NOT a whitelist and
must never be the sole acceptance gate for anything. Pair it with direct
per-IP checks (e.g. hosting/proxy flags from an IP intelligence source)
and treat `bonus` as "worth a closer look", `warn` as "look harder".

Both CSVs are cached next to this module (asn_cache/) and refreshed when
older than 7 days. Any fetch/parse failure yields verdict="unknown"
rather than raising.
"""
import csv
import io
import os
import re
import time
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
_CACHE = os.path.join(_HERE, "asn_cache")
_TTL = 7 * 24 * 3600
_SOURCES = {
    "residential-asns.csv": (
        "https://raw.githubusercontent.com/nanoip-org/residential-asn-dataset"
        "/main/data/residential-asns.csv"
    ),
    "asn-categories.csv": (
        "https://github.com/openasn/openasn/releases/download/latest"
        "/asn-categories.csv"
    ),
}
# ASNs to always warn on, regardless of dataset labels.
# Example: {3356, 10753} if you want to flag a particular backbone.
HARD_WARN_ASNS = set()
# Country codes whose residential-dataset hits should not count as a bonus.
EXCLUDED_CC = set()

_cache = {}


def _fetch(name):
    path = os.path.join(_CACHE, name)
    try:
        if os.path.exists(path) and time.time() - os.path.getmtime(path) < _TTL:
            with open(path, encoding="utf-8", newline="") as fh:
                return fh.read()
    except OSError:
        pass
    try:
        req = urllib.request.Request(
            _SOURCES[name], headers={"User-Agent": "asn-aux/1.0"}
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = resp.read().decode("utf-8", "replace")
        if "," not in text.splitlines()[0]:
            raise ValueError("unexpected CSV header")
        os.makedirs(_CACHE, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
        return text
    except Exception:
        try:
            with open(path, encoding="utf-8", newline="") as fh:
                return fh.read()  # stale cache beats nothing
        except OSError:
            return None


def _load():
    if _cache:
        return _cache
    residential = {}
    text = _fetch("residential-asns.csv")
    if text:
        for row in csv.DictReader(io.StringIO(text)):
            m = re.match(r"AS(\d+)", (row.get("asn") or "").upper())
            if m:
                residential.setdefault(int(m.group(1)), []).append(
                    (row.get("country_code") or "").upper()
                )
    openasn = {}
    text = _fetch("asn-categories.csv")
    if text:
        for row in csv.DictReader(io.StringIO(text)):
            try:
                openasn[int(row["asn"])] = row
            except (KeyError, TypeError, ValueError):
                continue
    _cache.update(residential=residential, openasn=openasn)
    return _cache


def parse_asn(value):
    """Accept 64500, 'AS64500', 'AS64500 Example ISP', etc."""
    if value is None:
        return None
    if isinstance(value, int):
        return value
    m = re.search(r"(?:AS)?(\d{1,10})", str(value).upper())
    return int(m.group(1)) if m else None


def asn_aux(asn_value, country=None):
    """Return an auxiliary annotation dict for an ASN.

    asn_value: int or string like 'AS64500' / 'AS64500 Example ISP'.
    country:   optional ISO country code the IP is expected to be in;
               a residential-dataset hit only counts as a bonus when the
               country matches.

    Returns a dict with keys: asn, residential_dataset (list of country
    codes or None), openasn_category, openasn_role, verdict
    ('bonus' | 'warn' | 'neutral' | 'unknown'), notes (list of strings).
    A warning always overrides a bonus.
    """
    asn = parse_asn(asn_value)
    out = {
        "asn": asn,
        "residential_dataset": None,
        "openasn_category": None,
        "openasn_role": None,
        "verdict": "unknown",
        "notes": [],
    }
    if asn is None:
        out["notes"].append("no ASN parsed")
        return out
    data = _load()
    if not data["residential"] and not data["openasn"]:
        out["notes"].append("both ASN sources unavailable")
        return out

    hits = data["residential"].get(asn)
    out["residential_dataset"] = hits
    oa = data["openasn"].get(asn)
    if oa:
        out["openasn_category"] = oa.get("category") or None
        out["openasn_role"] = oa.get("network_role") or None

    cc = (country or "").upper() or None
    bonus = warn = False
    if asn in HARD_WARN_ASNS:
        warn = True
        out["notes"].append("hard-warn ASN (configured)")
    if hits:
        usable = [c for c in hits if c not in EXCLUDED_CC]
        if cc and cc in usable:
            bonus = True
            out["notes"].append(f"residential dataset hit {cc}")
        elif usable:
            out["notes"].append(f"residential dataset hit {usable} (country mismatch)")
        else:
            out["notes"].append("residential dataset hit only in excluded countries")
    if oa:
        cat, role = out["openasn_category"], out["openasn_role"]
        if role and role.endswith("_transit"):
            warn = True
            out["notes"].append(f"openasn transit role {role}")
        elif cat == "hosting":
            warn = True
            out["notes"].append("openasn category hosting")
        elif cat in ("isp", "mobile") and role == "access_provider":
            bonus = True
            out["notes"].append("openasn isp/mobile access_provider")
    out["verdict"] = "warn" if warn else "bonus" if bonus else "neutral"
    return out


if __name__ == "__main__":
    import json
    import sys

    # usage: asn_aux.py AS64500 US [AS64501 DE ...]
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)
    for i in range(0, len(args), 2):
        print(json.dumps(asn_aux(args[i], args[i + 1] if i + 1 < len(args) else None),
                         ensure_ascii=False))
                         
