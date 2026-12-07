import unittest
from decimal import Decimal

from products_pricing_gate import annual_saving, cadence_plans, pricing_cadence_smells

# The plan catalog's priced shape: two free plans, three plans with both cadences, one quoted.
CATALOG = {
    "format": "plan-catalog/1",
    "plans": [
        {"plan": "local", "monthly_usd": 0, "annual_usd": 0},
        {"plan": "free", "monthly_usd": 0, "annual_usd": 0},
        {"plan": "individual", "monthly_usd": 19, "annual_usd": 190},
        {"plan": "team", "monthly_usd": 129, "annual_usd": 1290},
        {"plan": "business", "monthly_usd": 379, "annual_usd": 3790},
        {"plan": "enterprise", "monthly_usd": None, "annual_usd": None},
    ],
}

RADIO_TOGGLE = """
<div class="cadence">
  <div role="radiogroup" aria-label="Billing">
    <button type="button" role="radio" aria-checked="false">Monthly</button>
    <button type="button" role="radio" aria-checked="true">Annual</button>
  </div>
  <span class="badge">Save 17%</span>
</div>"""

CARDS = """
<article><h2>Solo</h2><p class="m" hidden>$19 per month</p><p class="a">$190 per year</p></article>
<article><h2>Team</h2><p class="m" hidden>$129 per month</p><p class="a">$1,290 per year</p></article>
<article><h2>Business</h2><p class="m" hidden>$379 per month</p><p class="a">$3,790 per year</p></article>"""


def page(toggle=RADIO_TOGGLE, cards=CARDS, footer=""):
    return (
        "<!doctype html><html><head><title>Pricing · Latvor</title></head><body><main>"
        f"<h1>Plans</h1>{toggle}{cards}</main><footer>{footer}</footer></body></html>"
    )


def codes(smells):
    return sorted({s.code for s in smells})


class AnnualSavingTest(unittest.TestCase):
    def test_saving_is_computed_from_catalog_prices(self):
        saving = annual_saving("individual", 19, 190)
        self.assertEqual(saving.saved_usd, Decimal(38))
        self.assertEqual((saving.percent, saving.percent_floor), (17, 16))
        self.assertEqual(saving.months_free, Decimal(2))
        self.assertEqual(annual_saving("odd", "10.00", "100.80").months_free, None)

    def test_no_saving_when_a_year_is_not_cheaper_or_prices_are_not_prices(self):
        for monthly, annual in ((10, 120), (10, 130), (0, 0), (None, 100), (True, 10), (-5, 10), (10, "x")):
            self.assertIsNone(annual_saving("p", monthly, annual), (monthly, annual))

    def test_cadence_plans_keep_only_plans_charging_for_both_cadences(self):
        self.assertEqual(
            [p[0] for p in cadence_plans(CATALOG)], ["individual", "team", "business"],
        )
        with self.assertRaisesRegex(TypeError, "plans list"):
            cadence_plans({"plans": "none"})
        with self.assertRaisesRegex(TypeError, "object"):
            cadence_plans({"plans": [7]})


