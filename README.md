# multifamily-rentroll

Zero-dependency Python library and CLI for auditing apartment CSV rent rolls (AppFolio, Yardi, ResMan, Buildium, OneSite, Entrata exports) and computing net effective rent, loss-to-lease, renewal trade-out, and rent-increase caps.

Maintained by [Tenenza](https://tenenza.com) — explainable apartment rent pricing for 100 to 2,000 unit operators.

## Features
- **Rent-roll CSV parser (`parse_rent_roll`, `analyze_rent_roll`):** Auto-detects comma, semicolon, and tab delimiters, handles UTF-8 BOMs, flags swapped rent/date columns or invalid rows, charts monthly lease-expiration cliffs, and neutralizes CSV formula injection (`csv_safe_cell`).
- **Multifamily rent math:** `net_effective_rent()`, `loss_to_lease()`, and `rent_increase_cap()` (floor rounding so offers never exceed a percentage cap).

## Quick Start
```bash
python3 -m multifamily_rentroll audit rent-roll.csv
```

```python
from multifamily_rentroll import net_effective_rent, loss_to_lease, rent_increase_cap

print(net_effective_rent(base_rent=2400, lease_months=12, free_months=1))
print(loss_to_lease(in_place_rent=1800, market_rent=1980, renewal_offer=1854, units=100))
print(rent_increase_cap(current_rent=1800, increase_pct=2.2, cap_pct=3.0))
```

## Free Browser Tools (Zero Login)
- [Browser CSV Rent-Roll Audit](https://tenenza.com/audit)
- [FY 2027 HUD Fair Market Rent (SAFMR) Lookup — 38,601 US ZIPs](https://tenenza.com/tools/fair-market-rent-lookup)
- [Excel / CSV Rent Roll Template](https://tenenza.com/tools/rent-roll-template)
- [Algorithmic Rent-Pricing Laws by State & City](https://tenenza.com/state-rules)

## License
MIT
