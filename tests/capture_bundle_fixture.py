"""The example capture export: the exact bytes a product canvas published, edited and re-pinned on demand.

`examples/capture-bundle` holds a real `ProductCaptureBundle/v1` export as its producer wrote it:
the landing folder (`capture-bundle.json`, `world.json`, `guide.json`, `SHA256SUMS`) and the
product folder (`world.json`, `guide.json`, `SHA256SUMS`), beside the tenant records that name its
product, a `tour-session/1` recording of the landing's tour and that recording's browser
observation. Tests edit documents with `Export.edit` and take the folders from `Export.folders()`,
which re-pins every folder unless a test keeps the old pins, and keeps the bundle's world digest
on the world a test edited unless the test states its own.
"""

import json
import math
import re
from hashlib import sha256
from pathlib import Path

from products_capture_bundle import BUNDLE_FILE, PINS_FILE, WORLD_FILE, bundle_scene, read_bundle, text_digest
from products_tenant_context import discover_tenant_context

ROOT = Path(__file__).resolve().parents[1] / "examples" / "capture-bundle"
_LAST_POINT = re.compile(r"L[-\d.]+,[-\d.]+$")


def raw(*parts: str) -> bytes:
    return ROOT.joinpath(*parts).read_bytes()


def load(*parts: str):
    return json.loads(raw(*parts))


def encode(document, *, compact: bool = False) -> bytes:
    """The bytes a producer writes: the bundle compact on one line, other documents indented."""
    if compact:
        return (json.dumps(document, separators=(",", ":"), ensure_ascii=False) + "\n").encode()
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode()


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def sums(files: dict) -> bytes:
    """A `SHA256SUMS` for a folder, in the producer's layout: sorted names, two spaces."""
    return "".join(f"{text_digest(data)}  {name}\n" for name, data in sorted(files.items()) if name != PINS_FILE).encode()


def context(records=None):
    return discover_tenant_context(load("tenant-records.json") if records is None else records)


def bundle_document() -> dict:
    return load("landing", BUNDLE_FILE)


def read(document: dict):
    """The typed bundle of an edited bundle document."""
    return read_bundle(encode(document, compact=True))


def scene_document(bundle, view: str, *, scale: float = 1.0) -> dict:
    """A `product-scene/1` measurement of a landing that drew the bundle's view exactly, at `scale`."""
    scene = bundle_scene(bundle, view)
    nodes = []
    for node in scene.nodes:
        row = {"id": node.node_id, "kind": node.kind, "box": [round(v * scale, 3) for v in node.box]}
        if node.maturity is not None:
            row["maturity"] = node.maturity
        if node.apex:
            row["apex"] = True
        nodes.append(row)
    return {
        "format": "product-scene/1", "view": view,
        "frame": {"width": round(scene.width * scale), "height": round(scene.height * scale)},
        "nodes": nodes, "edges": [list(e) for e in sorted(scene.edges)],
    }


def on_band(document: dict, angle: float, band: float) -> tuple[float, float]:
    """Where the layout puts a goal at `angle` degrees and `band` across the frontier band."""
    inner, outer, centre = document["frontier"]["inner"], document["frontier"]["outer"], document["centre"]
    rx, ry = inner["rx"] + (outer["rx"] - inner["rx"]) * band, inner["ry"] + (outer["ry"] - inner["ry"]) * band
    a = math.radians(angle)
    return round(centre["x"] + rx * math.cos(a), 1), round(centre["y"] + ry * math.sin(a), 1)


def put_goal(document: dict, index: int, x: float, y: float) -> dict:
    """Move a goal, its trajectory's end and its label to (x, y); its stated angle and band stay."""
    goal = document["info"]["goals"][index]
    goal.update(x=x, y=y)
    goal["trajectory"] = _LAST_POINT.sub(f"L{x:g},{y:g}", goal["trajectory"])
    goal["label"].update(x=min(max(x, 90), 1110), y=min(max(y + 30, 18), 752))
    return goal


class Export:
    """The landing and product folders as exact bytes, editable document by document."""

    def __init__(self) -> None:
        self.landing = {p.name: p.read_bytes() for p in (ROOT / "landing").iterdir()}
        self.product = {p.name: p.read_bytes() for p in (ROOT / "product").iterdir()}

    def edit(self, folder: str, name: str, change) -> "Export":
        files = getattr(self, folder)
        document = json.loads(files[name])
        change(document)
        files[name] = encode(document, compact=name == BUNDLE_FILE)
        return self

    def edit_world(self, change) -> "Export":
        """Edit the world the same way in both folders, as a product re-export would."""
        return self.edit("landing", WORLD_FILE, change).edit("product", WORLD_FILE, change)

    def folders(self, *, repin: bool = True, follow_world: bool = True) -> tuple[dict, dict]:
        if follow_world and BUNDLE_FILE in self.landing and WORLD_FILE in self.landing:
            world = text_digest(self.landing[WORLD_FILE])
            if json.loads(self.landing[BUNDLE_FILE])["world"]["sha256"] != world:
                self.edit("landing", BUNDLE_FILE, lambda b: b["world"].update(sha256=world))
        if repin:
            for files in (self.landing, self.product):
                files[PINS_FILE] = sums(files)
        return dict(self.landing), dict(self.product)
