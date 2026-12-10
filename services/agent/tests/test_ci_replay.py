import unittest
from copy import deepcopy
from devpilot.ci_replay import compare, ReplayError


def example():
    red = {"run_id": 1, "job_id": 2, "head_sha": "a" * 40, "conclusion": "failure",
           "log": "sample_test: 2 ok\n##[error]FAIL 3 expected isolation\n##[notice]12 passed, 1 failed"}
    green = {"run_id": 4, "job_id": 5, "head_sha": "b" * 40, "conclusion": "success",
             "log": "sample_test: 3 ok\n##[notice]15 passed, 0 failed"}
    return red, green


class ReplayTests(unittest.TestCase):
    def test_comparable_evidence(self):
        red, green = example()
        result = compare("sample_test", red, green)
        self.assertEqual(result["red"]["failures"], [{"assertion": 3, "diagnostic": "expected isolation"}])
        self.assertEqual(result["suite_outcome"], "consistent_with_resolution")
        self.assertEqual(result, compare("sample_test", red, green))
        self.assertEqual(len(result["green"]["excerpt_sha256"]), 64)
        self.assertEqual(result["mode"], "host_excerpt_replay")

    def test_missing_failure(self):
        red, green = example()
        red["log"] = "sample_test: 2 ok\n##[notice]12 passed, 1 failed"
        with self.assertRaises(ReplayError):
            compare("sample_test", red, green)

    def test_wrong_suite(self):
        with self.assertRaises(ReplayError):
            compare("other", *example())

    def test_changed_cardinality(self):
        red, green = example()
        green["log"] = green["log"].replace("3 ok", "4 ok")
        with self.assertRaises(ReplayError):
            compare("sample_test", red, green)

    def test_wrong_conclusion(self):
        red, green = example()
        green["conclusion"] = "failure"
        with self.assertRaises(ReplayError):
            compare("sample_test", red, green)

    def test_reused_identity(self):
        red, green = example()
        for key in ("run_id", "job_id", "head_sha"):
            changed = deepcopy(green)
            changed[key] = red[key]
            with self.subTest(key=key), self.assertRaises(ReplayError):
                compare("sample_test", red, changed)

    def test_duplicate_summary(self):
        red, green = example()
        green["log"] += "\nsample_test: 3 ok"
        with self.assertRaises(ReplayError):
            compare("sample_test", red, green)

    def test_unexpected_log(self):
        red, green = example()
        red["log"] += "\nuntrusted command"
        with self.assertRaises(ReplayError):
            compare("sample_test", red, green)

    def test_invalid_metadata(self):
        red, green = example()
        red["head_sha"] = "main"
        with self.assertRaises(ReplayError):
            compare("sample_test", red, green)

    def test_duplicate_failure(self):
        red, green = example()
        red["log"] += "\n##[error]FAIL 3 duplicated"
        with self.assertRaises(ReplayError):
            compare("sample_test", red, green)


if __name__ == "__main__":
    unittest.main()
