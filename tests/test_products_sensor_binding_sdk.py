"""The Products sensor binding, converted to the domain SDK form, passes the SDK's own validators.

This needs the domain SDK package, which is not published to an index. Without it the whole module
is skipped and the skip names the missing import module; the conversion itself is asserted in
test_products_sensor_discovery_binding, which runs without the SDK.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _sibling_sources

_sibling_sources.require("managed_ai_domain_sdk")

import products_sensor_discovery_binding as binding
from managed_ai_domain_sdk.manifest import validate_domain_manifest
from managed_ai_domain_sdk.sensor_binding import validate_sensor_binding as sdk_validate_sensor_binding
from test_products_sensor_discovery_binding import DOMAIN_ROOT, _valid_binding


class DomainSdkAlignment(unittest.TestCase):
    def test_converted_bindings_validate_and_the_domain_manifest_passes(self) -> None:
        sdk_doc = binding.to_domain_sdk_sensor_binding(_valid_binding())
        alt = _valid_binding()
        alt["transducer_policy"]["model_floor"] = "observer-b"
        alt["transducer_policy"]["scout"] = {
            "scout_tier": "custom",
            "model_id": "observer-b",
            "effort": "medium",
            "calibration_receipt_sha": "b" * 64,
        }
        alt_sdk = binding.to_domain_sdk_sensor_binding(alt)
        self.assertTrue(sdk_validate_sensor_binding(sdk_doc)["valid"])
        self.assertTrue(sdk_validate_sensor_binding(alt_sdk)["valid"])
        audit = validate_domain_manifest(DOMAIN_ROOT)
        self.assertTrue(audit["passed"], audit.get("errors"))
        self.assertEqual(audit["errors"], [])


if __name__ == "__main__":
    unittest.main()
