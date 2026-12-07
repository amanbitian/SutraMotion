from __future__ import annotations

import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

from sutramotion.engine.cache import Cache
from sutramotion.engine.dag import DAG, Node
from sutramotion.engine.executor import execute
from sutramotion.engine.hashing import stable_hash
from sutramotion.jobs.queue import JobQueue
from sutramotion.nodes.captions import Caption, render_srt, render_vtt
from sutramotion.util.paths import rooted_path


class HashTests(unittest.TestCase):
    def test_hash_is_canonical_and_path_matches_string(self):
        self.assertEqual(stable_hash({"b": 2, "a": 1.0000001}), stable_hash({"a": 1.0000002, "b": 2}))
        self.assertEqual(stable_hash(Path("a/b")), stable_hash("a/b"))


class PathTests(unittest.TestCase):
    def test_relative_paths_reject_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"root";root.mkdir()
            self.assertEqual(rooted_path(root,"safe/file").parent,root/"safe")
            for value in ("../secret","/etc/passwd"):
                with self.assertRaises(ValueError):rooted_path(root,value)

    def test_private_path_rejects_non_allowlisted_caller(self):
        from sutramotion.util.paths import private_path
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PermissionError):private_path(Path(tmp),"denylist.txt")


class CacheDagTests(unittest.TestCase):
    def test_atomic_cache_verification_and_gc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);cache=Cache(root/"cache");work=root/"work";work.mkdir();(work/"out.txt").write_text("ok")
            entry=cache.commit("node","abcdef123456",work,["out.txt"])
            self.assertTrue(cache.valid("node","abcdef123456"))
            (entry/"out.txt").write_text("corrupt")
            self.assertFalse(cache.valid("node","abcdef123456"))

    def test_dag_keys_include_upstream_and_reject_cycles(self):
        first=Node("a",{"value":1});second=Node("b",{"value":2},("a",))
        original=DAG([first,second]).keys();changed=DAG([Node("a",{"value":3}),second]).keys()
        self.assertNotEqual(original["b"],changed["b"])
        with self.assertRaises(ValueError):DAG([Node("a",{},("b",)),Node("b",{},("a",))])

    def test_executor_reuses_verified_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);calls=[]
            def run(_):
                calls.append(1);work=root/"work";work.mkdir(exist_ok=True);(work/"o").write_text("done");return {"work_dir":work,"outputs":["o"]}
            dag=DAG([Node("render",{"scene":"one"},run=run)]);cache=Cache(root/"cache")
            self.assertEqual(execute(dag,cache,root/"tmp"),{"render":"done"})
            self.assertEqual(execute(dag,cache,root/"tmp"),{"render":"cached"})
            self.assertEqual(len(calls),1)


class QueueTests(unittest.TestCase):
    def test_restart_requeues_running_job_and_keeps_completed_nodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = JobQueue(Path(tmp) / "jobs.db")
            job_id = queue.enqueue("fixture_demo", ["youtube"])
            self.assertEqual(queue.claim()["id"], job_id)
            with closing(queue.connect()) as db:
                db.execute("INSERT INTO job_nodes(job_id,node,state) VALUES(?,?,'done')", (job_id, "audio"))
                db.execute("INSERT INTO job_nodes(job_id,node,state) VALUES(?,?,'running')", (job_id, "visual"))
            self.assertEqual(queue.recover_interrupted(), 1)
            job = queue.get(job_id)
            self.assertEqual(job["state"], "queued")
            self.assertEqual({n["node"]: n["state"] for n in job["nodes"]}, {"audio": "done", "visual": "interrupted"})

    def test_completion_does_not_overwrite_cancellation(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = JobQueue(Path(tmp) / "jobs.db")
            job_id = queue.enqueue("fixture_demo", ["youtube"])
            queue.claim()
            self.assertTrue(queue.cancel(job_id))
            queue.finish(job_id, "completed")
            self.assertEqual(queue.get(job_id)["state"], "cancelled")

    def test_concurrent_claimers_get_distinct_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue=JobQueue(Path(tmp)/"jobs.db")
            ids=[queue.enqueue("fixture_demo",["youtube"]) for _ in range(8)]
            claimed=[];lock=threading.Lock()
            def take():
                job=queue.claim()
                if job:
                    with lock:claimed.append(job["id"])
            threads=[threading.Thread(target=take) for _ in ids]
            for thread in threads:thread.start()
            for thread in threads:thread.join()
            self.assertEqual(len(claimed),len(set(claimed)))
            self.assertEqual(set(claimed),set(ids))


class CaptionTests(unittest.TestCase):
    def test_srt_and_vtt_timestamps(self):
        captions=[Caption(0,30,"A clear story."),Caption(30,60,"Moves frame by frame.")]
        srt=render_srt(captions);vtt=render_vtt(captions)
        self.assertIn("00:00:00,000 --> 00:00:01,000",srt)
        self.assertIn("00:00:00.000 --> 00:00:01.000",vtt)
        self.assertTrue(vtt.startswith("WEBVTT\n"))


if __name__=="__main__":
    unittest.main()
