# Product Vision, Evidence, and Delivery

Generalized practices for product direction, frozen builds, independent review, live promotion, landing journeys, and owned findings.

## Practices

- [Product Vision and Direction](practices/product-vision-and-direction.md)
- [Product Builds and Rounds](practices/product-builds-and-rounds.md)
- [Freeze, Sealed Reading and Test](practices/freeze-sealed-reading-and-test.md)
- [Merge to Live](practices/merge-to-live.md)
- [Landing Story and User Journey](practices/landing-story-and-user-journey.md)
- [Gaps and Findings with Owners](practices/gaps-and-findings-with-owners.md)
- [Recursive Sensor Discovery and Orthogonal Product Basis](practices/sensor-discovery-and-orthogonal-basis.md)
- [Continuous Graph-Coupled Journey Probing and Compounding-Cost Profiling](practices/continuous-journey-probing-and-cost-profiling.md)

## Mount and resolve

The [catalogue](catalogue.json) pins the practices and [workflow records](workflow_records.json). Call Coordination's `materialize_domain_store(package_dir, store, expected_domain_sha256=domain_sha256, verified_installer=install_workflows)` with the digest of [domain.json](domain.json) from trusted edition provenance. Import `install_workflows` from the trusted Products runtime. The installer verifies the package and publishes the workflow records together. Each step has exactly one assignee and that role must belong to every family that includes the step. Use Coordination's `WorkflowGraphResolver` to resolve the resulting families.

For an existing native store, use the exact package path and trusted digest that the store already mounts and pass `verified_installer=adopt_workflows`. Adoption checks the complete workflow set, including content and typed edges, and returns the existing head pins when called directly. Missing, divergent, or unexpected workflow records cause a conflict. Adoption writes no workflow records and leaves the descriptor in place, so the previous read-only consumer can reopen the same store. Keep the mounted edition available at its original path. To use a different edition, materialize it into a separate store and retain the predecessor until the consumer has accepted the new binding.

## Read landing journey stages

After mounting the package, call `read_landing_stages(system, records, route, surface, read_body, read_asset)`
from the trusted Products runtime. Pass the bounded set of stage and source records, including their
`evidences` edges. Use the route path and its purpose together. For example, Home is `/` with
`home`, Demos is `/demos` with `demo`, and Pricing is `/pricing` with `plans`. The company page,
legal, authentication and in-product stages have their own surface values. Each returned stage has
all applicable blocking IDs and the verified passage pins. An empty result means no measured stage
was supplied for that route.

The source custody reader returns the exact occurrence and passage body. The asset custody reader
returns the exact occurrence, asset bytes and captured frame width and height. Use `None` for an
unavailable read. The runtime checks the product-build and asset digests and the crop bounds.
Older landing records are still valid and can be read as records. Route assessments use the expanded
stage fields and source editions.

## Project proof records

Mount the Products domain and call `project_proof(system, family, source, source_bytes)` from
`products_proof`. The five families are forecast, receipt, undo, promotion and export. Supply the
original JSON bytes and a source pin with `namespace`, `record_id`, `edition` and `sha256`. For
a native record, use its ID and decimal revision string. For other record formats, use the writer's
immutable edition identifier. The projection carries that pin and fingerprints the exact source
bytes. The caller retains those bytes in the original custody.

New sources supply a `proof` object with the fields they can attest. Its optional
`previous_fingerprint` links to an explicitly supplied earlier fingerprint. A missing link is
unknown. Timestamps with offsets are rendered in UTC. Summaries use one sentence, up to 35 words,
and the Products plain-language rules. Scope accounts for every remaining target. Legacy reads
recognize an explicit forecast match flag and unambiguous event timestamps. Unknown fields are
`null`, including approvals and scope when the source lacks them.

Writers call the same function with `writing=True` to receive warning codes alongside the
projection. A closed forecast with a missing or pending verdict emits
`closed-forecast-without-verdict`. A receipt with a missing actor emits `receipt-without-actor`.
Each source owner decides how to persist the projection and surface its warnings.

## Observe edition changes

Use the Managed AI Information and Managed AI ETL Python libraries in the receiving runtime. Call `read_edition(package_dir, occurrence, domain_sha256)` for each consecutive immutable edition. Use the native occurrence, such as a commit, and the domain digest from the selected edition's provenance. Register a `ProductsObserver` for the receiver and consecutive edition pair via the `managed-ai-integrator/1` inbound observer port.

The observer emits one structural delta for changed, added, and removed package members. A byte-identical edition advances the cursor without an event. An unknown predecessor reports a coverage gap. The receiver can call `publish_reconciliation(system, item, anchor_id)` to publish the change and its open obligation in one replay-safe graph batch. Persist the returned cursor after accepting each event. For a predecessor published before workflow pins were added to the catalogue, provide its independently verified `legacy_workflow_sha256` to `read_edition`.

