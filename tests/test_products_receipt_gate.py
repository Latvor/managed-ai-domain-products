import copy
import unittest

from synthetic_fixture_data import OPS_EMAIL

from products_receipt_gate import AXES, SCHEMA, tunnel_receipt_smells

PIN = {"namespace": "research", "id": "tunnel-flow", "revision": 2, "sha256": "ab" * 32}
# An illustrative receipt: one fixed UTC hour on one shared delivery surface.
RECEIPT = {
    "schema": SCHEMA,
    "window": {"start": "2026-12-01T21:00:00Z", "end": "2026-12-01T23:00:00Z"},
    "throughput": {"commits": 88, "commits_per_hour": 44.0},
    "quality": {
        "scale": {"min": 0, "max": 1, "meaning": "share of landed commits with a receipt for every required gate"},
        "value": 0.92,
    },
    "cost": {
        "metered": True, "tokens": 3_600_000, "tokens_per_hour": 1_800_000, "usd_per_hour": 24.44,
        "tariff": "standard published per-token rates, uncached input",
    },
    "scope": "Our own work on one workstation, 31 repositories, two fixed UTC hours. Not a customer workload.",
    "method": [
        "Commits counted from locally pushed refs inside the window.",
        "Tokens summed from metered invocation records; cost is the tariff equivalent, not an invoice.",
    ],
    "sources": [PIN],
    "repositories": 31,
}
ORIGIN = "latvor.oulipoly.ai"


def found(receipt, **options):
    return [(s.code, s.detail) for s in tunnel_receipt_smells(receipt, **options)]


def codes(receipt, **options):
    return sorted({s.code for s in tunnel_receipt_smells(receipt, **options)})


def edited(**changes):
    receipt = copy.deepcopy(RECEIPT)
    for path, value in changes.items():
        *parents, leaf = path.split("__")
        node = receipt
        for key in parents:
            node = node[key]
        if value is None:
            del node[leaf]
        else:
            node[leaf] = value
    return receipt


class ReceiptAxesTest(unittest.TestCase):
    def test_four_axis_receipt_passes(self):
        self.assertEqual(AXES, ("throughput", "quality", "cost", "scope"))
        self.assertEqual(found(RECEIPT, customers=["Northwind Freight"], allowed_hosts=[ORIGIN]), [])

    def test_each_missing_axis_is_named(self):
        for field, detail in (
            ("throughput", "no throughput axis"), ("quality", "no quality axis"), ("cost", "no cost axis"),
            ("scope", "no scope note"), ("method", "no methodology notes"),
        ):
            with self.subTest(field=field):
                self.assertEqual(found(edited(**{field: None})), [("receipt-axis-missing", detail)])
        self.assertEqual(codes(edited(method=["  "])), ["receipt-axis-missing"])

    def test_rates_must_agree_with_their_counts_over_the_window(self):
        self.assertEqual(codes(edited(throughput__commits_per_hour=88.0)), ["receipt-axis-invalid"])
        self.assertEqual(codes(edited(cost__tokens_per_hour=3_600_000)), ["receipt-axis-invalid"])
        self.assertEqual(found(edited(throughput__commits_per_hour=44.3)), [])
        self.assertEqual(codes(edited(throughput__commits="88")), ["receipt-axis-invalid"])

    def test_quality_needs_a_declared_scale_and_a_value_on_it(self):
        for change in (
            {"quality__value": 1.2}, {"quality__value": True}, {"quality__scale__meaning": ""},
            {"quality__scale__max": 0}, {"quality__scale": None},
        ):
            with self.subTest(change=change):
                self.assertEqual(codes(edited(**change)), ["receipt-axis-invalid"])

    def test_cost_must_be_metered_and_priced_at_a_named_tariff(self):
        unmetered = found(edited(cost__metered=None))
        self.assertEqual(unmetered, [("receipt-axis-invalid", "cost: tokens are not metered; an estimate is not a receipt")])
        self.assertEqual(codes(edited(cost__tariff=" ")), ["receipt-axis-invalid"])
        self.assertEqual(codes(edited(cost__usd_per_hour=-1)), ["receipt-axis-invalid"])

    def test_window_and_schema_are_checked(self):
        backwards = {"start": "2026-12-01T23:00:00Z", "end": "2026-12-01T21:00:00Z"}
        self.assertEqual(codes(edited(window=backwards)), ["receipt-invalid"])
        self.assertEqual(codes(edited(window={"start": "2026-12-01T21:00:00", "end": "2026-12-01T23:00:00"})), [
            "receipt-invalid"])
        self.assertEqual(codes(edited(schema="measured-pace/1")), ["receipt-invalid"])
        with self.assertRaises(TypeError):
            tunnel_receipt_smells([RECEIPT])

    def test_every_source_is_pinned(self):
        self.assertEqual(codes(edited(sources=[])), ["receipt-source-unpinned"])
        for bad in ({**PIN, "sha256": "abc"}, {**PIN, "revision": 0}, {**PIN, "id": ""}, "tunnel-flow"):
            with self.subTest(bad=bad):
                self.assertEqual(codes(edited(sources=[PIN, bad])), ["receipt-source-unpinned"])


