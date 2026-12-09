import base64
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import unittest
from uuid import uuid4

from devpilot.github_read import PILOT_REPOSITORY
from devpilot.pilot_handoff import PilotHandoff
from devpilot.pilot_receipt import ReceiptDenied, verify_pilot_receipt
from devpilot.sandbox import SandboxRequest, SandboxOperation


class PilotReceiptTests(unittest.TestCase):
    def setUp(self):
        self.base, self.tree, self.head = "a"*40, "b"*40, "c"*40
        raw = b"synthetic fixture patch"
        self.digest = sha256(raw).hexdigest()
        self.handoff = PilotHandoff(
            SandboxRequest(uuid4(), PILOT_REPOSITORY, self.base,
                           SandboxOperation.VALIDATE_PATCH, proposal_digest="d"*64),
            self.digest, base64.b64encode(raw).decode("ascii"),
        )
        repo = {"full_name": PILOT_REPOSITORY}
        self.run = dict(id=100, run_attempt=1, repository=repo, head_repository=repo,
                        path=".github/workflows/devpilot-pilot.yml", head_branch="main",
                        head_sha=self.base, event="workflow_dispatch",
                        status="completed", conclusion="success")
        def job(name, id, steps):
            return dict(name=name, id=id, run_id=100, run_attempt=1, head_sha=self.base,
                        status="completed", conclusion="success",
                        steps=[dict(name=s, conclusion="success") for s in steps])
        self.jobs = [
            job("verify", 101, ["Stage the patch for verification",
                                "Verify sandbox controls and test the staged tree offline"]),
            job("publish", 102, ["Reconstruct the tested patch",
                                 "Publish the matching tree as a draft PR"]),
        ]
        self.pr = dict(number=14, draft=True,
                       base=dict(repo=repo, ref="main"),
                       head=dict(repo=repo, ref=f"devpilot/patch-{self.base[:12]}-{self.digest[:16]}",
                                 sha=self.head))
        self.commit = dict(sha=self.head, tree={"sha":self.tree}, parents=[{"sha":self.base}])
        self.log = "\n".join(
            f"2026-12-06T16:41:43.0Z   {prefix}_{suffix}: {value}"
            for prefix in ("TESTED", "STAGED")
            for suffix, value in (("BASE", self.base), ("TREE", self.tree),
                                  ("PATCH", self.digest), ("KIND", "exported"))
        ) + f"\n2026-12-06T16:41:49.0Z https://github.com/{PILOT_REPOSITORY}/pull/14\n"

    def verify(self, **overrides):
        args = dict(handoff=self.handoff, run_id=100, run=self.run, jobs=self.jobs,
                    publish_job_id=102, publish_log=self.log, pull_request=self.pr,
                    commit=self.commit)
        args.update(overrides)
        return verify_pilot_receipt(**args)

    def test_verified_receipt_and_current_draft_state(self):
        result = self.verify()
        self.assertEqual((result.run_id, result.publish_job_id, result.pull_request), (100,102,14))
        self.assertEqual((result.base_sha, result.patch_sha256, result.tested_tree, result.published_commit),
                         (self.base,self.digest,self.tree,self.head))
        self.assertTrue(result.draft)
        self.pr["draft"] = False
        self.assertFalse(self.verify().draft)

    def test_rejects_wrong_run_identity_attempt_or_result(self):
        for key, value in (("id", 999), ("run_attempt", 2), ("head_sha", "f"*40),
                           ("event", "pull_request"), ("head_branch", "feature"),
                           ("path", ".github/workflows/other.yml"), ("conclusion", "failure"),
                           ("repository", {"full_name":"other/repo"})):
            with self.subTest(key=key), self.assertRaises(ReceiptDenied):
                self.verify(run=dict(self.run, **{key:value}))

    def test_rejects_job_failure_skip_and_attempt_mismatch(self):
        for key, value in (("conclusion", "failure"), ("run_id", 999),
                           ("head_sha","f"*40), ("run_attempt",2)):
            jobs = deepcopy(self.jobs)
            jobs[1][key] = value
            with self.subTest(key=key), self.assertRaises(ReceiptDenied):
                self.verify(jobs=jobs)
        jobs = deepcopy(self.jobs)
        jobs[0]["steps"][1]["conclusion"] = "skipped"
        with self.assertRaises(ReceiptDenied):
            self.verify(jobs=jobs)
        with self.assertRaises(ReceiptDenied):
            self.verify(publish_job_id=101)

    def test_rejects_tampered_payload_and_missing_or_ambiguous_log_fields(self):
        with self.assertRaises(ReceiptDenied):
            self.verify(handoff=replace(self.handoff, patch_base64="YQ=="))
        for log in (self.log.replace(self.digest, "0"*64),
                    self.log.replace("STAGED_KIND: exported","STAGED_KIND: prepared"),
                    self.log.replace("STAGED_TREE: "+self.tree,"STAGED_TREE: "+"e"*40),
                    self.log+self.log.splitlines()[0]+"\n",
                    self.log.replace("/pull/14", "/pull/15"), ""):
            with self.subTest(log=log[:40]), self.assertRaises(ReceiptDenied):
                self.verify(publish_log=log)

    def test_rejects_moved_branch_or_different_commit_tree_or_parent(self):
        for key,value in (("sha","f"*40),("ref","different"),("repo",{"full_name":"other/repo"})):
            pr=deepcopy(self.pr)
            pr["head"][key]=value
            with self.subTest(key=key), self.assertRaises(ReceiptDenied):
                self.verify(pull_request=pr)
        for key,value in (("tree",{"sha":"f"*40}),("parents",[{"sha":"f"*40}]),
                          ("parents",[{"sha":self.base},{"sha":"f"*40}])):
            with self.subTest(key=key), self.assertRaises(ReceiptDenied):
                self.verify(commit=dict(self.commit,**{key:value}))

    def test_rejects_malformed_evidence(self):
        for args in ({"run":None}, {"jobs":[{},{}]}, {"commit":{}}, {"pull_request":{}},
                     {"publish_log":None}, {"run_id":True}):
            with self.subTest(args=args), self.assertRaises(ReceiptDenied):
                self.verify(**args)