The package contains portable specifications. Product artifacts, identities, launch receipts, and source custody belong to the consuming workspace.

## Receive game builds and source guidance

Use `products_source_evidence` with the receiver's Information and Products runtime. Construct a
`ReleaseFile` from a source owner's exact scope, release, relative locator and digest. The host
supplies the expected release, a grant check and a custody reader that returns the observed release
and exact bytes. An ungranted file is refused before the reader runs.

`extract_game_project` preserves the legacy game directory descriptor. `read_game_build` checks
the pinned manifest, entry, aggregate digest and every declared build member. Its result covers
build identity and file membership. Gameplay observations require their own producer and proof.

`qualify_passage` verifies an existing Products source passage and can select a narrower inclusive
line range. The returned evidence retains the owner, release, occurrence, authority and digest.
Use `coverage_delta` with the receiver's previous Information view to plan inclusions and explicit
retirements. The receiver publishes each nonempty delta through its own guarded ChangeSet store.
The original passage bytes stay with the source owner. Operational landing coverage requires an
independent served-release pin from the landing owner.

## Resolve product identity editions

A product's names, seller details, display claims, asset digests, capability IDs and approved
commercial-copy references form one immutable `products-identity-edition`. A separate
`products-identity-publication` records whether an edition is a candidate, published or withdrawn,
and which publication it supersedes. Both documents name their source occurrence and the product
workspace that holds the member bytes. The workspace keeps the branded files, the approved copy and
the release-specific claims; this package defines only the contract.

Producers call `seal_document(system, kind, document)` from `products_identity` to validate a
document against the mounted schema and receive its canonical bytes and digest. Consumers call
`resolve_identity(system, pin, edition_bytes, publication_bytes, publication_sha256, read_member)`
with the edition they pinned, the current publication head and a custody reader. The reader takes
the custody scope and a relative locator and returns the exact bytes, or `None` when they are
unavailable. The resolver refuses the edition with an `IdentityContentError` whose `reason` is one of:

- `stale-edition` when the head publishes a newer edition, and `unpublished-edition` or
  `withdrawn-edition` when the pinned edition is not currently published;
- `missing-content` when a member, approved copy or claimed copy node is unavailable;
- `changed-content` when bytes differ from the edition, publication or member digest;
- `unproven-claim` when a demonstrated or attributed claim cites no evidence;
- `noncanonical-content`, `invalid-content`, `product-mismatch` and `unapproved-copy`.

Each display claim in a `products-identity-edition/2` names the served route `path` that prints it,
one of the edition's `routes`, and a `modality`: `demonstrated` is shown from recorded output,
`attributed` is reported by a named source and `planned` is specified and not yet available.
Demonstrated and attributed claims list their `evidence` as exact source occurrences, such as a
graph record at a revision with its envelope digest or a file at a commit; planned claims cite
none. A claim on a route the edition does not list, a planned claim with evidence and duplicate
evidence are `invalid-content`.

Pass the returned release to `identity_projection` and give every surface that same projection, so a
site and a console render one name, one mark and one set of claims from one edition. The projection
carries the claim texts, the `routes`, a `claim_registry` of each claim's `path` and `modality`, and
the `claim_evidence` of every evidenced claim. The registry has the same shape as a site's own
claim registry, so the site can check its rendered claims against the edition. Approved copy
uses the `products-approved-copy/1` document: a `copy_id` and a `nodes` object of node texts.
Commercial terms are referenced by owner, ID, edition and digest; the terms owner verifies them.

`served_claim_drift(projection, served)` compares a projection with what a live origin served. The
`served` argument maps each route path to the claim ids observed on it and their rendered text. The
result lists edition routes nobody observed, registered claims a route did not serve, served claim
ids the edition does not register on that route and served text that differs from approved copy.

[`examples/product-identity`](examples/product-identity/fixtures.json) holds two invented
Rivetrun by Windrow editions, their publications, custody files and replay cases. The first
edition agrees with the fixture route observations. The second adds measured claims and
revises Code page copy. The replay identifies the new claims as unserved and the revised
copy as changed. Each case specifies its inputs, custody overrides and expected result.

## Resolve observed offers and propositions

Construct `MountedDiscovery` with the selected workspace's `products-workspace-mounts`
record pin, a loader for the exact pinned record bytes and the capture occurrences.
The binding declares the role namespaces and points to one `products-portfolio` via
`mounts-portfolio`. The complete portfolio gives its URL, surface, effective interval
and product membership. Its `has-product` edges lead to current product editions.
Those editions point to served routes, permitted endorsements, mark geometry,
positioning rationale, claim measurements, auth configuration and canvas markup.
Every edge pins the target revision and native envelope digest in the role's namespace.

