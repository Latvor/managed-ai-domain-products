# Continuous graph-coupled journey probing and compounding-cost profiling

Use this procedure to inspect, evolve, and qualify end-to-end user journeys as live directed graphs rather than isolated page screenshots or one-shot static audits.

## Four-stage continuous graph-coupled probing loop

Product design operates through one continuous four-stage graph-coupled loop (`workflow_records.json` family `fam-continuous-journey-probing`):

1. **`ingest-journey-graph` (starting structural hypothesis):** Ingest the directed user-journey graph — steps, decision points, waits, error and recovery edges, and cross-surface hops (`web <-> CLI <-> dashboard <-> IDE/PR`) — together with sibling flow variants and `Product <-> Code` contract seams. Never assume the initial graph is complete.
2. **`probe-and-enrich` (focused single-dimension Product lenses):** Branch independent workers onto **one bounded analytical lens at a time** rather than monolithic multi-dimension checklists:
   - `onboarding-activation`
   - `journey-continuity-recovery`
   - `sibling-flow-symmetry`
   - `cognitive-optical-load`
   - `copy-claim-honesty`
   - `compounding-action-cost`
   Whenever a lens encounters ambiguity, an unmodeled cross-surface hop, or a suspected hidden seam, probe the live surface or implementation directly and ingest every newly discovered edge, failure recovery loop, or contract seam back into the journey graph.
3. **`predict-and-recompose` (Compass branch-and-rejoin on overlap):** Only when two or more lenses or sibling domains (`Product`, `Writing`, `Presentation`, `Code`) overlap on a shared route, copy claim, state seam, or recovery path, trigger a targeted Compass branch-and-rejoin recomposition to surface emergent cross-axis defects and predict intervention consequences. Pair deterministic Tier-0/1 graph profiling with a calibrated runtime-launchable `tier2_calibrated_scout` (for example `gpt-6.2-sol` at `low` effort or `terra` at `medium` effort) under Mechanism A **3-Way Triad `(C_journey, C_graph, C_fidelity)`** (solo `flash_lite` is prohibited).
4. **`validate-and-settle`:** Verify landed changes against predicted journey hazards, end-to-end cost, daily compounding action cost, and structural anomaly absence, refresh the journey graph, and settle receipts cleanly.

## Structural journey-graph and compounding-cost profiler

Validate and profile `products-journey-graph/1` documents (`schemas/products-journey-graph.json`) using `products_journey_profiler.py`:

- **End-to-end journey cost:** Computes step-level and shortest-path cost across cognitive decisions, clicks or context switches, latency waits, silent-failure recovery loops, and explicit cross-surface hop overheads (`web <-> CLI <-> dashboard <-> IDE/PR`).
- **Compounding repeated-action cost:** Evaluates $f_{\text{daily}} \times \text{cost}_{\text{step}}$ for every reachable step so high-frequency actions executed `10` to `200` times per day surface immediately as top compounding hotspots even when a single step looks minor in isolation.
- **Structural anomaly detection:** Flags `dead-end-node`, `unreachable-terminal`, `missing-recovery-path` (silent-failure traps), `unmodeled-surface-hop`, `sibling-flow-asymmetry` across tiers, platforms, providers, or surfaces, and `unverified-product-code-seam` overlaps requiring Compass branch-and-rejoin.

```bash
python -B products_journey_profiler.py profile --journey JOURNEY-GRAPH.json
```

All baseline journey profiling is deterministic, read-only, pure standard library, tenant-agnostic, and exits `0` on valid contracts or `2` on invalid JSON or violated invariants; growth-bounds profiling loads `managed-ai-domain-sdk` under the same exit contract.
