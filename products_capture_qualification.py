"""Read the producer's capture and proof files and run the Products export qualifier.

Run as a program, it reads an export from disk and writes a `capture-bundle-qualification/1`
report as JSON:

    python products_capture_qualification.py --landing DIR --product DIR --tenant-records FILE
        [--session FILE ...] [--session-observations FILE] [--render FILE ...] [--tree NAME]
        [--max-choices N] [--yield-ms MS] [--max-occlusion SHARE] [--centre-share SHARE]
        [--min-goal-gap DEGREES] [--layout-tolerance SHARE] [--output FILE]
        [--workspace KEY --publication KEY --proof-domain DOMAIN_JSON
         --proof-domain-sha256 SHA256 --delivery-proof FILE ...]

`--tenant-records` is a JSON list of the tenant's typed records; `--session-observations` a JSON
list of `tour-session-observation/1` documents, looked up by the digest each names. The program
emits a non-gating JSON observation report and exits 0 on valid input (pass `--fail-on-findings`
if the caller explicitly requests exit 1 when findings stand), or 2 when the arguments or
inputs cannot be read. The program reads only the files it is given and starts no process.
"""

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from managed_ai_information.core.storage import MAX_BYTES
from managed_ai_information.store.selection.domain_selection import DomainSelection

from products_capture_export import REPORT_FORMAT, SECTIONS, Qualification, qualify_export
from products_delivery_fields import DeliveryProof
from products_guided_tour import SESSION_OBSERVATION_FORMAT, SessionOracle
from products_tenant_context import TenantContextError, discover_tenant_context

__all__ = ("REPORT_FORMAT", "SECTIONS", "Qualification", "main", "qualify_export")


def _folder(path: str) -> dict[str, bytes]:
    folder = Path(path)
    if not folder.is_dir():
        raise NotADirectoryError(f"{path} is not a folder")
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def _oracle(path: str | None) -> SessionOracle:
    if path is None:
        return lambda _digest: None
    rows = json.loads(Path(path).read_bytes())
    if not isinstance(rows, list) or not all(isinstance(r, Mapping) for r in rows):
        raise ValueError(f"{path} is not a list of {SESSION_OBSERVATION_FORMAT} documents")
    observed = {str(r.get("capture_sha256")): r for r in rows}
    return observed.get


def _delivery_proof(args: argparse.Namespace) -> DeliveryProof | None:
    scope = (args.workspace, args.publication, args.proof_domain, args.proof_domain_sha256)
    if not (any(scope) or args.delivery_proof):
        return None
    if not all(scope):
        raise ValueError("delivery proof requires --workspace, --publication, --proof-domain and --proof-domain-sha256")
    domain = Path(args.proof_domain).resolve()
    selection = DomainSelection(
        domain.parent, {"domains": [{"path": domain.name, "sha256": args.proof_domain_sha256}]},
    )
    receipts = {}
    for path in args.delivery_proof:
        with Path(path).open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("delivery proof exceeds the Products proof byte limit")
        receipts[sha256(raw).hexdigest()] = raw
    return DeliveryProof(SimpleNamespace(domain_selection=selection), args.workspace, args.publication, receipts)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="products_capture_qualification.py",
        description="Qualify a ProductCaptureBundle/v1 export: product-to-landing visual parity, the Guided Tour's interrupt and resume, and goals on the outer frontier.",
    )
    parser.add_argument("--landing", required=True, help="the landing export folder")
    parser.add_argument("--product", help="the product export folder; without it parity fails closed")
    parser.add_argument("--tenant-records", required=True, help="JSON list of the tenant's typed records")
    parser.add_argument("--session", action="append", default=[], help="a tour-session/1 recording (repeatable)")
    parser.add_argument("--session-observations", help="JSON list of tour-session-observation/1 documents")
    parser.add_argument("--render", action="append", default=[], help="a product-scene/1 measurement of the landing (repeatable)")
    parser.add_argument("--tree", default="site", help="the guide tree the landing plays (default: site)")
    parser.add_argument("--max-choices", type=int, default=3)
    parser.add_argument("--yield-ms", type=float, default=250.0)
    parser.add_argument("--max-occlusion", type=float, default=0.0)
    parser.add_argument("--centre-share", type=float, default=0.25)
    parser.add_argument("--min-goal-gap", type=float, default=30.0, help="degrees")
    parser.add_argument("--layout-tolerance", type=float, default=0.02)
    parser.add_argument("--workspace", help="trusted workspace key for this publication")
    parser.add_argument("--publication", help="trusted publication key")
    parser.add_argument("--proof-domain", help="mounted Products domain manifest used to validate proof")
    parser.add_argument("--proof-domain-sha256", help="trusted digest of the Products domain manifest")
    parser.add_argument("--delivery-proof", action="append", default=[], help="original source or verification bytes (repeatable)")
    parser.add_argument("--fail-on-findings", action="store_true", help="exit 1 when any section reports findings (opt-in caller gate)")
    parser.add_argument("--output", help="write the report here instead of to standard output")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Read an export from disk, emit a typed observation report and return the exit status."""
    args = _parser().parse_args(argv)
    try:
        landing = _folder(args.landing)
        product = _folder(args.product) if args.product else None
        context = discover_tenant_context(json.loads(Path(args.tenant_records).read_bytes()))
        sessions = [Path(p).read_bytes() for p in args.session]
        renders = [Path(p).read_bytes() for p in args.render]
        oracle = _oracle(args.session_observations)
        result = qualify_export(
            landing, product, context, sessions=sessions, oracle=oracle, renders=renders, tree=args.tree,
            max_choices=args.max_choices, yield_ms=args.yield_ms, max_occlusion=args.max_occlusion,
            centre_share=args.centre_share, min_goal_gap_deg=args.min_goal_gap, layout_tolerance=args.layout_tolerance,
            delivery_proof=_delivery_proof(args),
        )
    except (OSError, ValueError, TenantContextError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(result.report(), indent=2, ensure_ascii=False) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 1 if args.fail_on_findings and not result.passed else 0


if __name__ == "__main__":
    raise SystemExit(main())