Pass the reader as `mounted` to the public, positioning, brand, auth or canvas gate
or along with the captured markup to `read_landing_stages`. The capture records bind the
markup and any associated asset or auth hops. Candidate cards, product links and
propositions use the captured DOM and span-bound interpretations. The receiver
supplies measured semantic facts with each interpretation. This allows equivalent
wording to match the same measurement. The gates report `drift` for a disagreement
with verified authority and `insufficient-evidence` for a coverage or resolution gap.
Each finding carries the observation, scope and applicable authority pins.

## Discover the tenant context

The gates below are tenant-agnostic: no module keeps a tenant's product names, retired names,
marks, vocabulary, positioning, sign-in platforms or canvas markup. Each workspace states those
facts as typed records in its own mounted domains, and the receiver folds them into one
`TenantContext` with `discover_tenant_context(records)` from `products_tenant_context`. Pass the
bounded set of active records read from the tenant's mounted branding, communication, products
and presentation domains; a typed record published inside a `cw-decision` is read from its
`provenance.domain_record`. The Products domain registers each kind as a schema, so producers
validate records with `system.domain_selection.validate_record` before they publish them.

- `products-living-product`: `product_id`, `display_name`, `aliases`, `status` (`living`,
  `retired` or `rejected`), the `mark_id` it draws, its `enabled_providers` and `evidence`. A
  living product cites at least one exact source occurrence that measured it being served. The
  names of retired and rejected products are refused in reader copy on every surface.
- `products-brand-mark`: a living mark by the SVG `paths` it draws, or a retired mark by its
  `element_ids`, its `names` and the SHA-256 digests (`path_sha256`) of its normalised path data.
- `products-copy-rule`: one `use` with `phrases` (word lists matched as whole words) or
  `patterns`. The uses are `retired-term`, `internal-vocabulary`, `retired-chrome`,
  `retired-positioning`, `internal-id` and `refused-framing`.
- `products-positioning`: the `pillars` a positioned page shows, each a map of facets to the
  patterns that show them.
- `products-auth-profile`: the `identity_platforms` the tenant runs behind, each with the
  `chrome_patterns` its login markup leaves behind, and the `provider_slugs` its sign-in links use.
- `products-canvas-markup`: the `classes` of the tenant's canvas (`root`, `stage`, `layer`,
  `island`, `intent_float`, `zoom`, `connectivity`, `header`) and the `route` that serves it.

Discovery refuses records that do not agree, with a `TenantContextError` whose `reason` is
`invalid-fact`, `duplicate-fact` (a product, mark, pillar, platform or the canvas markup stated
twice), `unproven-product` (living with no evidence) or `unknown-mark` (a living product drawing a
mark that is not a living mark). A gate asked about a product that is not living refuses with
`unknown-product`, and a canvas gate without canvas markup with `missing-canvas-markup`. A
tenant's facts never judge another tenant's surfaces. The compatibility tests use a
fictional tenant's context records.

## Gate product surfaces for buyer smells

Nine gates read captured markup or a published receipt and return `Smell(code, route, detail)`
records in a stable order; an empty result passes. They only parse the text and bytes they are
given: no fetch, script, process or store. Each needs the capture, the facts it is judged against
and, where the judgement depends on the tenant, the discovered `context`.

- `pricing_cadence_smells(catalog, markup, route="/pricing/")` from `products_pricing_gate`. When
  a plan has both `monthly_usd` and `annual_usd`, the page needs one Annual/Monthly control group
  with exactly one selected cadence, or a switch with its checked state. Beside that control it
  shows the saving that `annual_saving` computes from the catalog, as a percent, dollars or months
  free. It also carries both prices for every plan; a hidden alternative or a `data-` value
  counts. A saving the catalog does not support is `annual-discount-mismatch`.
- `canvas_chrome_smells(online, offline, extensions, context=..., domain="products", route=None)`
  from `products_canvas_gate` takes a connected and an offline capture of the tenant's canvas, in
  the markup its canvas record names, and the registered `DomainCanvasExtension` documents. Smells
  are reported under the canvas record's route unless `route` is given. The intent field floats in
  the intent float and draws no words of its own. A connected canvas says nothing about its
  connection. Offline, the canvas is greyscale and shows a retry countdown with a retry control. A
  `?` control opens the guide, which is not drawn until asked. Zoom is two compact glyph controls
  in the zoom group. No chrome control repeats another's name or offers a single choice. The
  tenant's retired chrome copy and retired terms are refused anywhere in the canvas. The named
  domain registers exactly one `domain-canvas-extension/1` whose object kinds sit in its namespace
  and each name hover fields.
