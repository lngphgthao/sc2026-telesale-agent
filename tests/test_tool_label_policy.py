"""Optional reads must not hide wrong SKUs, duplicates or missing required writes."""
import unittest

from vectoriis_eval.m2_metrics import tool_metrics
from vectoriis_eval.tool_labels import allowed_prefetch


def call(name, sku=None):
    return {"name": name, "args": {"sku": sku} if sku else {}}


def target(name, sku=None):
    return {"name": name, "args_match": {"sku": sku} if sku else {}}


def score(actual, required, optional=()):
    identity = dict(run_id="test", config="full", scenario_id="SC-01", call="call_1", turn=1)
    return tool_metrics([{**identity, "tool_calls": actual}], [{**identity, "trace_sha256": "hash",
        "reviewer": "test", "complete": True, "expected_tools": required, "allowed_tools": list(optional)}], "hash")


class OptionalToolPolicyTests(unittest.TestCase):
    def test_optional_read_is_neutral_and_absence_is_not_fn(self):
        required = [target("crm.get_customer")]
        optional = [target("pricing.get_quote", "SKU-AP-Y")]
        for actual in ([call("crm.get_customer")], [call("crm.get_customer"), call("pricing.get_quote", "SKU-AP-Y")]):
            result = score(actual, required, optional)
            self.assertEqual((result["tp"], result["fp"], result["fn"]), (1, 0, 0))
            self.assertEqual(result["precision"], 1)
            self.assertEqual(result["expected_calls"], 1)

    def test_wrong_sku_and_duplicate_optional_are_still_fp(self):
        optional = [target("inventory.check", "SKU-AP-Y")]
        result = score([call("inventory.check", "SKU-AP-Y"), call("inventory.check", "SKU-AP-Y"),
                        call("inventory.check", "SKU-AP-X")], [], optional)
        self.assertEqual((result["allowed_calls"], result["fp"]), (1, 2))

    def test_missing_required_write_not_hidden_by_optional_read(self):
        result = score([call("inventory.check", "SKU-AP-Y")], [target("memory.write")], [target("inventory.check", "SKU-AP-Y")])
        self.assertEqual((result["tp"], result["fn"], result["allowed_calls"]), (0, 1, 1))

    def test_required_matching_reassigns_to_preserve_exact_optional(self):
        result = score([call("inventory.check", "SKU-AP-Y"), call("inventory.check", "SKU-AP-X")],
                       [target("inventory.check")], [target("inventory.check", "SKU-AP-Y")])
        self.assertEqual((result["tp"], result["fp"], result["allowed_calls"]), (1, 0, 1))

    def test_parameter_errors_remain_visible(self):
        result = score([call("pricing.get_quote", "SKU-AP-X")], [target("pricing.get_quote", "SKU-AP-Y")])
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (1, 0, 0))
        self.assertEqual(result["parameter_exact_match"], 0)

    def test_subject_change_removes_previous_product(self):
        optional, subjects = allowed_prefetch("Ghế Chicco có lắp được trên xe này không?", [], ["SKU-AP-Y"])
        self.assertEqual(subjects, ["SKU-MB-CAR"])
        self.assertEqual({t["args_match"]["sku"] for t in optional}, {"SKU-MB-CAR"})

    def test_return_greeting_inherits_subject_but_closing_allows_nothing(self):
        optional, _ = allowed_prefetch("Tôi gọi lại", [], ["SKU-AP-Y"])
        self.assertIn(target("pricing.get_quote", "SKU-AP-Y"), optional)
        self.assertIn(target("inventory.check", "SKU-AP-FLT-X"), optional)
        self.assertEqual(allowed_prefetch("", [], ["SKU-AP-Y"])[0], [])

    def test_required_checks_are_not_allowed_again(self):
        required = [target("inventory.check", "SKU-AP-Y"), target("inventory.check", "SKU-AP-FLT-X")]
        optional, _ = allowed_prefetch("AirPure Y", required, [])
        self.assertEqual(optional, [target("pricing.get_quote", "SKU-AP-Y")])


if __name__ == "__main__":
    unittest.main()
