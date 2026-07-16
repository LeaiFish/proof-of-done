import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
import podlib  # noqa: E402

GATE = ROOT / "hooks" / "gate.py"
PROTECT = ROOT / "hooks" / "protect.py"
POD_CLI = ROOT / "bin" / "pod"


def make_contract(criteria, task="test task", max_attempts=20):
    return {"task": task, "max_attempts": max_attempts, "criteria": criteria}


def crit(cid, verify, desc="a criterion", **kw):
    return {"id": cid, "desc": desc, "verify": verify, **kw}


class PodTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name).resolve()
        (self.project / ".git").mkdir()  # boundary for find_pod_dir
        self.pod = self.project / ".pod"
        self.pod.mkdir()
        self.env = {**os.environ}
        self.env.pop("POD_DISABLE", None)

    def tearDown(self):
        self._tmp.cleanup()

    def write_contract(self, contract):
        (self.pod / "contract.json").write_text(json.dumps(contract), encoding="utf-8")

    def run_hook(self, script, payload, env=None):
        proc = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env or self.env,
            timeout=60,
        )
        out = json.loads(proc.stdout) if proc.stdout.strip() else {}
        return proc.returncode, out

    def stop_payload(self):
        return {"hook_event_name": "Stop", "cwd": str(self.project), "stop_hook_active": False}

    def write_payload(self, file_path, tool="Write"):
        return {
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "tool_input": {"file_path": file_path, "content": "x"},
            "cwd": str(self.project),
        }


