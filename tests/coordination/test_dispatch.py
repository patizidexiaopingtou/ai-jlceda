#!/usr/bin/env python3
"""离线测试。只模拟 OpenCode 进程，不触碰 DFM。"""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import dispatch
from task_router import route
from incremental_check import plan
from experience_match import match


class Integration(unittest.TestCase):
    def test_assignment(self):
        for mode in ("run","parse","inspect"):
            task = "dfm."+mode
            self.assertEqual(route(task)["owner"],"worker")
            self.assertFalse(route(task,assigned=True)["handoff"])
        self.assertEqual(route("DFM 脚本超时，请继续")["owner"],"worker")
        self.assertEqual(route("DFM 生产放行裁决")["owner"],"primary")

    def test_bad_dispatch(self):
        for mode, flags in (("run",[]),("parse",["--client"]),("inspect",["--assigned"])):
            with patch.object(sys,"argv",["d",mode,"src","--board","B","--out","new"]+flags), \
                 patch.object(dispatch,"cli",side_effect=AssertionError),contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(dispatch.main(),2)

    def test_no_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"log"
            events=[dict(type="tool_use",sessionID="s",part=dict(state=dict(input=dict(command="cmd"))))]
            path.write_text(json.dumps(events[0]),encoding="utf8")
            self.assertEqual(dispatch.read_events(path)[:2],("cmd","s"))
            path.write_text("\n".join([json.dumps(events[0])]*2),encoding="utf8")
            with self.assertRaises(ValueError):
                dispatch.read_events(path)

    def test_check_reuse(self):
        snap={k:"hash" for k in "tool rules schematic bom placement routing copper mask silk outline drill".split()}
        full=set("erc sync drc copper mask silk dfm bom cpl".split())
        prev=dict(snap,passed=sorted(full))
        self.assertEqual(set(plan(prev,snap,final=True)["checks"]),full)
        self.assertEqual(set(plan(prev,dict(snap,tool="2"))["checks"]),full)
        self.assertIn("dfm",plan(prev,dict(snap,silk="2"))["checks"])
        self.assertFalse(plan(prev,snap)["checks"])
        self.assertEqual(set(plan({},snap)["checks"]),full)

    def test_lookup(self):
        self.assertTrue(match("FromHandle COM 0x80131505"))
        self.assertTrue(match("pth_ar"))
        self.assertEqual(match(""),[])


if __name__=="__main__":
    unittest.main()
