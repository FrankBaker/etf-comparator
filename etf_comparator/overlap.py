"""Holdings overlap between funds.

Overlap(A, B) = sum over shared companies of min(weight in A, weight in B).
It reads as "the share of A's portfolio that is also in B, in the same or larger amount",
and is symmetric: 100% means identical portfolios, 0% means nothing in common.

Companies are matched on a normalised name, because the sources disagree on tickers
(iShares gives local tickers; Vanguard, Satrix and 10X factsheets give none) and on
spelling ("APPLE" vs "Apple Inc."). Different share classes stay separate
("Alphabet Class A" vs "Class C").

A fund whose snapshot is only its top 10 gives a lower bound: shared companies outside
its top 10 are invisible, so the true overlap can only be higher.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from etf_comparator.metadata import HoldingsSnapshot

FULL_LIST_MIN_ROWS = 30  # snapshots with fewer rows are treated as top-N extracts

_SUFFIXES = {
    "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC",
    "SA", "AG", "NV", "SE", "ASA", "AB", "THE", "AND", "ORD", "REG",
}
# "Group" and "Holdings" are kept: they separate e.g. Woolworths Holdings (SA) from Woolworths Group (Australia).
_ALIASES = {
    "EXXONMOBILHOLDINGS": "EXXONMOBIL",  # Vanguard's spelling of Exxon Mobil Corp
}


def company_key(name: str) -> str:
    # WisdomTree/Bloomberg style suffixes: "Coca-Cola Co/The", "Merck & Co Inc/NJ"
    name = re.sub(r"/[A-Za-z]{1,4}\s*$", "", name.strip())
    s = name.upper().replace("&", " ")
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    words = [w for w in s.split() if w not in _SUFFIXES]
    key = "".join(words)
    return _ALIASES.get(key, key)


def weights(snap: HoldingsSnapshot) -> dict[str, float]:
    out: dict[str, float] = {}
    for h in snap.rows:
        k = company_key(h["holding_name"])
        if k:
            out[k] = out.get(k, 0.0) + float(h["weight_pct"])
    return out


def is_full(snap: Optional[HoldingsSnapshot]) -> bool:
    return snap is not None and len(snap.rows) >= FULL_LIST_MIN_ROWS


@dataclass
class Overlap:
    a: str
    b: str
    pct: float            # overlap in % of portfolio
    lower_bound: bool     # True if either side is a top-N extract
    shared: list[tuple[str, float, float]]  # (display name, weight in a, weight in b), largest overlap first


def overlap(a: str, snap_a: HoldingsSnapshot, b: str, snap_b: HoldingsSnapshot) -> Overlap:
    wa, wb = weights(snap_a), weights(snap_b)
    names = {company_key(h["holding_name"]): h["holding_name"] for h in snap_a.rows}
    shared = [(names.get(k, k), wa[k], wb[k]) for k in wa.keys() & wb.keys()]
    shared.sort(key=lambda x: min(x[1], x[2]), reverse=True)
    pct = sum(min(x, y) for _, x, y in shared)
    return Overlap(a, b, round(pct, 1), not (is_full(snap_a) and is_full(snap_b)), shared)


def overlap_matrix(snaps: dict[str, Optional[HoldingsSnapshot]]) -> dict[tuple[str, str], Optional[Overlap]]:
    tickers = list(snaps)
    out: dict[tuple[str, str], Optional[Overlap]] = {}
    for i, a in enumerate(tickers):
        for b in tickers[i + 1:]:
            if snaps[a] is None or snaps[b] is None:
                out[(a, b)] = out[(b, a)] = None
                continue
            o = overlap(a, snaps[a], b, snaps[b])
            out[(a, b)] = o
            out[(b, a)] = Overlap(b, a, o.pct, o.lower_bound, [(n, y, x) for n, x, y in o.shared])
    return out
