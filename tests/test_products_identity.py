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
    EDITION_KIND,
    PUBLICATION_KIND,
    IdentityContentError,
    IdentityPin,
    identity_projection,
    resolve_identity,
    seal_document,
)
from products_observer import install_workflows


PACKAGE = Path(__file__).resolve().parents[1]
EXAMPLES = PACKAGE / "examples" / "product-identity"
FIXTURES = json.loads((EXAMPLES / "fixtures.json").read_bytes())
SCOPE = FIXTURES["custody_scope"]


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
            value = overrides[locator]
            return None if value is None else value
        path = EXAMPLES / "custody" / locator
        return path.read_bytes() if path.is_file() else None

    return read


def pin_for(edition_bytes):
    document = json.loads(edition_bytes)
    return IdentityPin(document["product_id"], document["edition"], sha(edition_bytes))


def site_head(projection, mark_body):
    """A site-style renderer: the document head every public page prints."""
    identity = projection["identity"]
    favicon = projection["assets"]["favicon"]
    return "\n".join([
        f"<title>{html.escape(identity['display_name'])}</title>",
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
        "status": projection["claims"]["status.hosted"],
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

    def resolve(self, edition="ostina-edition-2.json", publication="ostina-publication-2.json",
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

    def test_examples_are_immutable_canonical_and_schema_valid(self):
        self.assertIn(EDITION_KIND, self.system.domain_selection.schemas)
        self.assertIn(PUBLICATION_KIND, self.system.domain_selection.schemas)
        for name, pinned in FIXTURES["files"].items():
            with self.subTest(name=name):
                body = example(name)
                self.assertEqual({"bytes": len(body), "sha256": sha(body)}, pinned)
        for name in ("ostina-edition-1.json", "ostina-edition-2.json"):
            document = json.loads(example(name))
            self.assertEqual(encode(document), example(name))
            self.assertEqual(document["identity"]["display_name"], "Ostina")
            self.assertEqual(self.sealed(EDITION_KIND, document), example(name))
        first, second = (json.loads(example(f"ostina-publication-{n}.json")) for n in (1, 2))
        self.assertEqual(self.sealed(PUBLICATION_KIND, second), example("ostina-publication-2.json"))
        self.assertEqual(second["supersedes"], {"sequence": 1, "sha256": sha(example("ostina-publication-1.json"))})
        self.assertEqual(json.loads(example("ostina-edition-2.json"))["predecessor"],
                         {"edition": 1, "sha256": first["edition"]["sha256"]})
        names = {
            case["expect"]["projection"]["identity"][field]
            for case in FIXTURES["cases"] if case["expect"].get("accepted")
            for field in ("display_name", "first_mention")
        }
        self.assertEqual(names, {"Ostina", "Ostina by Oulipoly"})

    def test_one_edition_feeds_two_renderers(self):
        calls = []
        edition_bytes, head = example("ostina-edition-2.json"), example("ostina-publication-2.json")
        release = resolve_identity(
            self.system, pin_for(edition_bytes), edition_bytes, head, sha(head), custody_reader(calls=calls)
        )
        self.assertEqual(sorted(set(calls)), [(SCOPE, "brand/mark.svg"), (SCOPE, "copy/landing-2.json")])
        site_input, console_input = identity_projection(release), identity_projection(release)
        self.assertEqual(site_input, console_input)
        self.assertIsNot(site_input["identity"], console_input["identity"])
        mark = next(asset.body for asset in release.assets if asset.asset_id == "mark")
        page = site_head(site_input, mark)
        header = console_header(console_input)

        edition_sha = sha(edition_bytes)
        self.assertIn("<title>Ostina</title>", page)
        self.assertIn(f'content="{edition_sha}"', page)
        self.assertEqual(header["product"], "Ostina")
        self.assertEqual(header["lockup"], "Ostina by Oulipoly")
        self.assertEqual(header["edition"], edition_sha)
        self.assertEqual(header["mark_sha256"], site_input["assets"]["favicon"]["sha256"])
        self.assertEqual(header["mark_sha256"], sha(mark))
        self.assertIn(html.escape(site_input["claims"]["identity.tagline"]), page)
        self.assertEqual(site_input["capabilities"],
                         ["engine.local-store", "engine.stale-write-refusal", "workspace.shared-hosted"])

        site_input["identity"]["display_name"] = "Changed by one surface"
        self.assertEqual(identity_projection(release)["identity"]["display_name"], "Ostina")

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

    def test_stale_and_unpublished_editions_are_refused(self):
        self.assertRejected("stale-edition", edition="ostina-edition-1.json")
        self.assertRejected("unpublished-edition", publication="ostina-publication-1.json")
        head = json.loads(example("ostina-publication-2.json"))
        for state, reason in (("candidate", "unpublished-edition"), ("withdrawn", "withdrawn-edition")):
            with self.subTest(state=state):
                self.assertRejected(reason, publication_bytes=self.sealed(PUBLICATION_KIND, dict(head, state=state)))
        forged = dict(head, edition={"edition": 2, "sha256": "0" * 64})
        self.assertRejected("changed-content", publication_bytes=self.sealed(PUBLICATION_KIND, forged))
        other = dict(head, product_id="other-product")
        self.assertRejected("product-mismatch", publication_bytes=self.sealed(PUBLICATION_KIND, other))

    def test_missing_content_is_refused(self):
        self.assertRejected("missing-content", overrides={"brand/mark.svg": None})
        self.assertRejected("missing-content", overrides={"copy/landing-2.json": None})
        with self.assertRaises(IdentityContentError) as caught:
            resolve_identity(self.system, pin_for(example("ostina-edition-2.json")), None,
                             example("ostina-publication-2.json"), sha(example("ostina-publication-2.json")),
                             custody_reader())
        self.assertEqual(caught.exception.reason, "missing-content")

        body = json.loads(example("custody/copy/landing-2.json"))
        del body["nodes"]["hosted-status"]
        copy_bytes = encode(body)
        edition_bytes, head = self.reissue(copy_bytes)
        with self.assertRaises(IdentityContentError) as caught:
            resolve_identity(self.system, pin_for(edition_bytes), edition_bytes, head, sha(head),
                             custody_reader({"copy/landing-2.json": copy_bytes}))
        self.assertEqual((caught.exception.reason, caught.exception.subject), ("missing-content", "status.hosted"))

    def test_changed_content_is_refused(self):
        self.assertRejected("changed-content", overrides={"brand/mark.svg": b"<svg/>\n"})
        changed_copy = example("custody/copy/landing-2.json").replace(b"on your machine", b"everywhere")
        self.assertRejected("changed-content", overrides={"copy/landing-2.json": changed_copy})
        original = example("ostina-edition-2.json")
        tampered = original.replace(b"Ostina by Oulipoly", b"Ostina from Oulipoly")
        self.assertRejected("changed-content", edition_bytes=tampered, pin=pin_for(original))
        head = example("ostina-publication-2.json")
        with self.assertRaises(IdentityContentError) as caught:
            resolve_identity(self.system, pin_for(original), original, head.replace(b'"published"', b'"withdrawn"'),
                             sha(head), custody_reader())
        self.assertEqual(caught.exception.reason, "changed-content")
        compact = json.dumps(json.loads(original)).encode()
        self.assertRejected("noncanonical-content", edition_bytes=compact,
                            pin=IdentityPin("ostina", 2, sha(compact)))

    def test_unapproved_copy_and_invalid_bindings_are_refused(self):
        edition = json.loads(example("ostina-edition-2.json"))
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
            IdentityPin("ostina", 0, "0" * 64)

    def publication_for(self, edition_bytes):
        head = json.loads(example("ostina-publication-2.json"))
        head["edition"] = {"edition": json.loads(edition_bytes)["edition"], "sha256": sha(edition_bytes)}
        return self.sealed(PUBLICATION_KIND, head)

    def reissue(self, copy_bytes):
        edition = json.loads(example("ostina-edition-2.json"))
        edition["commercial_copy"][0].update(bytes=len(copy_bytes), sha256=sha(copy_bytes))
        edition_bytes = self.sealed(EDITION_KIND, edition)
        return edition_bytes, self.publication_for(edition_bytes)


if __name__ == "__main__":
    unittest.main()