class TestContractValidation(PodTestCase):
    def test_valid_contract_loads(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        self.assertEqual(podlib.load_contract(self.pod)["criteria"][0]["id"], "C1")

    def test_rejects_empty_criteria(self):
        self.write_contract(make_contract([]))
        with self.assertRaises(podlib.ContractError):
            podlib.load_contract(self.pod)

    def test_rejects_duplicate_ids(self):
        self.write_contract(make_contract([crit("C1", "true"), crit("C1", "true")]))
        with self.assertRaises(podlib.ContractError):
            podlib.load_contract(self.pod)

    def test_rejects_missing_verify(self):
        self.write_contract(make_contract([{"id": "C1", "desc": "d"}]))
        with self.assertRaises(podlib.ContractError):
            podlib.load_contract(self.pod)


class TestSeal(PodTestCase):
    def test_seal_then_status_sealed(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        podlib.seal(self.pod)
        self.assertEqual(podlib.seal_status(self.pod), "sealed")

    def test_tamper_detected(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        podlib.seal(self.pod)
        self.write_contract(make_contract([crit("C1", "echo weakened")]))
        self.assertEqual(podlib.seal_status(self.pod), "tampered")

    def test_release_unseals(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        podlib.seal(self.pod)
        podlib.release(self.pod)
        self.assertEqual(podlib.seal_status(self.pod), "unsealed")

    def test_find_pod_dir_walks_up(self):
        nested = self.project / "src" / "deep"
        nested.mkdir(parents=True)
        self.assertEqual(podlib.find_pod_dir(nested), self.pod)


class TestGate(PodTestCase):
    def test_inert_without_contract(self):
        code, out = self.run_hook(GATE, self.stop_payload())
        self.assertEqual(code, 0)
        self.assertNotIn("decision", out)

    def test_inert_when_unsealed(self):
        self.write_contract(make_contract([crit("C1", "false")]))
        code, out = self.run_hook(GATE, self.stop_payload())
        self.assertEqual(code, 0)
        self.assertNotIn("decision", out)

    def test_blocks_when_criteria_fail(self):
        self.write_contract(make_contract([crit("C1", "true"), crit("C2", "false")]))
        podlib.seal(self.pod)
        code, out = self.run_hook(GATE, self.stop_payload())
        self.assertEqual(code, 0)
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("C2", out["reason"])
        self.assertNotIn("C1:", out["reason"].split("Keep working:")[1].split("•")[0])

    def test_allows_when_all_pass_and_writes_report(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        podlib.seal(self.pod)
        code, out = self.run_hook(GATE, self.stop_payload())
        self.assertEqual(code, 0)
        self.assertNotIn("decision", out)
        report = (self.pod / "report.md").read_text(encoding="utf-8")
        self.assertIn("PASSED", report)

    def test_budget_exhaustion_allows_with_failed_report(self):
        self.write_contract(make_contract([crit("C1", "false")], max_attempts=2))
        podlib.seal(self.pod)
        code1, out1 = self.run_hook(GATE, self.stop_payload())
        self.assertEqual(out1.get("decision"), "block")
        code2, out2 = self.run_hook(GATE, self.stop_payload())
        self.assertNotIn("decision", out2)  # allowed through
        report = (self.pod / "report.md").read_text(encoding="utf-8")
        self.assertIn("FAILED (budget exhausted)", report)

    def test_tampered_contract_blocks(self):
        self.write_contract(make_contract([crit("C1", "false")]))
        podlib.seal(self.pod)
        self.write_contract(make_contract([crit("C1", "true")]))
        code, out = self.run_hook(GATE, self.stop_payload())
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("seal", out["reason"])

    def test_evidence_written_on_attempt(self):
        self.write_contract(make_contract([crit("C1", "echo hello-evidence && false")]))
        podlib.seal(self.pod)
        self.run_hook(GATE, self.stop_payload())
        log = self.pod / "evidence" / "attempt-001" / "C1.log"
        self.assertIn("hello-evidence", log.read_text(encoding="utf-8"))

    def test_timeout_counts_as_failure(self):
        self.write_contract(make_contract([crit("C1", "sleep 5", timeout=1)]))
        podlib.seal(self.pod)
        code, out = self.run_hook(GATE, self.stop_payload())
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("timed out", out["reason"])

    def test_pod_disable_env(self):
        self.write_contract(make_contract([crit("C1", "false")]))
        podlib.seal(self.pod)
        env = {**self.env, "POD_DISABLE": "1"}
        code, out = self.run_hook(GATE, self.stop_payload(), env=env)
        self.assertEqual(code, 0)
        self.assertNotIn("decision", out)


class TestProtect(PodTestCase):
    def sealed_contract(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        podlib.seal(self.pod)

    def test_denies_contract_write_when_sealed(self):
        self.sealed_contract()
        code, out = self.run_hook(PROTECT, self.write_payload(str(self.pod / "contract.json")))
        self.assertEqual(
            out.get("hookSpecificOutput", {}).get("permissionDecision"), "deny"
        )

    def test_denies_relative_path_too(self):
        self.sealed_contract()
        code, out = self.run_hook(PROTECT, self.write_payload(".pod/contract.json"))
        self.assertEqual(
            out.get("hookSpecificOutput", {}).get("permissionDecision"), "deny"
        )

    def test_allows_before_seal(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        code, out = self.run_hook(PROTECT, self.write_payload(str(self.pod / "contract.json")))
        self.assertEqual(out, {})

    def test_allows_unrelated_files(self):
        self.sealed_contract()
        code, out = self.run_hook(PROTECT, self.write_payload(str(self.project / "main.py")))
        self.assertEqual(out, {})

    def test_ignores_non_write_tools(self):
        self.sealed_contract()
        payload = self.write_payload(str(self.pod / "contract.json"))
        payload["tool_name"] = "Read"
        code, out = self.run_hook(PROTECT, payload)
        self.assertEqual(out, {})


class TestCli(PodTestCase):
    def run_pod(self, *args):
        return subprocess.run(
            [sys.executable, str(POD_CLI), *args],
            capture_output=True,
            text=True,
            cwd=str(self.project),
            env=self.env,
            timeout=60,
        )

    def test_init_seal_status_roundtrip(self):
        (self.pod).rmdir()  # init should create it
        self.assertIn("created", self.run_pod("init").stdout)
        # template contract intentionally fails seal? no — template is valid JSON, sealable
        contract = json.loads((self.project / ".pod" / "contract.json").read_text())
        contract["criteria"][0]["verify"] = "true"
        (self.project / ".pod" / "contract.json").write_text(json.dumps(contract))
        self.assertIn("sealed", self.run_pod("seal").stdout)
        self.assertIn("sealed", self.run_pod("status").stdout)

    def test_verify_exit_codes(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        self.assertEqual(self.run_pod("verify").returncode, 0)
        self.write_contract(make_contract([crit("C1", "false")]))
        self.assertEqual(self.run_pod("verify").returncode, 1)


if __name__ == "__main__":
    unittest.main()


class TestFailClosed(PodTestCase):
    def test_invalid_global_timeout_rejected(self):
        c = make_contract([crit("C1", "true")])
        c["timeout"] = "5m"
        self.write_contract(c)
        with self.assertRaises(podlib.ContractError):
            podlib.load_contract(self.pod)

    def test_gate_internal_error_blocks_not_bypasses(self):
        self.write_contract(make_contract([crit("C1", "true")]))
        podlib.seal(self.pod)
        os.chmod(self.pod, 0o555)  # evidence dir creation will fail
        try:
            code, out = self.run_hook(GATE, self.stop_payload())
        finally:
            os.chmod(self.pod, 0o755)
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("internal error", out["reason"])