- `public_surface_smells(pages, identity, origin=..., context=...)` from `products_surface_gate`
  takes each public route's markup and the `identity` of an `identity_projection`. The identity
  names one of the tenant's living products, or the surfaces are `product-not-living`. A demo chip
  must open a published route, an anchor on its page or a control it names. A chip that is off
  needs a status note beside it. The title names the product and canonical and `og:url` stay on
  the origin. A product route is not linked on the maker's host, and a host carrying the product
  name is the origin. Copy says the product is by its maker. The tenant's retired product names,
  retired terms, internal vocabulary and internal record ids are refused in reader copy; pass
  `evidence_routes` for receipt pages that cite records. A sample or availability note is said once
  where it applies: a short note three times on one page, or a sentence twice, is
  `repeated-disclaimer`. One link label that opens different places is `ambiguous-link-label`.
  Pass `not_found=(route, markup)` for the error template: it carries `noindex`, and if it
  promises every page it links every published route. Pass `parent_pages` captured from the
  maker's site: one of them links to the product origin.
- `brand_mark_smells(pages, assets, context=..., product=...)` from `products_brand_gate` takes
  each public route's markup and the exact bytes of the SVG assets those routes reference, keyed
  by URL path. Every route draws the living mark the product's record names, inline or through a
  referenced asset, and its favicon link resolves to an SVG that draws the same mark. Marks are
  recognised by geometry: `marks_drawn(svg, context)` compares normalised path data with each
  living mark's paths. The tenant's retired marks are refused on pages and in assets by their
  element ids, a reference to those ids, digests of their geometry or their names, and retired
  product names are refused in copy and in asset titles.
- `positioning_smells(pages, context=..., positioned_routes=("/",))` from
  `products_positioning_gate` refuses copy, accessible names, titles or descriptions that match one
  of the tenant's refused framings or retired positioning lines. Each positioned route shows every
  facet of every one of the tenant's positioning pillars.
- `tunnel_receipt_smells(receipt, customers=(), allowed_hosts=(), route="receipt")` from
  `products_receipt_gate` checks a `narrow-tunnel-receipt/1` document: work through one shared
  delivery surface in a fixed, offset-qualified `window`. Throughput gives `commits` and
  `commits_per_hour`; quality a `value` on a declared `scale` with its `meaning`; cost `metered`
  `tokens`, `tokens_per_hour` and `usd_per_hour` at a named `tariff`; and `scope` and `method`
  notes state what the numbers cover. Rates agree with their counts over the window within 1%,
  and every `sources` entry is pinned by namespace, id, revision and SHA-256. The receipt stays
  anonymous: no caller-supplied customer name or slug in any spelling, no tenant or customer
  identifier, no name under an account, customer, organization, repository, tenant or workspace
  field (counts are fine), no source code or source-file locator, no contact address and no link
  off `allowed_hosts`; these are the `receipt-*` smells. Read customer names from the tenant
  registry at run time; never keep them in configuration.
- `auth_surface_smells(pages, origin=..., context=..., product=..., enabled_providers=None,
  hops=None, provider_hosts=(), developer_routes=(), inline_sign_in=True)` from
  `products_auth_gate` checks every user-facing sign-in, sign-up and trial surface: the signed-out
  landing, the signed-in product and its inline sign-in modal. A surface names no retired or
  rejected product name and carries no brand of the tenant's identity platforms in copy, titles or
  asset paths, nor their leftover login chrome. It offers only the providers the product's record
  enables (or the measured `enabled_providers`), however a provider is offered: a "Sign in with"
  phrase, a `data-provider`, a provider path such as `/auth/<slug>` for a slug the tenant's auth
  profile or the enabled providers name, or a `provider=` query. Email, password and passkey are
  the product's own methods. No visible field on a primary sign-in screen asks for a session
  token, API key, bearer or access token, JWT or session id; `developer_routes` are exempt. Every
  form, frame, sign-in control and observed hop stays on `origin`, except the authorization hosts
  of enabled providers in `provider_hosts`, and each chain in `hops` lands back on the origin. With
  `inline_sign_in`, a sign-in, sign-up or trial control outside the modal opens a `dialog` on the
  page, by `aria-controls`, `aria-haspopup="dialog"` or a fragment link, instead of navigating.
