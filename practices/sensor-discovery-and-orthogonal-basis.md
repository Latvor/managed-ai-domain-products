# Recursive sensor discovery and orthogonal product basis

Use this procedure when binding product surface qualification gates, route copy checks, and capture fidelity checks to automated semantic transducers through the shared `profiling.py sensor-discovery` engine (`products-sensor-binding/1`).

## Orthogonal basis and collinearity guard

Product surface checks span distinct observability tiers:

- **Tier 0 (deterministic static and structural, `$0` model cost):** DOM, SVG path, pricing arithmetic, route-surface, and compiled regex or token checks (`products_*_gate.py`).
- **Tier 1 (bounded local semantic transducers):** atomic product-copy, claim-modality, CTA-clarity, and implicit-contract checks that cannot be decided by static structure alone.
- **Tier 2 (cross-surface or relational analysis):** multi-route, cross-domain (`Products` composed with `Business` or `Media`), and live-served verification.

Collinearity-blind monolithic checklists that bundle more than `10` unsplit dimensions into one small-model prompt are prohibited. Partition product checks into bounded orthogonal channels and audit empirical redundancy through Stage-2 correlation analysis rather than assuming checklist length equals independent rank.

## Content-addressed chunking and model floor (`plan-delta`)

Every Tier-1 product transducer run binds to `profiling.py sensor-discovery plan-delta`:

- **Content-addressed key:** `(anchor_id, chunk_index, chunk_blob_hash, sensor_version, policy_context_sha)` so unchanged product surfaces and unchanged policy contexts reuse cached attestations in $O(\Delta)$.
- **No-Middle-Truncation Law:** surface artifacts exceeding `12,288` bytes (`12 KB`) must be split into contiguous overlapping chunks (default `1,024`-byte overlap) with verified 100% byte coverage. Head+tail truncation and summary pre-compression are prohibited.
- **Model-Floor and Batch-Density Laws:** Tier-1 transduction requires a calibrated runtime-launchable `tier2_calibrated_scout` model (for example `gpt-6.2-sol` at `low` effort or `terra` at `medium` effort, bound to a 64-hex `calibration_receipt_sha`) under Mechanism A (`A_direct_triad`, `A_direct_triad_with_repo_invariants`, or `mechanism_a`). Solo `flash_lite` attestation is prohibited. Batch density is capped at `<= 10` items for product surfaces and `<= 5` items for code seams. Contracts align directly with `domain-sdk-sensor-binding/1`: the projection binds the product-surface cap as the SDK's normalized `batch_policy` (`limit` and `default_size`), so the SDK never receives an unbound batch policy.

## Corollary 8.1 Nyquist quantization and lifecycle (`nyquist-gate`)

Calibrate every Tier-1 channel on order-reversed replicates via `profiling.py sensor-discovery nyquist-gate`:

- Single-run normalized replicate jitter $\hat{\sigma}$ caps discrete ordinal resolution at $q \le q^* = \lfloor (2\hat{\sigma})^{-1} \rfloor$ and never above `q = 4` for Tier-1 semantic channels.
- Automatic lifecycle dispositions:
  - `compile_to_tier0`: $\hat{\sigma} = 0.0$ and quadratic-weighted $\kappa_w = 1.0$ (compile downward to deterministic Tier-0 at `$0` model cost).
  - `retain_q4`: $\hat{\sigma} \le 0.125$ and max absolute correlation $|r| \le 0.85$.
  - `cap_q3_or_split`: $0.125 < \hat{\sigma} \le 0.25$ and $|r| \le 0.85$.
  - `prune_noisy_collinear`: $\hat{\sigma} > 0.25$ or $|r| > 0.85$.

## Stage-3 fiber-collision harvesting and Stage-5 registration

Fixed sensor banks suffer fiber collapse whenever two product surfaces share a near-identical sensor projection ($\|f(x) - f(y)\| \le \delta_f$) yet diverge in real qualification outcome ($\mathrm{outcome}(x) \neq \mathrm{outcome}(y)$). Pair every Tier-1 bank with an open-ended faithfulness residual (`C_fidelity` with `open_residual: true`) and close the loop through:

1. `profiling.py sensor-discovery harvest-collisions` to surface outcome-divergent collision pairs and residual witness clusters.
2. `profiling.py sensor-discovery register-sensor` to register newly compiled Tier-0 or Tier-1 sensors `g` into an immutable `sensor-registry/1` (`f' = (f, g)`) and plan incremental execution with zero re-runs of cached channels.

## Callable binding verifier

```bash
python -B products_sensor_discovery_binding.py check-catalogue --catalogue catalogue.json --domain domain.json
python -B products_sensor_discovery_binding.py validate --binding PRODUCTS-SENSOR-BINDING.json
```

All validation is read-only, pure standard library, tenant-agnostic, and exits `0` on valid contracts or `2` on invalid JSON or violated invariants.