class PricingCadenceGateTest(unittest.TestCase):
    def test_radio_toggle_with_computed_saving_and_both_prices_passes(self):
        self.assertEqual(pricing_cadence_smells(CATALOG, page()), ())

    def test_label_for_radio_inputs_and_other_true_saving_forms_pass(self):
        toggle = """
        <fieldset><legend>Billing</legend>
          <input type="radio" id="m" name="cadence"><label for="m">Pay monthly</label>
          <input type="radio" id="y" name="cadence" checked><label for="y">Pay yearly</label>
          <p>{}</p>
        </fieldset>"""
        for claim in ("2 months free", "Save $38 on Solo", "Save 16%", "17% off"):
            with self.subTest(claim=claim):
                self.assertEqual(pricing_cadence_smells(CATALOG, page(toggle.format(claim))), ())

    def test_switch_naming_annual_billing_passes(self):
        toggle = """
        <div class="cadence"><span>Monthly</span>
          <label><input type="checkbox" role="switch" checked> Bill annually</label>
          <em>two months free</em></div>"""
        self.assertEqual(pricing_cadence_smells(CATALOG, page(toggle)), ())

    def test_catalog_without_dual_cadence_needs_no_toggle(self):
        catalog = {"plans": [{"plan": "free", "monthly_usd": 0, "annual_usd": 0}, {"plan": "x", "monthly_usd": 9}]}
        self.assertEqual(pricing_cadence_smells(catalog, "<p>Free</p>"), ())

    def test_monthly_only_page_is_refused_for_toggle_saving_and_annual_prices(self):
        cards = "".join(f"<article><p>${m} per month</p></article>" for m in (19, 129, 379))
        smells = pricing_cadence_smells(CATALOG, page(toggle="", cards=cards))
        self.assertEqual(codes(smells), ["annual-discount-missing", "annual-price-missing", "cadence-toggle-missing"])
        self.assertEqual(len([s for s in smells if s.code == "annual-price-missing"]), 3)
        self.assertTrue(all(s.route == "/pricing/" for s in smells))
        self.assertIn("17%", next(s.detail for s in smells if s.code == "annual-discount-missing"))

    def test_printed_cadence_words_without_a_control_are_a_static_toggle(self):
        static = '<p class="cadence"><span>Monthly</span> / <span>Annual</span> <span>Save 17%</span></p>'
        self.assertEqual(codes(pricing_cadence_smells(CATALOG, page(static))), ["cadence-toggle-static"])

    def test_links_and_disabled_buttons_are_not_a_toggle(self):
        links = '<nav><a href="?c=monthly">Monthly</a> <a href="?c=annual">Annual</a> Save 17%</nav>'
        disabled = (
            '<div><button aria-pressed="true">Monthly</button>'
            '<button aria-pressed="false" disabled>Annual</button> Save 17%</div>'
        )
        for toggle in (links, disabled):
            with self.subTest(toggle=toggle):
                self.assertEqual(codes(pricing_cadence_smells(CATALOG, page(toggle))), ["cadence-toggle-static"])

    def test_toggle_must_expose_exactly_one_selected_cadence(self):
        stateless = "<div><button>Monthly</button><button>Annual</button> Save 17%</div>"
        both = '<div><button aria-pressed="true">Monthly</button><button aria-pressed="true">Annual</button> Save 17%</div>'
        switch = '<div>Monthly <span role="switch" tabindex="0">Annual</span> Save 17%</div>'
        for toggle in (stateless, both, switch):
            with self.subTest(toggle=toggle):
                self.assertEqual(codes(pricing_cadence_smells(CATALOG, page(toggle))), ["cadence-toggle-state"])

    def test_saving_the_catalog_does_not_support_is_refused(self):
        smells = pricing_cadence_smells(CATALOG, page(RADIO_TOGGLE.replace("17%", "20%")))
        self.assertEqual(codes(smells), ["annual-discount-mismatch", "annual-discount-missing"])
        self.assertIn("percent 20", smells[0].detail)
        smells = pricing_cadence_smells(CATALOG, page(footer="Save 40% when you pay for three years."))
        self.assertEqual(codes(smells), ["annual-discount-mismatch"])

    def test_decimal_saving_percents_are_parsed_and_compared_at_printed_precision(self):
        for valid in ("Save 16.7%", "16.7% off", "Save 16.6%", "Save 16.67%"):
            with self.subTest(valid=valid):
                self.assertEqual(
                    pricing_cadence_smells(CATALOG, page(RADIO_TOGGLE.replace("Save 17%", valid))),
                    (),
                )
        for invalid in ("Save 99.9%", "99.9% off", "Save 16.5%", "Save 100%"):
            with self.subTest(invalid=invalid):
                smells = pricing_cadence_smells(CATALOG, page(RADIO_TOGGLE.replace("Save 17%", invalid)))
                self.assertEqual(codes(smells), ["annual-discount-mismatch", "annual-discount-missing"])
        footer_smells = pricing_cadence_smells(CATALOG, page(footer="Save 99.9% on annual billing."))
        self.assertEqual(codes(footer_smells), ["annual-discount-mismatch"])

    def test_saving_shown_away_from_the_toggle_is_detached(self):
        toggle = RADIO_TOGGLE.replace('<span class="badge">Save 17%</span>', "")
        smells = pricing_cadence_smells(CATALOG, page(toggle, footer="<p>Save 17% on annual plans.</p>"))
        self.assertEqual(codes(smells), ["annual-discount-detached"])

    def test_one_missing_annual_price_names_its_plan(self):
        cards = CARDS.replace("$1,290 per year", "billed yearly")
        smells = pricing_cadence_smells(CATALOG, page(cards=cards))
        self.assertEqual([(s.code, s.detail.split()[0]) for s in smells], [("annual-price-missing", "team")])

    def test_monthly_equivalent_and_data_values_count_as_prices(self):
        cards = (
            '<article data-monthly="19" data-annual="190">$15.83</article>'
            '<article><p>$129 per month</p><p>$108 a month, billed yearly</p></article>'
            '<article data-prices="379 3790"></article>'
        )
        self.assertEqual(pricing_cadence_smells(CATALOG, page(cards=cards)), ())

    def test_claimed_saving_without_any_discount_is_refused(self):
        catalog = {"plans": [{"plan": "flat", "monthly_usd": 10, "annual_usd": 120}]}
        cards = "<p>$10 per month</p><p>$120 per year</p>"
        self.assertEqual(pricing_cadence_smells(catalog, page(RADIO_TOGGLE.replace("Save 17%", ""), cards)), ())
        smells = pricing_cadence_smells(catalog, page(cards=cards))
        self.assertEqual(codes(smells), ["annual-discount-mismatch"])

    def test_results_are_deterministic_and_ordered(self):
        markup = page(toggle="", cards="")
        first = pricing_cadence_smells(CATALOG, markup, route="/plans/")
        self.assertEqual(first, pricing_cadence_smells(CATALOG, markup, route="/plans/"))
        self.assertEqual(list(first), sorted(first))
        self.assertTrue(all(s.route == "/plans/" for s in first))

    def test_markup_must_be_text(self):
        with self.assertRaises(TypeError):
            pricing_cadence_smells(CATALOG, b"<p></p>")


if __name__ == "__main__":
    unittest.main()