class ReceiptAnonymityTest(unittest.TestCase):
    def test_supplied_customer_names_and_slugs_are_refused_in_any_form(self):
        for text in ("Measured for Northwind Freight.", "Ran on northwind-freight.", "Ran on NORTHWIND_FREIGHT."):
            with self.subTest(text=text):
                smells = found(edited(scope=text), customers=["Northwind Freight"])
                self.assertEqual(smells, [("receipt-customer-leak", "scope names customer 'Northwind Freight'")])
        self.assertEqual(found(edited(scope="Northwindy freight lanes."), customers=["Northwind"]), [])

    def test_tenant_identifiers_are_refused_without_a_supplied_list(self):
        for text in ("Window for tenant: acme.", "customer_id=8812", "Read from tenants/acme-co."):
            with self.subTest(text=text):
                self.assertEqual(codes(edited(scope=text)), ["receipt-customer-leak"])
        self.assertEqual(found(edited(scope="Client-side builds and customer-facing pages, our own work.")), [])

    def test_identifying_fields_may_count_but_never_name(self):
        self.assertEqual(found(edited(repositories=31)), [])
        for value in (["payments-api"], "payments-api", {"payments-api": 12}):
            with self.subTest(value=value):
                self.assertEqual(codes(edited(repositories=value)), ["receipt-identifier-field"])
        nested = edited(throughput__tenant="acme")
        self.assertIn("receipt-identifier-field", codes(nested))

    def test_compound_identifying_fields_non_string_scalars_and_unicode_variants_are_refused(self):
        for extra in (
            {"tenant_id": "acme"},
            {"customerName": "acme"},
            {"account_name": "acme"},
            {"customer": 8812},
            {"tenant_id": 8812},
            {"customers": [8812]},
        ):
            with self.subTest(extra=extra):
                rec = copy.deepcopy(RECEIPT)
                rec.update(extra)
                self.assertIn("receipt-identifier-field", codes(rec, customers=["Northwind Freight"]))

        # NFD, zero-width space, and full-width spellings of customer names must not bypass anonymity.
        for text in (
            "Measured for Northwind\u200b Freight.",
            "Measured for \uff2e\uff4f\uff52\uff54\uff48\uff57\uff49\uff4e\uff44 \uff26\uff52\uff45\uff49\uff47\uff48\uff54.",
            "Measured for Cafe\u0301 Corp.",
        ):
            cust = ["Café Corp"] if "Cafe" in text else ["Northwind Freight"]
            with self.subTest(text=text):
                self.assertIn("receipt-customer-leak", codes(edited(scope=text), customers=cust))

    def test_source_code_and_source_locators_are_refused(self):
        for text in (
            "```\nrun()\n```", "def landings(window):", "const rate = commits / hours;",
            "Counted by src/metrics/flow.py.", "See Home.tsx:157.",
        ):
            with self.subTest(text=text):
                self.assertEqual(codes(edited(method=[text])), ["receipt-code-leak"])
        prose = "Builds ran on Node.js and Python 3.15; rates are per fixed hour."
        self.assertEqual(found(edited(method=[prose])), [])

    def test_contacts_and_off_origin_links_are_refused(self):
        self.assertEqual(codes(edited(method=[f"Ask {OPS_EMAIL}."])), ["receipt-contact-leak"])
        linked = edited(method=[f"Method at https://{ORIGIN}/code/receipts/ and https://ci.example.net/run/9."])
        self.assertEqual(found(linked, allowed_hosts=[ORIGIN]), [("receipt-host-leak", "method[0] links ci.example.net")])



    def test_required_text_full_digest_and_iterable_guards(self):
        # Non-string required text fields (None, []) must not pass via str() coercion.
        self.assertEqual(codes(edited(scope=[])), ["receipt-axis-missing"])
        self.assertEqual(codes(edited(cost__tariff=[])), ["receipt-axis-invalid"])
        self.assertEqual(codes(edited(quality__scale__meaning=[])), ["receipt-axis-invalid"])
        self.assertEqual(codes(edited(sources=[{**PIN, "id": None}])), ["receipt-source-unpinned"])
        # Trailing newline in sha256 must fail fullmatch.
        self.assertEqual(codes(edited(sources=[{**PIN, "sha256": PIN["sha256"] + "\n"}])), ["receipt-source-unpinned"])
        # Bare string customers or allowed_hosts must raise TypeError instead of iterating characters.
        with self.assertRaises(TypeError):
            tunnel_receipt_smells(RECEIPT, customers="Northwind Freight")
        with self.assertRaises(TypeError):
            tunnel_receipt_smells(RECEIPT, allowed_hosts=ORIGIN)

    def test_upper_flat_slug_protocol_relative_punctuation_and_prose_controls(self):
        # Uppercase snake_case and flattened identifying fields.
        for extra in (
            {"TENANT_ID": "acme"}, {"CUSTOMER_NAME": "acme"},
            {"tenantid": "acme"}, {"customername": "acme"}, {"orgname": "acme"},
        ):
            with self.subTest(extra=extra):
                rec = copy.deepcopy(RECEIPT)
                rec.update(extra)
                self.assertIn("receipt-identifier-field", codes(rec))

        # Slug forms with camelCase, space, dot.
        for text in ("tenantId=acme", "customerId: 8812", "tenant id: acme", "tenant.id=acme"):
            with self.subTest(text=text):
                self.assertEqual(codes(edited(scope=text)), ["receipt-customer-leak"])

        # Protocol-relative external link.
        self.assertEqual(codes(edited(method=["See //ci.example.net/run/9."]), allowed_hosts=[ORIGIN]), ["receipt-host-leak"])

        # Punctuated customer name matching.
        for text in ("Measured for Acme Inc.", "Measured for acme-inc."):
            with self.subTest(text=text):
                self.assertEqual(codes(edited(scope=text), customers=["Acme, Inc."]), ["receipt-customer-leak"])

        # Must-pass controls: prose return, non-identifying compound fields, path //, punctuation-only customer, HTTPServer, repo_count.
        rec = edited(
            scope="Our own work; Northwindy lanes with path/a//b.",
            method=["Agents return results on HTTPServer."],
        )
        rec["accounting_method"] = "fixed"
        rec["reporting_window"] = "utc"
        rec["repo_count"] = 31
        self.assertEqual(found(rec, customers=["-", "Northwind"], allowed_hosts=[ORIGIN]), [])


if __name__ == "__main__":
    unittest.main()
