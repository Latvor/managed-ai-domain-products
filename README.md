# Product Vision, Evidence, and Delivery

Generalized practices for product direction, frozen builds, independent review, live promotion, landing journeys, and owned findings.

## Practices

- [Product Vision and Direction](practices/product-vision-and-direction.md)
- [Product Builds and Rounds](practices/product-builds-and-rounds.md)
- [Freeze, Sealed Reading and Test](practices/freeze-sealed-reading-and-test.md)
- [Merge to Live](practices/merge-to-live.md)
- [Landing Story and User Journey](practices/landing-story-and-user-journey.md)
- [Gaps and Findings with Owners](practices/gaps-and-findings-with-owners.md)

## Mount and resolve

Mount [domain.json](domain.json) with Managed AI Information. The [catalogue](catalogue.json) pins the practices and [workflow records](workflow_records.json). In a store that mounts the selected domain, call `install_workflows(system, package_dir, domain_sha256)`. This verifies the workflow bytes and typed edges before publishing the records together. Use Coordination's WorkflowGraphResolver to resolve the resulting families.

## Observe edition changes

Use the Managed AI Information and Managed AI ETL Python libraries in the receiving runtime. Call `read_edition(package_dir, occurrence, domain_sha256)` for each consecutive immutable edition. Use the native occurrence, such as a commit, and the domain digest from the selected edition's provenance. Register a `ProductsObserver` for the receiver and consecutive edition pair via the `managed-ai-integrator/1` inbound observer port.

The observer emits one structural delta for changed, added, and removed package members. A byte-identical edition advances the cursor without an event. An unknown predecessor reports a coverage gap. The receiver can call `publish_reconciliation(system, item, anchor_id)` to publish the change and its open obligation in one replay-safe graph batch. Persist the returned cursor after accepting each event. For a predecessor published before workflow pins were added to the catalogue, provide its independently verified `legacy_workflow_sha256` to `read_edition`.

The package contains portable specifications. Product artifacts, identities, launch receipts, and source custody belong to the consuming workspace.
