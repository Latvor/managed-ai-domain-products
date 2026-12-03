import copy
import html
import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from coord_ecosystem import materialize_domain_store
from managed_ai_information.core.wire_values import encode, sha
from managed_ai_information.store.system import System

from products_identity import (
    CLAIM_MODALITIES,
    EDITION_KIND,
    PUBLICATION_KIND,
    IdentityContentError,
    IdentityPin,
    ProductIdentityReference,
    identity_projection,
    resolve_identity,
    seal_document,
    served_claim_drift,
)
from products_observer import install_workflows


PACKAGE = Path(__file__).resolve().parents[1]
EXAMPLES = PACKAGE / "examples" / "product-identity"
FIXTURES = json.loads((EXAMPLES / "fixtures.json").read_bytes())
SCOPE = FIXTURES["custody_scope"]
SERVED = json.loads((EXAMPLES / FIXTURES["served"]["observation"]).read_bytes())
LIVE_ROUTES = ["/", "/code/", "/domains/", "/domains/business/"]
GRAPH_HEALTH = sorted(
    claim_id for claim_id in FIXTURES["site_registry"]["claims"] if claim_id.startswith("code-graph-health-")
)


def example(name):
    return (EXAMPLES / name).read_bytes()


def custody_reader(overrides=None, calls=None):
    overrides = overrides or {}

    def read(scope, locator):
        if calls is not None:
            calls.append((scope, locator))
        if scope != SCOPE:
            return None
        if locator in overrides:
            return overrides[locator]
        path = EXAMPLES / "custody" / locator
        return path.read_bytes() if path.is_file() else None

    return read


def pin_for(edition_bytes):
    document = json.loads(edition_bytes)
    return IdentityPin(document["product_id"], document["edition"], sha(edition_bytes))


def served_claims():
    return {path: route["claims"] for path, route in SERVED["routes"].items()}


def site_head(projection, mark_body):
    """A site-style renderer: the document head every public page prints."""
    identity = projection["identity"]
    favicon = projection["assets"]["favicon"]
    return "\n".join([
        f"<title>{html.escape(identity['first_mention'])}</title>",
        f'<meta name="description" content="{html.escape(projection["claims"]["identity.tagline"])}">',
        f'<meta name="author" content="{html.escape(identity["seller"]["legal_name"])}">',
        f'<link rel="icon" type="{favicon["media_type"]}" href="/brand/{favicon["sha256"][:16]}.svg">',
        f'<meta name="product-edition" content="{projection["edition"]["sha256"]}">',
        f"<!-- mark {len(mark_body)} bytes -->",
    ])


def console_header(projection):
    """A console-style renderer: the signed-in header and support panel."""
    identity = projection["identity"]
    return {
        "lockup": identity["first_mention"],
        "product": identity["display_name"],
        "seller": identity["seller"]["legal_name"],
        "support": identity["seller"]["contact"],
        "mark_sha256": projection["assets"]["mark"]["sha256"],
        "mission": projection["claims"]["identity.maker-mission"],
        "edition": projection["edition"]["sha256"],
    }


class ProductsIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        store = Path(temp.name) / "products"
        expected = sha256((PACKAGE / "domain.json").read_bytes()).hexdigest()
        materialize_domain_store(
            PACKAGE, store, expected_domain_sha256=expected, verified_installer=install_workflows
        )
        cls.system = System(store)
        cls.addClassCleanup(cls.system.close)

    def resolve(self, edition="rivetrun-edition-2.json", publication="rivetrun-publication-2.json",
                *, edition_bytes=None, publication_bytes=None, overrides=None, pin=None):
        edition_bytes = example(edition) if edition_bytes is None else edition_bytes
        head = example(publication) if publication_bytes is None else publication_bytes
        return resolve_identity(
            self.system, pin or pin_for(edition_bytes), edition_bytes, head, sha(head),
            custody_reader(overrides),
        )

    def assertRejected(self, reason, **kwargs):
        with self.assertRaises(IdentityContentError) as caught:
            self.resolve(**kwargs)
        self.assertEqual(caught.exception.reason, reason)
        return caught.exception

    def sealed(self, kind, document):
        return seal_document(self.system, kind, document)[0]

    def projection(self, n):
        return identity_projection(self.resolve(f"rivetrun-edition-{n}.json", f"rivetrun-publication-{n}.json"))

    def test_shared_identity_uses_separate_seller_and_mark_pins(self):
        def external(origin, name, digit):
            return {
                "origin_instance": origin, "record_id": name, "revision": 1,
                "sha256": digit * 64, "body_sha256": "a" * 64,
            }

        release = self.resolve()
        ref = {
            "format": "products-identity-reference/1",
            "product": {
                "product_id": release.pin.product_id, "edition": release.pin.edition,
                "sha256": release.pin.sha256, "publication_sha256": release.publication_sha256,
            },
            "seller": external("commercial-issuer", "seller-1", "b"),
            "mark": external("visual-issuer", "mark-1", "c"),
        }
        binding = ProductIdentityReference.from_dict(self.system, ref)
        self.assertEqual(binding.to_dict(), ref)
        projection = binding.project(release)
        self.assertEqual(projection["reference"], ref)
        self.assertEqual(set(projection["identity"]), {"display_name", "first_mention", "maker", "maker_site"})

        # Changing the seller or mark pin is independent of the product edition and lockup.
        new_seller = dict(ref["seller"], revision=2, sha256="d" * 64)
        new_mark = dict(ref["mark"], revision=2, sha256="e" * 64)
        for change in ({"seller": new_seller}, {"mark": new_mark}):
            revised = ProductIdentityReference.from_dict(self.system, dict(ref, **change))
            new_projection = revised.project(release)
            self.assertEqual(new_projection["identity"], projection["identity"])
            self.assertEqual(new_projection["reference"], dict(ref, **change))
        with self.assertRaisesRegex(ValueError, "distinct edition origins"):
            ProductIdentityReference.from_dict(self.system, dict(ref, mark=ref["seller"]))
        with self.assertRaisesRegex(ValueError, "does not match"):
            binding.project(self.resolve("rivetrun-edition-1.json", "rivetrun-publication-1.json"))
        stale = ProductIdentityReference.from_dict(
            self.system, dict(ref, product=dict(ref["product"], publication_sha256="0" * 64))
        )
        with self.assertRaisesRegex(ValueError, "does not match"):
            stale.project(release)

    def test_examples_are_immutable_canonical_and_schema_valid(self):
        self.assertIn(EDITION_KIND, self.system.domain_selection.schemas)
        self.assertIn(PUBLICATION_KIND, self.system.domain_selection.schemas)
        on_disk = sorted(
            p.relative_to(EXAMPLES).as_posix() for p in EXAMPLES.rglob("*")
            if p.is_file() and p.name != "fixtures.json"
        )
        self.assertEqual(sorted(FIXTURES["files"]), on_disk)
        for name, pinned in FIXTURES["files"].items():
            with self.subTest(name=name):
                body = example(name)
                self.assertEqual({"bytes": len(body), "sha256": sha(body)}, pinned)
        for name in ("rivetrun-edition-1.json", "rivetrun-edition-2.json"):
            document = json.loads(example(name))
            self.assertEqual(encode(document), example(name))
            self.assertEqual(document["format"], "products-identity-edition/2")
            self.assertEqual(document["identity"]["display_name"], "Rivetrun")
            self.assertEqual(self.sealed(EDITION_KIND, document), example(name))
        first, second = (json.loads(example(f"rivetrun-publication-{n}.json")) for n in (1, 2))
        self.assertEqual(self.sealed(PUBLICATION_KIND, second), example("rivetrun-publication-2.json"))
        self.assertEqual(second["supersedes"], {"sequence": 1, "sha256": sha(example("rivetrun-publication-1.json"))})
        self.assertEqual(json.loads(example("rivetrun-edition-2.json"))["predecessor"],
                         {"edition": 1, "sha256": first["edition"]["sha256"]})
        names = {
            case["expect"]["projection"]["identity"][field]
            for case in FIXTURES["cases"] if case["expect"].get("accepted")
            for field in ("display_name", "first_mention")
        }
        self.assertEqual(names, {"Rivetrun", "Rivetrun by Windrow"})

    def test_one_edition_feeds_two_renderers(self):
        calls = []
        edition_bytes, head = example("rivetrun-edition-2.json"), example("rivetrun-publication-2.json")
        release = resolve_identity(
            self.system, pin_for(edition_bytes), edition_bytes, head, sha(head), custody_reader(calls=calls)
        )
        self.assertEqual(sorted(set(calls)), [
            (SCOPE, "brand/favicon.svg"), (SCOPE, "brand/mark.svg"), (SCOPE, "copy/business.json"),
            (SCOPE, "copy/code-2.json"), (SCOPE, "copy/domains.json"), (SCOPE, "copy/home.json"),
        ])
        site_input, console_input = identity_projection(release), identity_projection(release)
        self.assertEqual(site_input, console_input)
        self.assertIsNot(site_input["identity"], console_input["identity"])
        self.assertIsNot(site_input["claim_registry"], console_input["claim_registry"])
        mark = next(asset.body for asset in release.assets if asset.asset_id == "mark")
        page = site_head(site_input, mark)
        header = console_header(console_input)

        edition_sha = sha(edition_bytes)
        self.assertIn("<title>Rivetrun by Windrow</title>", page)
        self.assertIn(f'content="{edition_sha}"', page)
        self.assertEqual(header["product"], "Rivetrun")
        self.assertEqual(header["lockup"], "Rivetrun by Windrow")
        self.assertEqual(header["edition"], edition_sha)
        self.assertEqual(header["mark_sha256"], sha(mark))
        self.assertEqual(site_input["assets"]["favicon"]["sha256"], sha(example("custody/brand/favicon.svg")))
        self.assertIn(html.escape(site_input["claims"]["identity.tagline"]), page)
        self.assertEqual(header["mission"], site_input["claims"]["identity.maker-mission"])
        self.assertEqual(site_input["capabilities"], [
            "engine.local-store", "engine.stale-write-refusal", "workspace.shared-hosted", "graph.health-measured",
        ])

        site_input["identity"]["display_name"] = "Changed by one surface"
        site_input["claim_registry"]["code-lede"]["modality"] = "demonstrated"
        again = identity_projection(release)
        self.assertEqual(again["identity"]["display_name"], "Rivetrun")
        self.assertEqual(again["claim_registry"]["code-lede"]["modality"], "planned")

    def test_contract_fixture_cases_replay(self):
        cases = {case["id"]: case for case in FIXTURES["cases"]}
        self.assertEqual({case["finding"] for case in cases.values()}, {"C05", "C06"})
        for ident, case in cases.items():
            with self.subTest(case=ident):
                overrides = {
                    locator: None if value is None else value["utf8"].encode()
                    for locator, value in case["custody_overrides"].items()
                }
                expect = case["expect"]
                if expect.get("accepted"):
                    release = self.resolve(case["edition"], case["publication"], overrides=overrides)
                    self.assertEqual(identity_projection(release), expect["projection"])
                else:
                    error = self.assertRejected(
                        expect["rejected"], edition=case["edition"],
                        publication=case["publication"], overrides=overrides,
                    )
                    self.assertEqual(error.subject, expect["subject"])

    def test_claim_registry_matches_the_site_registry(self):
        for n in (1, 2):
            with self.subTest(edition=n):
                projection = self.projection(n)
                registry = projection["claim_registry"]
                self.assertEqual(projection["routes"], LIVE_ROUTES)
                self.assertEqual(set(registry), set(projection["claims"]))
                self.assertEqual({entry["path"] for entry in registry.values()}, set(LIVE_ROUTES))
                for claim_id, entry in registry.items():
                    self.assertIn(entry["modality"], CLAIM_MODALITIES)
                    cited = bool(projection["claim_evidence"].get(claim_id))
                    self.assertEqual(cited, entry["modality"] != "planned", claim_id)
                self.assertEqual(
                    {k for k, v in registry.items() if v["path"] == "/"}, {"identity.tagline", "identity.maker-mission"}
                )
        site = {k: v for k, v in self.projection(2)["claim_registry"].items() if v["path"] != "/"}
        self.assertEqual(site, FIXTURES["site_registry"]["claims"])
        self.assertEqual(len(GRAPH_HEALTH), 6)

    def test_graph_health_claims_cite_their_receipts(self):
        projection = self.projection(2)
        registry, evidence = projection["claim_registry"], projection["claim_evidence"]
        commit = FIXTURES["site_registry"]["commit"]
        bundle = {
            "scope": "git:windrow-sample-site",
            "occurrence": f"{commit}:apps/site/src/content/code-showcase/graph-health.json",
        }
        demonstrated = [k for k in GRAPH_HEALTH if registry[k]["modality"] == "demonstrated"]
        self.assertEqual(demonstrated, [
            "code-graph-health-labels", "code-graph-health-maintenance", "code-graph-health-measured",
            "code-graph-health-miss", "code-graph-health-qualified",
        ])
        self.assertEqual(registry["code-graph-health-lede"]["modality"], "planned")
        for claim_id in demonstrated:
            with self.subTest(claim=claim_id):
                rows = evidence[claim_id]
                self.assertEqual({k: rows[0][k] for k in ("scope", "occurrence")}, bundle)
                self.assertGreaterEqual(len(rows), 2)
                for row in rows[1:]:
                    self.assertRegex(row["occurrence"], r"^records/[A-Za-z0-9_-]+@[1-9][0-9]*$")
                    self.assertRegex(row["scope"], r"^windrow-[a-z-]+$")
        labels = evidence["code-graph-health-labels"][1:]
        self.assertEqual(len(labels), 4)
        self.assertTrue(all(row["occurrence"].startswith("records/gh13-case-") for row in labels))
        self.assertTrue(set(map(json.dumps, evidence["code-graph-health-miss"])) <=
                        set(map(json.dumps, evidence["code-graph-health-qualified"])))
        self.assertNotIn("code-graph-health-measured", self.projection(1)["claim_registry"])

    def test_live_edition_matches_the_served_routes(self):
        self.assertEqual(SERVED["origin"], "https://rivetrun.windrow.example")
        self.assertEqual(sorted(SERVED["routes"]), LIVE_ROUTES)
        live = served_claim_drift(self.projection(1), served_claims())
        self.assertEqual(live, {
            "unobserved_routes": [], "unserved": [], "unregistered": [], "changed": [], "aligned": True,
        })
        successor = served_claim_drift(self.projection(2), served_claims())
        self.assertFalse(successor["aligned"])
        self.assertEqual(successor["unserved"], [["/code/", claim_id] for claim_id in GRAPH_HEALTH
                                                 if claim_id != "code-graph-health-lede"])
        self.assertEqual(successor["unregistered"], [])
        self.assertEqual({path for path, _ in successor["changed"]}, {"/code/"})
        for name, expected in FIXTURES["served"]["drift"].items():
            with self.subTest(edition=name):
                n = json.loads(example(name))["edition"]
                self.assertEqual(served_claim_drift(self.projection(n), served_claims()), expected)

    def test_served_drift_names_unobserved_misplaced_and_changed_claims(self):
        projection = self.projection(1)
        served = served_claims()
        del served["/domains/"]
        served["/code/"] = dict(served["/code/"], **{"domains-lead": "moved"})
        served["/code/"]["code-lede"] = "Rewritten on the page."
        del served["/domains/business/"]["business-chip-2"]
        served["/pricing/"] = {"pricing-lede": "Not judged."}
        drift = served_claim_drift(projection, served)
        self.assertEqual(drift["unobserved_routes"], ["/domains/"])
        self.assertEqual(drift["unserved"], [["/domains/business/", "business-chip-2"]])
        self.assertEqual(drift["unregistered"], [["/code/", "domains-lead"]])
        self.assertEqual(drift["changed"], [["/code/", "code-lede"]])
        self.assertFalse(drift["aligned"])

    def test_claim_modality_and_route_rules_are_enforced(self):
        edition = json.loads(example("rivetrun-edition-2.json"))
        index = {claim["claim_id"]: i for i, claim in enumerate(edition["display_claims"])}

        def variant(mutate):
            document = copy.deepcopy(edition)
            mutate(document)
            return document

        def strip(claim_id):
            return lambda d: d["display_claims"][index[claim_id]].update(evidence=[])

        def cite(claim_id):
            row = edition["display_claims"][index["code-graph-health-miss"]]["evidence"][0]
            return lambda d: d["display_claims"][index[claim_id]].update(evidence=[row])

        def doubled(claim_id):
            rows = edition["display_claims"][index[claim_id]]["evidence"]
            return lambda d: d["display_claims"][index[claim_id]].update(evidence=rows + rows[:1])

        cases = (
            ("unproven-claim", "code-graph-health-measured", strip("code-graph-health-measured")),
            ("unproven-claim", "identity.tagline", strip("identity.tagline")),
            ("invalid-content", "code-graph-health-lede", cite("code-graph-health-lede")),
            ("invalid-content", "code-graph-health-miss", doubled("code-graph-health-miss")),
            ("invalid-content", "code-lede",
             lambda d: d["display_claims"][index["code-lede"]].update(path="/pricing/")),
            ("invalid-content", "duplicate route", lambda d: d["routes"].append("/code/")),
        )
        for reason, subject, mutate in cases:
            with self.subTest(subject=subject, reason=reason):
                edition_bytes = self.sealed(EDITION_KIND, variant(mutate))
                head = self.publication_for(edition_bytes)
                with self.assertRaises(IdentityContentError) as caught:
                    resolve_identity(self.system, pin_for(edition_bytes), edition_bytes, head, sha(head),
                                     custody_reader())
                self.assertEqual((caught.exception.reason, caught.exception.subject), (reason, subject))
        for mutate in (
            lambda d: d["display_claims"][0].update(modality="proven"),
            lambda d: d["display_claims"][0].update(path="/code"),
            lambda d: d["display_claims"][0].pop("evidence"),
            lambda d: d.pop("routes"),
            lambda d: d.update(format="products-identity-edition/1"),
        ):
            with self.subTest(schema=True), self.assertRaises(ValueError):
                seal_document(self.system, EDITION_KIND, variant(mutate))

    def test_stale_and_unpublished_editions_are_refused(self):
        self.assertRejected("stale-edition", edition="rivetrun-edition-1.json")
        self.assertRejected("unpublished-edition", publication="rivetrun-publication-1.json")
        head = json.loads(example("rivetrun-publication-2.json"))
        for state, reason in (("candidate", "unpublished-edition"), ("withdrawn", "withdrawn-edition")):
            with self.subTest(state=state):
                self.assertRejected(reason, publication_bytes=self.sealed(PUBLICATION_KIND, dict(head, state=state)))
        forged = dict(head, edition={"edition": 2, "sha256": "0" * 64})
        self.assertRejected("changed-content", publication_bytes=self.sealed(PUBLICATION_KIND, forged))
        other = dict(head, product_id="other-product")
        self.assertRejected("product-mismatch", publication_bytes=self.sealed(PUBLICATION_KIND, other))

    def test_missing_content_is_refused(self):
        self.assertRejected("missing-content", overrides={"brand/mark.svg": None})
        self.assertRejected("missing-content", overrides={"brand/favicon.svg": None})
        self.assertRejected("missing-content", overrides={"copy/code-2.json": None})
        with self.assertRaises(IdentityContentError) as caught:
            resolve_identity(self.system, pin_for(example("rivetrun-edition-2.json")), None,
                             example("rivetrun-publication-2.json"), sha(example("rivetrun-publication-2.json")),
                             custody_reader())
        self.assertEqual(caught.exception.reason, "missing-content")

        body = json.loads(example("custody/copy/code-2.json"))
        del body["nodes"]["code-graph-health-miss"]
        copy_bytes = encode(body)
        edition_bytes, head = self.reissue(copy_bytes)
        with self.assertRaises(IdentityContentError) as caught:
            resolve_identity(self.system, pin_for(edition_bytes), edition_bytes, head, sha(head),
                             custody_reader({"copy/code-2.json": copy_bytes}))
        self.assertEqual((caught.exception.reason, caught.exception.subject),
                         ("missing-content", "code-graph-health-miss"))

    def test_changed_content_is_refused(self):
        self.assertRejected("changed-content", overrides={"brand/mark.svg": b"<svg/>\n"})
        changed_copy = example("custody/copy/code-2.json").replace(b"One miss.", b"No misses.")
        self.assertNotEqual(changed_copy, example("custody/copy/code-2.json"))
        self.assertRejected("changed-content", overrides={"copy/code-2.json": changed_copy})
        original = example("rivetrun-edition-2.json")
        tampered = original.replace(b"Rivetrun by Windrow", b"Rivetrun from Windrow")
        self.assertRejected("changed-content", edition_bytes=tampered, pin=pin_for(original))
        head = example("rivetrun-publication-2.json")
        with self.assertRaises(IdentityContentError) as caught:
            resolve_identity(self.system, pin_for(original), original, head.replace(b'"published"', b'"withdrawn"'),
                             sha(head), custody_reader())
        self.assertEqual(caught.exception.reason, "changed-content")
        compact = json.dumps(json.loads(original)).encode()
        self.assertRejected("noncanonical-content", edition_bytes=compact,
                            pin=IdentityPin("rivetrun", 2, sha(compact)))

    def test_unapproved_copy_and_invalid_bindings_are_refused(self):
        edition = json.loads(example("rivetrun-edition-2.json"))
        pending = copy.deepcopy(edition)
        pending["commercial_copy"][0]["approval"]["state"] = "pending"
        duplicate = copy.deepcopy(edition)
        duplicate["capabilities"].append("engine.local-store")
        escaping = copy.deepcopy(edition)
        escaping["assets"][0]["locator"] = "brand/../../secret.svg"
        for reason, document in (("unapproved-copy", pending), ("invalid-content", duplicate),
                                 ("invalid-content", escaping)):
            with self.subTest(reason=reason):
                edition_bytes = self.sealed(EDITION_KIND, document)
                head = self.publication_for(edition_bytes)
                with self.assertRaises(IdentityContentError) as caught:
                    resolve_identity(self.system, pin_for(edition_bytes), edition_bytes, head, sha(head),
                                     custody_reader())
                self.assertEqual(caught.exception.reason, reason)
        bad = copy.deepcopy(edition)
        bad["capabilities"] = ["Not An Id"]
        with self.assertRaises(ValueError):
            seal_document(self.system, EDITION_KIND, bad)
        with self.assertRaises(ValueError):
            IdentityPin("rivetrun", 0, "0" * 64)

    def publication_for(self, edition_bytes):
        head = json.loads(example("rivetrun-publication-2.json"))
        head["edition"] = {"edition": json.loads(edition_bytes)["edition"], "sha256": sha(edition_bytes)}
        return self.sealed(PUBLICATION_KIND, head)

    def reissue(self, copy_bytes):
        edition = json.loads(example("rivetrun-edition-2.json"))
        entry = next(row for row in edition["commercial_copy"] if row["copy_id"] == "code")
        entry.update(bytes=len(copy_bytes), sha256=sha(copy_bytes))
        edition_bytes = self.sealed(EDITION_KIND, edition)
        return edition_bytes, self.publication_for(edition_bytes)


if __name__ == "__main__":
    unittest.main()
