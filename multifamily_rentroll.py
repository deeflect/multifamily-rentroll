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
import unicodedata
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


_CSV_FORMULA_TRIGGERS = frozenset(("=", "+", "-", "@", "\uff1d", "\uff0b", "\uff0d", "\uff20"))
_CSV_LEADING_CONTROL_TRIGGERS = frozenset(("\t", "\r", "\n"))


def _is_csv_ignorable_prefix(ch: str) -> bool:
    return ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf")


def _require_finite(name: str, value: int | float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    try:
        numeric = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be a finite number")
    return numeric


def csv_safe_cell(value: object) -> str:
    s = str(value)
    if not s:
        return s
    if s[0] in _CSV_LEADING_CONTROL_TRIGGERS or s.lstrip("\ufeff")[:1] in _CSV_LEADING_CONTROL_TRIGGERS:
        return f"'{s}"
    idx = 0
    while idx < len(s) and _is_csv_ignorable_prefix(s[idx]):
        idx += 1
    if idx < len(s) and s[idx] in _CSV_FORMULA_TRIGGERS:
        return f"'{s}"
    return s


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
    base_rent_val = _require_finite("base_rent", base_rent)
    lease_months_val = _require_finite("lease_months", lease_months)
    free_months_val = _require_finite("free_months", free_months)
    upfront_credit_val = _require_finite("upfront_credit", upfront_credit)

    if base_rent_val < 0:
        raise ValueError("base_rent must be non-negative")
    if lease_months_val <= 0:
        raise ValueError("lease_months must be greater than 0")
    if free_months_val < 0:
        raise ValueError("free_months must be non-negative")
    if free_months_val > lease_months_val:
        raise ValueError("free_months cannot exceed lease_months")
    if upfront_credit_val < 0:
        raise ValueError("upfront_credit must be non-negative")

    gross = base_rent_val * lease_months_val
    raw_concession = base_rent_val * free_months_val + upfront_credit_val
    if not math.isfinite(gross) or not math.isfinite(raw_concession):
        raise ValueError("net_effective_rent inputs overflow finite arithmetic")

    concession = min(gross, round(raw_concession, 2))
    net_total = max(0.0, gross - concession)
    net_monthly = round(net_total / lease_months_val, 2)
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
    in_place_val = _require_finite("in_place_rent", in_place_rent)
    market_val = _require_finite("market_rent", market_rent)
    renewal_val = _require_finite("renewal_offer", renewal_offer)
    units_val = _require_finite("units", units)
    renewal_share_val = _require_finite("renewal_share_pct", renewal_share_pct)

    if in_place_val < 0:
        raise ValueError("in_place_rent must be non-negative")
    if market_val < 0:
        raise ValueError("market_rent must be non-negative")
    if renewal_val < 0:
        raise ValueError("renewal_offer must be non-negative")
    if units_val < 0:
        raise ValueError("units must be non-negative")

    gap = market_val - in_place_val
    ltl_pct = round((gap / market_val) * 100, 1) if market_val > 0 else 0.0
    new_to = round(((market_val - in_place_val) / in_place_val) * 100, 1) if in_place_val > 0 else 0.0
    ren_to = round(((renewal_val - in_place_val) / in_place_val) * 100, 1) if in_place_val > 0 else 0.0
    w = max(0.0, min(100.0, renewal_share_val)) / 100.0
    blended = round(ren_to * w + new_to * (1.0 - w), 1)
    annual_gap = gap * 12 * units_val
    if not all(math.isfinite(v) for v in (gap, ltl_pct, new_to, ren_to, blended, annual_gap)):
        raise ValueError("loss_to_lease inputs overflow finite arithmetic")
    return {
        "loss_to_lease_per_unit": round(gap, 2),
        "loss_to_lease_pct": ltl_pct,
        "annual_portfolio_gap": round(annual_gap, 2),
        "new_lease_trade_out_pct": new_to,
        "renewal_trade_out_pct": ren_to,
        "blended_trade_out_pct": blended,
    }


def rent_increase_cap(current_rent: float, increase_pct: float, cap_pct: float | None = None) -> dict:
    current_val = _require_finite("current_rent", current_rent)
    increase_val = _require_finite("increase_pct", increase_pct)
    cap_val = _require_finite("cap_pct", cap_pct) if cap_pct is not None else None

    if current_val < 0:
        raise ValueError("current_rent must be non-negative")

    raw_delta = current_val * (increase_val / 100.0)
    if not math.isfinite(raw_delta):
        raise ValueError("rent_increase_cap inputs overflow finite arithmetic")
    delta = round(raw_delta)
    proposed = current_rent + delta
    _require_finite("proposed_rent", proposed)

    capped: int | None = None
    if cap_val is not None:
        raw_capped = current_val * (1.0 + cap_val / 100.0)
        if not math.isfinite(raw_capped):
            raise ValueError("rent_increase_cap inputs overflow finite arithmetic")
        capped = math.floor(raw_capped)

    exceeds = capped is not None and proposed > capped
    over_cap = (proposed - capped) if (exceeds and capped is not None) else 0
    _require_finite("over_cap_amount", over_cap)
    return {
        "proposed_rent": proposed,
        "monthly_delta": delta,
        "capped_max_rent": capped,
        "exceeds_cap": exceeds,
        "over_cap_amount": over_cap,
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
