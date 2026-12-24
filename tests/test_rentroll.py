import unittest

from multifamily_rentroll import (
    analyze_rent_roll,
    csv_safe_cell,
    loss_to_lease,
    net_effective_rent,
    parse_rent_roll,
    rent_increase_cap,
)


class RentRollToolkitTests(unittest.TestCase):
    def test_parse_and_analyze(self):
        csv_text = (
            "\ufeffUnit,Beds,Rent,Lease end\n"
            '1A,1,"$1,760",02/28/2027\n'
            "1B,1,1685,06/30/2027\n"
            "2A,1,1695,06/30/2027\n"
            "3B,1,1800,Vacant\n"
            "4B,1,05/31/2027,1735\n"
        )
        rows = parse_rent_roll(csv_text)
        self.assertEqual(len(rows), 5)
        summary = analyze_rent_roll(rows)
        self.assertEqual(summary["active_leases"], 3)
        self.assertEqual(summary["vacant_units"], 1)
        self.assertEqual(summary["peak_expiration_month"], 6)
        self.assertEqual(summary["problem_rows"][0]["problem"], "swapped")

    def test_calculators(self):
        ner = net_effective_rent(2400, 12, free_months=1)
        self.assertEqual(ner["net_effective_monthly"], 2200.0)
        self.assertEqual(ner["effective_discount_pct"], 8.3)

        ltl = loss_to_lease(1800, 1980, 1854, units=100, renewal_share_pct=60)
        self.assertEqual(ltl["annual_portfolio_gap"], 216000.0)
        self.assertEqual(ltl["blended_trade_out_pct"], 5.8)

        cap = rent_increase_cap(2000, 5.0, cap_pct=3.0)
        self.assertTrue(cap["exceeds_cap"])
        self.assertEqual(cap["capped_max_rent"], 2060)
        self.assertEqual(csv_safe_cell("=SUM(A1:A2)"), "'=SUM(A1:A2)")


if __name__ == "__main__":
    unittest.main()