- `workshop_scale_smells(overview, guided=None, context=..., route=None, min_workspaces=2)` from
  `products_workshop_gate` reads the tenant's canvas at rest and after one intent-bar question, in
  the markup its canvas record names. The canvas root's `data-zoom` names the semantic zoom level
  (`L0` islands, `L1` capabilities, `L2`, `L3`), each island carries `data-island` and
  `data-workspace`, an island the question points at carries `data-guided="true"`, the intent
  field names the stage it guides with `aria-controls`, and the stage may list the guided keys in
  `data-guides`. At rest the canvas opens at L0 or L1 with islands from at least `min_workspaces`
  workspaces and draws fewer task marks than islands, so one task graph never becomes the primary
  overview. After the question it stays at L0 or L1, lights a strict subset of islands, each of
  which opens in one step, agrees with the stage's `data-guides`, and adds no more than 24 words of
  chrome: it shows the answer on the map.
- `show_tell_smells(pages, context=None)` from the same module checks each page that presents the
  workshop. A page shows the work at least once (an image, figure, video, canvas, table of
  recorded output or, with a `context`, the tenant's live canvas; icons in controls and decoration
  do not count), tells at most 150 words for each thing it shows, and no innermost section tells
  more than 80 words without showing anything.
- `training_surface_smells(online, offline, context=..., route=None)` from `products_training_gate`
  reads the connected and offline captures of a training or evaluation page under the
  `products-training-gate/1` markup contract. Surfaces carry `data-surface` (`bay`, `lineup`,
  `bench`, `parity-matrix`, `evidence-strip`). A number inside a surface is read in its innermost
  `data-value-state` up to that surface; an absent or unknown state counts as `not_measured_yet`,
  and `not_measured_yet`, `not_measurable` or `no_baseline` drawn as zero is a smell. A cell whose
  innermost declared `data-comparable` is anything but `true` is non-comparable: a `data-delta`
  inside it is a smell, and so is a matrix aggregate whose `data-aggregate-of` (`row:<key>` or
  `col:<key>`, matched against the innermost `data-row` or `data-col`) covers it or whose binding is
  absent or unreadable. A Pause control on a run whose innermost `data-checkpointable` is anything
  but `true`, a Promote control outside the `bench` surface, and a `dialog`, `alertdialog` or
  `aria-modal` confirmation of the lineup or a promotion (`data-confirm-for`) are smells. Default
  copy, everything outside `data-focus-detail`, shows no 40 to 64 character hex digest and no raw JSON.
- `signed_out_canvas_smells(artifacts, oracle, context=..., route=None, viewports=DEFAULT_VIEWPORTS,
  min_domains=2)` from `products_signed_out_gate` qualifies the signed-out canvas from the exact
  bytes of `signed-out-capture/2` browser artifacts. Each artifact includes `run`, `route`, `phase`
  (`before` or `after` a question), `signed_in`, `viewport` (`name`, `width`, `height`), `scroll`, the DOM `markup`,
  measured `boxes` (`stage`, `intent` and `islands` by key, as `[x, y, width, height]` in the first
  viewport), the `active_element` id and the `queries` run (`kind` `tour` or `intent`, `start_ms`,
  `end_ms`, and the intent `text`). Each query has an `answer_islands` list of island keys, which
  names the step's targets for a tour and the answer's islands for an intent. Islands carry
  `data-island`, `data-domain` and, once lit, `data-guided="true"`. Given `capture_digest(bytes)`,
  the host's evidence oracle returns an independent `signed-out-observation/1` (`capture_sha256`, `method`, `run`,
  `signed_in`, `viewport`, `visible_islands` and, after the question, `lit_islands`,
  `intent_focused`, `answered` and the intent's independently observed `answer_islands` list) or
  None. Only a `browser` observation of the same bytes counts. Each required viewport needs a
  signed-out, unscrolled run, and every submitted run needs both phases and must qualify. Desktop
  is at least 1024px wide and 600–900px high. Mobile is at most 480px wide and 640–932px high.
  Both captures show graphical islands (an `svg`, `img`, `canvas`, `picture`, `video` or
  `role="img"`) from `min_domains` domains, at least half in view, and the intent field floating over
  the stage in view. Nothing is lit before the question. The intent starts strictly inside the
  tour step and overlaps it for at least 200 ms. After the answer, focus stays in the intent field
  and the lit islands match the intent answer, differ from the overlapping step's targets, and
  form a strict subset of islands with at least one in view. A page that falls back to a text-only
  form or loses its islands fails closed. Artifact order does not affect the returned tuple.

  `viewport-mislabeled` flags dimensions outside the viewport class. `capture-pair-unjoined`
  flags a run missing either phase. `queries-not-simultaneous` flags an intent that starts outside
  the tour step or has less than 200 ms of overlap. `capture-malformed` flags invalid query data,
  including intervals with `end_ms <= start_ms`. `intent-answer-overwritten` flags a lit set that
  differs from the intent answer or an intent answer identical to the overlapping tour targets.
  `oracle-disagrees` includes missing or mismatched oracle answer islands. `capture-format-outdated`
  flags `signed-out-capture/1` evidence, which requires a new capture to qualify.

