import math
import unittest

from multifamily_rentroll import (
    csv_safe_cell,
    loss_to_lease,
    net_effective_rent,
    rent_increase_cap,
)


class NetEffectiveRentValidationTests(unittest.TestCase):
    def test_valid_cases(self):
        standard = net_effective_rent(2400, 12, free_months=1, upfront_credit=600)
        self.assertEqual(standard["gross_contract_value"], 28800.0)
        self.assertEqual(standard["total_concession"], 3000.0)
        self.assertEqual(standard["net_contract_value"], 25800.0)
        self.assertEqual(standard["net_effective_monthly"], 2150.0)
        self.assertEqual(standard["effective_discount_pct"], 10.4)

        zero_rent = net_effective_rent(0, 12, free_months=0, upfront_credit=0)
        self.assertEqual(zero_rent["net_effective_monthly"], 0.0)
        self.assertEqual(zero_rent["effective_discount_pct"], 0.0)

        full_free = net_effective_rent(2000, 12, free_months=12, upfront_credit=500)
        self.assertEqual(full_free["net_contract_value"], 0.0)
        self.assertEqual(full_free["net_effective_monthly"], 0.0)
        self.assertEqual(full_free["effective_discount_pct"], 100.0)

    def test_rejects_non_positive_lease_months(self):
        for bad_months in (0, -1, -12):
            with self.subTest(lease_months=bad_months):
                with self.assertRaises(ValueError):
                    net_effective_rent(2400, bad_months)

    def test_rejects_invalid_concessions_and_negative_rent(self):
        cases = [
            (-1, 12, 0, 0),
            (2400, 12, -0.5, 0),
            (2400, 12, 13, 0),
            (2400, 12, 0, -100),
        ]
        for base_rent, lease_months, free_months, upfront_credit in cases:
            with self.subTest(
                base_rent=base_rent,
                lease_months=lease_months,
                free_months=free_months,
                upfront_credit=upfront_credit,
            ):
                with self.assertRaises(ValueError):
                    net_effective_rent(
                        base_rent,
                        lease_months,
                        free_months=free_months,
                        upfront_credit=upfront_credit,
                    )

    def test_rejects_non_finite_and_bool_inputs(self):
        bad_values = (math.nan, math.inf, -math.inf, True, False, "2400", None)
        for bad in bad_values:
            with self.subTest(field="base_rent", value=bad):
                with self.assertRaises(ValueError):
                    net_effective_rent(bad, 12)
            with self.subTest(field="lease_months", value=bad):
                with self.assertRaises(ValueError):
                    net_effective_rent(2400, bad)
            with self.subTest(field="free_months", value=bad):
                with self.assertRaises(ValueError):
                    net_effective_rent(2400, 12, free_months=bad)
            with self.subTest(field="upfront_credit", value=bad):
                with self.assertRaises(ValueError):
                    net_effective_rent(2400, 12, upfront_credit=bad)

    def test_rejects_overflow(self):
        with self.assertRaises(ValueError):
            net_effective_rent(1e308, 12)


class AdjacentMathGuardsTests(unittest.TestCase):
    def test_loss_to_lease_zero_rent_and_bad_inputs(self):
        zero_res = loss_to_lease(0, 0, 0, units=0)
        self.assertEqual(zero_res["loss_to_lease_pct"], 0.0)
        self.assertEqual(zero_res["new_lease_trade_out_pct"], 0.0)
        self.assertEqual(zero_res["renewal_trade_out_pct"], 0.0)
        self.assertEqual(zero_res["annual_portfolio_gap"], 0.0)

        for kwargs in (
            {"in_place_rent": -1, "market_rent": 2000, "renewal_offer": 1900},
            {"in_place_rent": 1800, "market_rent": -1, "renewal_offer": 1900},
            {"in_place_rent": 1800, "market_rent": 2000, "renewal_offer": -1},
            {"in_place_rent": 1800, "market_rent": 2000, "renewal_offer": 1900, "units": -5},
            {"in_place_rent": math.nan, "market_rent": 2000, "renewal_offer": 1900},
            {"in_place_rent": 1800, "market_rent": math.inf, "renewal_offer": 1900},
            {"in_place_rent": 1800, "market_rent": 2000, "renewal_offer": -math.inf},
            {"in_place_rent": 1800, "market_rent": 2000, "renewal_offer": 1900, "renewal_share_pct": math.nan},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    loss_to_lease(**kwargs)

    def test_rent_increase_cap_guards(self):
        # Negative increase_pct (rent reduction) remains valid.
        reduction = rent_increase_cap(2000, -2.5, cap_pct=3.0)
        self.assertEqual(reduction["proposed_rent"], 1950)
        self.assertIsInstance(reduction["proposed_rent"], int)
        self.assertEqual(reduction["over_cap_amount"], 0)
        self.assertIsInstance(reduction["over_cap_amount"], int)
        self.assertFalse(reduction["exceeds_cap"])

        for args in (
            (-100, 3.0, 5.0),
            (math.nan, 3.0, 5.0),
            (2000, math.inf, 5.0),
            (2000, 3.0, math.nan),
            (2000, 3.0, math.inf),
            (1e308, 200.0, None),
            (1e308, 100.0),
            (1.5e308, 50.0, 10.0),
            (1e308, 50.0, -150.0),
            (10**308, 100.0),
            (10**308, 50.0, -150.0),
        ):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    rent_increase_cap(*args)


class CsvFormulaNeutralizationTests(unittest.TestCase):
    def test_neutralizes_leading_triggers_and_obfuscations(self):
        dangerous = [
            "=SUM(A1:A2)",
            "+1+1",
            "-1+1",
            "@SUM(1,2)",
            " =cmd",
            "   +2+2",
            "  -cmd|' /C calc'!A0",
            "\t=1",
            "\r=1",
            "\n=1",
            "\tplain",
            "\rplain",
            "\nplain",
            "\ufeff=1",
            "\ufeff\tplain",
            "\x00=1",
            "\x1b+1",
            "\u00a0@SUM(1,2)",
            "\u200b=1",
            "\u3000＝SUM(A1)",
            "＝SUM(A1)",
            "＋1",
            "－1",
            "＠SUM(1,2)",
            " \ufeff\x01＝HYPERLINK(\"http://example.com\")",
        ]
        for raw in dangerous:
            with self.subTest(raw=raw):
                self.assertEqual(csv_safe_cell(raw), f"'{raw}")

    def test_preserves_safe_values(self):
        safe = [
            "",
            "Unit 1A",
            "  Unit 1A",
            "   ",
            "a=b",
            "'=SUM(A1:A2)",
            "1760",
        ]
        for raw in safe:
            with self.subTest(raw=raw):
                self.assertEqual(csv_safe_cell(raw), raw)
        self.assertEqual(csv_safe_cell(1760), "1760")
        self.assertEqual(csv_safe_cell(0), "0")


if __name__ == "__main__":
    unittest.main()
