"""A mutable copy of the generic product-capture example, re-encoded with honest digests on demand.

Tests change the manifest, scenes, oracle answers or tour documents of `examples/product-capture`
and call `World.encoded()` for the exact bytes, custody reader and oracle the gates take. Digests
in the manifest follow the scene bytes unless a test pins its own; the oracle answers what an
honest product-run observer would see unless a test overrides or removes its answer.
"""

import copy
import json
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from products_capture_fidelity import read_scene, structure_digest
from products_tenant_context import discover_tenant_context

ROOT = Path(__file__).resolve().parents[1] / "examples" / "product-capture"
COMMIT = "5f0c2e9a7d41b8c63e2f90a1d7b4c58e6a3f0d12"
CAPTURE_STEMS = {"information-graph": "capture-information-graph", "task-graph": "capture-task-graph"}
SCENE_STEMS = {"landing-hero": "public-landing-hero", "product-tour": "public-product-tour"}


def load(name: str):
    return json.loads((ROOT / name).read_bytes())


def encode(document) -> bytes:
    return (json.dumps(document, indent=2) + "\n").encode()


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def context():
    return discover_tenant_context(load("tenant-records.json"))


def scene_node(scene: dict, node_id: str) -> dict:
    return next(n for n in scene["nodes"] if n["id"] == node_id)


@dataclass
class World:
    manifest: dict = field(default_factory=lambda: load("manifest.json"))
    scenes: dict = field(default_factory=lambda: {p.stem: json.loads(p.read_bytes()) for p in (ROOT / "scenes").iterdir()})
    oracle_edits: dict = field(default_factory=dict)
    pinned: set = field(default_factory=set)

    def capture(self, capture_id: str) -> dict:
        return next(c for c in self.manifest["captures"] if c["capture_id"] == capture_id)

    def scene_entry(self, scene_id: str) -> dict:
        return next(s for s in self.manifest["scenes"] if s["scene_id"] == scene_id)

    def scene(self, stem: str) -> dict:
        return self.scenes[stem]

    def _observation(self, capture: dict, data: bytes) -> dict:
        scene = read_scene(data)
        return {
            "format": "product-capture-observation/1", "capture_sha256": digest(data), "method": "product-run",
            "commit": capture["commit"], "view": scene.view, "structure_sha256": structure_digest(scene),
            "animation_frames": [a["frames_sha256"] for a in capture["animations"]],
        }

    def encoded(self):
        """The manifest bytes, the custody reader and the oracle, as a host would supply them."""
        manifest = copy.deepcopy(self.manifest)
        custody = {}
        for stem, scene in self.scenes.items():
            data = encode(scene)
            custody[digest(data)] = data
        by_stem = {stem: digest(encode(scene)) for stem, scene in self.scenes.items()}
        oracle = {}
        for entry, stems, key in ((manifest["captures"], CAPTURE_STEMS, "capture_id"), (manifest["scenes"], SCENE_STEMS, "scene_id")):
            for row in entry:
                if row[key] in stems and row[key] not in self.pinned:
                    row["scene_sha256"] = by_stem[stems[row[key]]]
        for capture in manifest["captures"]:
            stem = CAPTURE_STEMS.get(capture["capture_id"])
            if stem is None:
                continue
            observed = self._observation(capture, encode(self.scenes[stem]))
            edit = self.oracle_edits.get(capture["capture_id"], {})
            if edit is not None:
                oracle[capture["scene_sha256"]] = {**observed, **edit}
        return encode(manifest), custody.get, oracle.get
