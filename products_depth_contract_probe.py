"""Native obligation payloads for the landing depth contract probe.

The graph publisher uses the source pointers to bind each obligation to the
original specification. Each payload supplies inputs and expected observations
for one independently addressable part of the probe.
"""

PROBE_UNITS = (
    {
        "kind": "interface-contract",
        "title": "Answer labels, provenance and explicit mode transitions",
        "source": ("/implementation_contract/0/implementation",),
        "labels": {
            "replay": "Recorded <date> UTC · replay",
            "inspection": "Recorded <date> UTC · you choose what to inspect",
            "execution": "Your run · receipt <id>",
        },
        "provenance_before_label": ("producer", "input"),
        "label_scope": "every-answer",
        "transition": {"action": "Open the map", "from": "replay", "to": "inspection"},
        "producer": {"inspection": "pinned-graph-only", "execution": "buyer-controlled-runner"},
        "unsupported": {"mode_transition": False, "recovery": "typed-bounded"},
        "reset_key": "Escape",
    },
    {
        "kind": "acceptance-case",
        "title": "Replay and fixture coverage",
        "source": (
            "/implementation_contract/1/implementation",
            "/required_input_acceptance/1",
        ),
        "matrix": {
            "contracts": ("replay", "inspection", "execution"),
            "rows": ("baseline", "A", "B", "unsupported"),
            "motion": ("full", "reduced"),
            "rows_per_fixture": 24,
        },
        "replay_cases": {
            "baseline": {"input": "recorded-blocker", "result": "recorded-answer"},
            "A": {"change": "dependency-subject", "result": "spoken-refusal"},
            "B": {"change": "time-window", "result": "spoken-refusal"},
            "unsupported": {"change": "unsupported-intent", "result": "spoken-refusal"},
        },
        "refusal_requires": ("answer-text", "supported-choices", "recovery"),
    },
    {
        "kind": "acceptance-case",
        "title": "Inspect changed graph subjects",
        "source": ("/implementation_contract/1/implementation",),
        "oracle": {"type": "independent-frozen-adjacency", "resolve": "expected-edge-ids"},
        "inspection_cases": {
            "baseline": {"subject": "Cloud", "blocker": "Infra", "result": "edge"},
            "A": {"subject": "Docs", "blocker": "Build", "result": "edge"},
            "B": {"subject": "known-region-without-blocking-edge", "result": "explicit-empty"},
            "unsupported": {"subject": "missing-entity", "result": "unsupported"},
        },
    },
    {
        "kind": "acceptance-case",
        "title": "Execute changed buyer inputs",
        "source": (
            "/implementation_contract/1/implementation",
            "/required_input_acceptance/2",
        ),
        "exercise": {
            "format": "first-result-exercise/1",
            "owner": "buyer",
            "input": {"field": "batches", "type": "integer"},
            "oracle": {"operation": "multiply", "factor": 3},
            "varies": ("minutes",),
            "invariants": {"rate": 3, "unit": "min"},
        },
        "execution_cases": {
            "baseline": {"batches": 4, "minutes": 12},
            "A": {"batches": 7, "minutes": 21},
            "B": {"batches": 2, "minutes": 6, "control_state": "proposed"},
            "unsupported": {"input": "invalid", "result": "refusal-before-receipt"},
        },
    },
    {
        "kind": "interface-contract",
        "title": "Probe observation and execution receipt",
        "source": ("/implementation_contract/2/implementation",),
        "observation": {
            "required": (
                "contract", "exact_input", "rendered_label", "answer_text", "typed_output_fields",
                "consulted_ids", "focus_before", "focus_after", "surviving_entity_dom_identity",
                "surviving_entity_mark_identity", "model_at_settle", "a11y_at_settle",
                "paint_at_settle", "input_to_readable_latency", "execution_receipt",
            ),
            "latency_clock": "monotonic",
            "cardinality": "one-per-input",
        },
        "execution_receipt": {
            "binds": ("run_id", "exercise_digest", "normalized_input", "produced_output"),
            "run_state": "completed",
            "same_run_retry": "same-receipt",
            "different_accepted_input": "distinct-run",
            "null_for": ("failure", "inspection", "replay"),
        },
    },
    {
        "kind": "test-oracle",
        "title": "Grade independent expectations and observed provenance",
        "source": (
            "/implementation_contract/3/implementation",
            "/required_input_acceptance/0",
        ),
        "assertions": {
            "result": "equals-independent-key",
            "output_fields": "equals-expected-field-set-per-perturbation",
            "moved_fields": "equals-declared-changes",
            "invariants": "all-preserved",
            "independent_of_text": ("focus", "epoch", "identity"),
            "displayed_contract": "equals-observed-contract",
        },
        "qualifiers": {"exercise": "first_result_smells", "attempt": "first_result_report"},
        "attempt_evidence": "exercise-bound-when-applicable",
        "canned_acknowledgement": {
            "fails_contracts": ("inspection", "execution"),
            "perturbations": ("A", "B"),
            "irrelevant_changes": ("timestamp", "receipt"),
        },
        "unqualified": {"stale_graph": "unresolved", "missing_receipt": "failed"},
    },
    {
        "kind": "test-oracle",
        "title": "Qualify each contract under changed input",
        "source": ("/qualification/0",),
        "depends_on": (2, 3, 4, 5),
        "requires": {
            "replay": ("supported-answer", "refusal-and-recovery-for-A-B-unsupported"),
            "inspection": ("named-edge-oracle-for-changes", "empty-distinct-from-unknown"),
            "execution": ("exact-minutes", "valid-independent-receipts", "rate-and-unit-invariant"),
        },
    },
    {
        "kind": "acceptance-case",
        "title": "Qualify negative controls in both motion modes",
        "source": ("/qualification/1",),
        "depends_on": (2, 6),
        "retain": "all-rows-per-fixture",
        "mutations": {
            "constant-output-facade": "input-sensitivity",
            "stale-mirror": "graph-freshness",
            "missing-receipt": "execution-provenance",
            "surviving-node-teardown": "identity",
        },
        "expected": "each-mutation-fails-its-axis",
    },
    {
        "kind": "acceptance-case",
        "title": "Run the probe through the normal UI",
        "source": ("/qualification/2",),
        "depends_on": (1, 3, 4),
        "path": ("question", "type", "open-map-explicitly", "owned-runner"),
        "fresh_input_required": ("inspection", "execution"),
        "saved_good_trace": "fails-input-sensitive-qualification",
    },
)