## Validate landing competence

Three tenant-agnostic validators check what a landing page asks a buyer to believe and do. Each
reads the documents and markup it is given, returns `Smell(code, route, detail)` records in a
stable order and scores trial records deterministically. Generic fixtures live in
[`examples/landing-competence`](examples/landing-competence/).

- `claim_wording_smells(register)` from `products_claim_gate` reads a `conversion-register/1`.
  Each claim is a `peak`, a `projection` or a `check`. A peak is observed in a timed `window`,
  cites pinned `sources` and is worded as a peak, never as what the work typically or steadily
  does. A projection is computed from observed claims in its `basis`, carries no timing of its own
  and is worded as an estimate, never with the verbs of an observation. A check names what was
  `checked`, its `sample` and how many `passed`, prints its sample and is never worded as a
  guarantee. Every claim prints its number, states its `scope` and the workloads it `covers`, and
  does not promise the reader's own result.
- `comprehension_report(trial, registers)` scores a `claim-comprehension-trial/1` of two register
  versions pinned by SHA-256 that share source pins and claim substance, so only the wording
  differs. Blinded readers see one version and answer, per claim, whether the number was observed,
  what was timed (a projection's basis span) and whether their own `workload` is covered. The
  report gives each question's accuracy and median time per version and the version that leads it.
- `first_result_smells(exercise, context=None)` from `products_first_result` reads a
  `first-result-exercise/1`: one `input` the buyer controls with its `sample` value, the
  `starting_conditions`, the `action` steps, the `expected_output` split into fields that vary with
  the input and invariant fields, a `changed_input_check` whose recorded output moves exactly the
  declared varying fields, and a `sample_label`. A portable exercise points at no local machine,
  private address or local file and, with a context, carries none of the tenant's internal ids or
  vocabulary. `first_result_report(exercise_bytes, trial)` scores a `first-result-trial/1` of new
  readers using inputs of their own: whether each reproduced the exercise and named exactly the
  fields where their result differs from the sample.
- `objective_affordance_smells(markup, route="/", context=None, live_routes=None,
  live_capabilities=None)` from `products_goal_affordance` checks that the apex goal input is real.
  The one goal field (`data-goal`, or the tenant canvas intent float) is named beyond its
  placeholder, takes keyboard focus, is enabled, submits from a form and names a live handoff
  target. A preserved example (`data-example`) is a control that shows the goal it hands off,
  names the field it fills and needs a live `data-capability`. A picture of a goal input is
  labelled, holds no control or focus stop and shows no caret, placeholder or typing cue. No other
  element carries a placeholder or is styled as an input that invites typing.
  `objective_handoff_report(trial, viewports=DEFAULT_VIEWPORTS, min_accuracy=1.0)` scores a
  `objective-handoff-trial/1` at every required width: wrong first activations (including hits on the
  static illustration), recovered named results, examples preserved into the handoff and a keyboard
  session that recovers the result. It keeps the fastest route that is accurate at every width.

## Qualify product captures, the guided tour and design metrics

Public interactive scenes replay the real product: they are captured from it, never drawn as
marketing mocks. Three tenant-agnostic modules qualify that from exact bytes, an evidence-oracle
port and the discovered tenant context. Generic fixtures live in
[`examples/product-capture`](examples/product-capture/).

- `capture_fidelity_smells(manifest, read_scene_bytes, oracle, context=..., served_commit=...,
  centre_radius=0.25, frontier=0.6, layout_tolerance=0.05)` from `products_capture_fidelity`
  reads a `product-capture-manifest/1` (typed by `read_manifest` as a `ProductCaptureManifest`).
  It names one of the tenant's living products, the product `edition` commit, the `captures`
  (each a product `commit`, the digest of its `product-scene/1` bytes and the animation
  descriptors recorded in the run: views joined, duration, easing, frame digest and the nodes
  moved, entered and exited) and the public `scenes` (route, the capture replayed, its own scene
  digest, the captured animations it plays and the capture nodes it declares `elided`). A
  `product-scene/1` holds a `view`, its `frame`, `nodes` (`id`, `kind`, `maturity` of
  `established`, `integrated`, `predicted` or `revised`, `apex`, `box`) and `edges`. The custody
  reader returns exact bytes by digest; the oracle returns an independent
  `product-capture-observation/1` (only `method` `product-run` counts, with the `commit`, `view`,
  `structure_sha256` from `structure_digest` and the `animation_frames` it saw play). A scene with
  no capture, or whose capture is missing, changed, unattested, synthetic, stale against the
  served commit or disputed by the oracle, is `scene-unprovenanced`. A scene that invents, drops,
  restyles or re-links nodes is `scene-diverges`, one that moves nodes beyond `layout_tolerance` of
  the frame is `layout-diverges`, and an animation the product run did not record is
  `animation-unprovenanced`. Goals sit out on the outer frontier: a goal within `centre_radius` of
  the frame centre (`horizon_radius` is 0 at the centre and 1 on the edge) is
  `objective-center-pinned`, one inside `frontier` is `objective-not-on-frontier`, one inside the work it
  pulls is `objective-inside-work`, and eliding the apex goal is `objective-elided`. These hold for the
  capture as well as the public scene, so a faithful replay of a centre-pinned product still fails.
- `tour_smells(tour, manifest, max_choices=3)` from `products_guided_tour` reads a `guided-tour/1`
  decision tree: a `root`, the `start_view`, the `targets` it must reach and `nodes` of a `prompt`
  and exactly two `choices`, each going on to a `next` node, steering to a `view` through a
  captured `transition`, or both. Every target is reached within `max_choices` choices, the tree
  has no cycles, orphans, dead ends or dangling nodes, and every view change plays a manifest
  animation from the view the tour is on to the view chosen.
- `tour_session_smells(sessions, tour, manifest, oracle, yield_ms=250, max_occlusion=0.0,
  landmark_kinds=PRIMARY_LANDMARKS)` reads `tour-session/1` browser recordings: the `viewport`,
  the `overlay` boxes of the `tour` panel and the `intent_bar`, the primary `landmarks`
  (neighborhoods, goals, heatmaps, wins and hotspots) and timed `state`, `choice`, `transition`
  and `canvas-input` events. The tour starts at its root, takes choices of its tree and plays the
  transitions they call for. Within `yield_ms` of direct canvas input it pauses and any running
  transition has eased to a stop; while paused it neither chooses nor animates; it resumes at the
  node it paused on. A session that never interrupts or never resumes fails. The overlay stays in
  view and covers at most `max_occlusion` of any primary landmark. The oracle must return a
  `browser` `tour-session-observation/1` of the same bytes that saw the tour yield and resume.
- `design_metric_report(registry, manifest, scenes, observations=None)` from
  `products_design_metrics` measures every metric of a `design-metric-registry/1` on every capture
  (`verified_captures` supplies the scenes). Built-in measures are `movement-clutter-ratio`,
  `transition-continuity` and `goal-frontier-radius`; `observed` metrics, such as a trial's
  smell-spotting clarity, take values supplied per capture. A `candidate` metric is reported
  against its proposed threshold and never gates. A `promoted` metric gates every capture once its
  `validation` holds: at least the registry's `min_samples` (default 20), `agreement` of at least
  `min_agreement` (default 0.7) and a study pinned by namespace, record id, revision and SHA-256;
  short of that it is `metric-promoted-unvalidated` and gates nothing until fixed. The report holds
  the gate smells (`metric-gate-failed`, `metric-unmeasured` and registry smells), the promoted and
  candidate readings and a per-metric summary across captures for promotion decisions.

## Recursive sensor discovery and orthogonal product basis

For automated multi-dimensional semantic transduction over product surfaces, copy checks, and
qualification gates, follow [Recursive Sensor Discovery and Orthogonal Product Basis](practices/sensor-discovery-and-orthogonal-basis.md),
the closed [`products-sensor-binding/1` schema](schemas/products-sensor-binding.json), and
[`products_sensor_discovery_binding.py`](products_sensor_discovery_binding.py). Contracts bind to
the shared `profiling.py sensor-discovery` engine (`plan-delta`, `nyquist-gate`, `harvest-collisions`,
`register-sensor`) while refusing collinearity-blind monolithic checklists (`> 10` dimensions per
prompt), solo `flash_lite` attestation, middle truncation on artifacts exceeding `12,288` bytes,
over-Nyquist `q > 4` quantization, and sensor banks missing an open `C_fidelity` residual channel.

## Continuous graph-coupled journey probing and compounding-cost profiling

Product design runs through a four-stage graph-coupled probing loop (`workflow_records.json` family
`fam-continuous-journey-probing` and [Continuous Graph-Coupled Journey Probing and Compounding-Cost Profiling](practices/continuous-journey-probing-and-cost-profiling.md)):
`ingest-journey-graph -> probe-and-enrich -> predict-and-recompose -> validate-and-settle`.
Focused single-dimension lenses (`onboarding-activation`, `journey-continuity-recovery`,
`sibling-flow-symmetry`, `cognitive-optical-load`, `copy-claim-honesty`, `compounding-action-cost`)
probe ambiguities incrementally and trigger Compass branch-and-rejoin only on cross-axis or
sibling-domain (`Product`, `Writing`, `Presentation`, `Code`) overlaps.

Use [`products_journey_profiler.py`](products_journey_profiler.py) and
[`schemas/products-journey-graph.json`](schemas/products-journey-graph.json) (`products-journey-graph/1`)
to enforce a calibrated `tier2_calibrated_scout` (for example `gpt-6.2-sol` at `low` effort or
`terra` at `medium` effort) Mechanism A 3-Way Triad `(C_journey, C_graph, C_fidelity)`, compute
end-to-end journey cost and cross-surface hops (`web <-> CLI <-> dashboard <-> IDE/PR`), rank
high-frequency compounding daily action costs (`f_daily * cost_step`), and detect dead ends,
missing recovery paths, sibling-flow asymmetries, and unverified `Product <-> Code` contract seams.

## Delivery wins in capture exports

The [capture qualifier](products_capture_qualification.py) takes the landing and product
folders as byte mappings. Supply a `DeliveryProof` with the mounted Products schema, the
trusted workspace and publication keys, and the closed set of original proof documents keyed
by their SHA-256 digests. The command-line entry accepts the same inputs through
`--workspace`, `--publication`, `--proof-domain`, `--proof-domain-sha256`, and a
repeatable `--delivery-proof` file argument.

A `delivery-win/1` pulse identifies the event with `id` and `kind`. Its `anchor` gives
the `view` and `mark_id`, and its `measure.kind` selects `ratio`, `delta`, or
`checks`. The pulse also carries `source`, `claim_kind`, `baseline`, `headline`,
`chip`, and `summary_for_people`. The source pin contains `namespace`, `record_id`,
`edition`, and `sha256`. A positive numeric edition is canonicalized to decimal text.

The issuer binds the receipt's `source_identity` to the first three pin fields. Its
`delivery_event` object copies the event key, kind, workspace, publication, source kind,
anchor, measure, claim kind, baseline and public copy. It includes the verification window
and capability key where applicable. The [event binding function](products_delivery_evidence.py)
defines the exact field names and values. A landed delivery adds a typed `moment` with a
passed verification source and completed check counts. The verification window matches the
event window, which comes from the ratio measure or the pulse's own `window`.

The report gives each pulse's findings and disposition. Delivered pulses can back the wins
overlay, and qualified forecasts can back the anticipation overlay. Either can back the wins
view. A proof-bearing capture that passes parity also provides a read-only
`DeliveryPublication`. Its reader requires the workspace, publication, event key and SHA-256
of the original capture bytes. The host uses the returned `live_claim` as an evidence gate
alongside its own access, freshness and presentation rules.

## Running without the sibling packages

Part of this package imports sibling packages that are not published to an index (listed in
`requirements.txt`). The rest imports none of them and runs on the standard library alone.
`public-edition.json` records, for every production module and every test module, which sibling
import modules it needs, directly or through another module here. A unit test fails when the
record no longer matches the sources, so a new dependency cannot appear unrecorded.

To run what can run, install the pinned test runner and call the edition runner:

    python -m pip install ".[test]"      # or: python -m pip install -r requirements.txt
    python public_edition.py run

`pyproject.toml` carries the licence, the Python version (3.12 or later), the exact pins (the
build backend and the test runner) and the test route. It declares no runtime dependency, because
the part that runs without the siblings needs none, and it cannot pin the siblings, which are not
published to an index. The wheel holds the Python modules; the mountable domain edition is this
source tree.

It runs every test module whose siblings can be imported, and prints each test module it did not
run together with the sibling import modules that are missing. A test that names a sibling only
through `importorskip` runs and skips with the module named. With the siblings on the import path,
`python public_edition.py run --require-all` runs everything and fails if any module was left
out. `python public_edition.py write` regenerates the record after a change.

`python build_subset.py <output-dir>` writes that part as a standalone edition, a tree of its own: the modules and
tests that import no sibling package and every non-code file, with a README that opens with install and test
guidance, and `SUBSET.json` and `SUBSET.txt` naming each omitted file with its reason. The edition is a library and
a set of examples, not a mountable domain: it ships no `domain.json` and no `bindings/binding.json` (the
descriptors are kept as inert reference copies under `reference/full-domain/`), its catalogue lists shipped content
only, and it implements none of the four ports. The build is deterministic, and
`python build_subset.py --identify <dir>` prints the identity of a built tree from its bytes alone. The tree
installs with `python -m pip install ".[test]"` and tests with `python -m pytest`, and holds no import of a
sibling package.

The edition without siblings is a strict subset: it keeps its own modules and tests, and it does
not stand in for the parts that need the siblings. Those need the sibling packages at the
revisions this package is released against.

## License

The source in this repository is released under the MIT License, with Oulipoly LLC as the
copyright holder (see `LICENSE`). Third-party and inherited material keeps its own terms.
