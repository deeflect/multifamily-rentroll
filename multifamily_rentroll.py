"""Zero-dependency Python toolkit for multifamily CSV rent-roll audits and rent math.

Maintained by Tenenza (https://tenenza.com) under the MIT license.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

_UNIT_PATTERNS = (re.compile(r"^unit\b", re.I), re.compile(r"^(apt|apartment)\b", re.I))
_END_PATTERNS = (re.compile(r"^(lease )?(end|expir)", re.I), re.compile(r"lease (end|to|expir)", re.I))
_RENT_PATTERNS = (
    re.compile(r"^rent$", re.I),
    re.compile(r"^(current|lease|actual) rent", re.I),
    re.compile(r"^rent\b", re.I),
)
_BEDS_PATTERNS = (re.compile(r"^(beds?|bedrooms?|bd)$", re.I),)
_VACANT_RE = re.compile(r"^(vacant|vac|empty|open|-|—|n/?a)$", re.I)


@dataclass
class RentRollRow:
    row: int
    unit: str
    rent: str
    end: str
    beds: str = ""


def parse_rent(raw: str) -> float | None:
    s = raw.strip().replace("$", "").replace(" ", "")
    if not s:
        return None
    if re.fullmatch(r"\d{1,3}(\.\d{3})+,\d{1,2}", s):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        val = float(s)
    except ValueError:
        return None
    return val if math.isfinite(val) and val >= 0 else None


def parse_lease_date(raw: str) -> date | None:
    s = raw.strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", s)
        if not m:
            return None
        mo, d, y = map(int, m.groups())
        if y < 100:
            y += 2000
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def is_vacant(raw: str) -> bool:
    return bool(_VACANT_RE.fullmatch(raw.strip()))


def row_problem(r: RentRollRow) -> str | None:
    if not r.unit.strip():
        return "unit"
    if not is_vacant(r.end) and parse_lease_date(r.rent) and parse_rent(r.end) is not None:
        return "swapped"
    if not is_vacant(r.end) and parse_rent(r.rent) is None:
        return "rent"
    if not is_vacant(r.end) and parse_lease_date(r.end) is None:
        return "end"
    return None


def csv_safe_cell(value: object) -> str:
    s = str(value)
    return f"'{s}" if s[:1] in ("=", "+", "-", "@") else s


def parse_rent_roll(text: str) -> list[RentRollRow]:
    cleaned = text.lstrip("\ufeff")
    first_line = cleaned.splitlines()[0] if cleaned.splitlines() else ""
    delim = max((",", ";", "\t"), key=lambda d: first_line.count(d))
    reader = list(csv.reader(io.StringIO(cleaned), delimiter=delim))
    if len(reader) < 2:
        raise ValueError("CSV must include a header row and at least one unit row")

    headers = [h.strip() for h in reader[0]]

    def find_col(patterns: tuple[re.Pattern[str], ...]) -> int:
        for pat in patterns:
            for idx, h in enumerate(headers):
                if pat.search(h):
                    return idx
        return -1

    u_i = find_col(_UNIT_PATTERNS)
    r_i = find_col(_RENT_PATTERNS)
    e_i = find_col(_END_PATTERNS)
    b_i = find_col(_BEDS_PATTERNS)
    if min(u_i, r_i, e_i) < 0:
        raise ValueError("Missing required columns (Unit, Rent, Lease end)")

    out: list[RentRollRow] = []
    for idx, cols in enumerate(reader[1:], start=2):
        if not any(c.strip() for c in cols):
            continue
        get = lambda i: cols[i].strip() if 0 <= i < len(cols) else ""
        out.append(RentRollRow(row=idx, unit=get(u_i), rent=get(r_i), end=get(e_i), beds=get(b_i)))
    return out


def analyze_rent_roll(rows: list[RentRollRow]) -> dict:
    months = [0] * 12
    valid_leases = []
    vacant_units = []
    problems = []

    for r in rows:
        prob = row_problem(r)
        if prob:
            problems.append({"row": r.row, "unit": r.unit, "problem": prob})
            continue
        if is_vacant(r.end):
            vacant_units.append(r.unit)
            continue
        dt = parse_lease_date(r.end)
        rent = parse_rent(r.rent)
        assert dt is not None and rent is not None
        months[dt.month - 1] += 1
        valid_leases.append({"unit": r.unit, "beds": r.beds, "rent": rent, "end": dt.isoformat()})

    avg_rent = round(sum(x["rent"] for x in valid_leases) / len(valid_leases), 2) if valid_leases else 0.0
    peak_month = months.index(max(months)) + 1 if any(months) else None
    return {
        "total_rows": len(rows),
        "active_leases": len(valid_leases),
        "vacant_units": len(vacant_units),
        "problem_rows": problems,
        "average_in_place_rent": avg_rent,
        "expirations_by_month": months,
        "peak_expiration_month": peak_month,
    }


def net_effective_rent(base_rent: float, lease_months: int, free_months: float = 0.0, upfront_credit: float = 0.0) -> dict:
    gross = base_rent * lease_months
    concession = min(gross, round(base_rent * free_months + upfront_credit, 2))
    net_total = max(0.0, gross - concession)
    net_monthly = round(net_total / lease_months, 2)
    discount_pct = round((concession / gross) * 100, 1) if gross > 0 else 0.0
    return {
        "gross_contract_value": round(gross, 2),
        "total_concession": round(concession, 2),
        "net_contract_value": round(net_total, 2),
        "net_effective_monthly": net_monthly,
        "effective_discount_pct": discount_pct,
    }


def loss_to_lease(
    in_place_rent: float,
    market_rent: float,
    renewal_offer: float,
    units: int = 1,
    renewal_share_pct: float = 60.0,
) -> dict:
    gap = market_rent - in_place_rent
    ltl_pct = round((gap / market_rent) * 100, 1) if market_rent > 0 else 0.0
    new_to = round(((market_rent - in_place_rent) / in_place_rent) * 100, 1) if in_place_rent > 0 else 0.0
    ren_to = round(((renewal_offer - in_place_rent) / in_place_rent) * 100, 1) if in_place_rent > 0 else 0.0
    w = max(0.0, min(100.0, renewal_share_pct)) / 100.0
    blended = round(ren_to * w + new_to * (1.0 - w), 1)
    return {
        "loss_to_lease_per_unit": round(gap, 2),
        "loss_to_lease_pct": ltl_pct,
        "annual_portfolio_gap": round(gap * 12 * units, 2),
        "new_lease_trade_out_pct": new_to,
        "renewal_trade_out_pct": ren_to,
        "blended_trade_out_pct": blended,
    }


def rent_increase_cap(current_rent: float, increase_pct: float, cap_pct: float | None = None) -> dict:
    delta = round(current_rent * (increase_pct / 100.0))
    proposed = current_rent + delta
    capped = math.floor(current_rent * (1.0 + cap_pct / 100.0)) if cap_pct is not None else None
    exceeds = capped is not None and proposed > capped
    return {
        "proposed_rent": proposed,
        "monthly_delta": delta,
        "capped_max_rent": capped,
        "exceeds_cap": exceeds,
        "over_cap_amount": (proposed - capped) if (exceeds and capped is not None) else 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="multifamily-rentroll", description="Audit apartment CSV rent rolls.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_audit = sub.add_parser("audit", help="Parse and audit a CSV rent roll file")
    p_audit.add_argument("csv_path", type=Path)
    args = parser.parse_args(argv)
    if args.cmd == "audit":
        rows = parse_rent_roll(args.csv_path.read_text(encoding="utf-8"))
        print(json.dumps(analyze_rent_roll(rows), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
