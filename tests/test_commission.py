import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import commission as c

ID = "000000000000001"
CANDIDATE = dict(SERIAL=ID, TYPE="SOLARBRIDGE", MODEL="AC_Module_Type_D",
                 DEVICE_TYPE="Inverter", STATE="Discovered")


class CommissionTests(unittest.TestCase):
    def test_discovered_is_not_configured(self):
        self.assertFalse(c.configured([CANDIDATE], ID))
        self.assertEqual(c.plan([CANDIDATE], [CANDIDATE], ID),
                         [dict(OPERATION="add", SERIAL=ID, MODEL="AC_Module_Type_D", TYPE="SOLARBRIDGE")])
        other = dict(CANDIDATE, STATE="error", STATEDESCR="Discovered")
        self.assertFalse(c.configured([other], ID))

    def test_type_c_preserved(self):
        self.assertEqual(c.plan([dict(CANDIDATE, MODEL="AC_Module_Type_C")], [], ID)[0]["MODEL"],
                         "AC_Module_Type_C")

    def test_reject_nonmatch_ambiguous_meter_and_already_configured(self):
        for candidates in ([], [CANDIDATE, CANDIDATE], [dict(CANDIDATE, TYPE="PVS5-METER-C")],
                           [dict(CANDIDATE, MODEL="other")], [dict(CANDIDATE, TYPE=None)]):
            with self.assertRaises(ValueError):
                c.plan(candidates, [], ID)
        for state in ("Working", "error", "unknown", ""):
            with self.assertRaises(ValueError):
                c.plan([CANDIDATE], [dict(CANDIDATE, STATE=state)], ID)

    def test_completion(self):
        self.assertFalse(c.operation_result({"percent": 99, "result": "succeed"}))
        self.assertFalse(c.operation_result({"percent": 100}))
        self.assertTrue(c.operation_result({"status": {"percent": 100, "result": "succeed"}}))
        self.assertTrue(c.operation_result({"PERCENT": "100", "RESULT": "success"}))
        with self.assertRaises(ValueError):
            c.operation_result({"percent": 100, "result": "fail"})

    @patch("builtins.print")
    @patch("commission.time.sleep")
    def test_recheck_inventory_after_success(self, sleep, out):
        for state in ("Discovered", "working", "error"):
            with TemporaryDirectory() as tmp, patch.object(c.pvs, "get", side_effect=[
                b'{"percent":100,"result":"succeed"}',
                json.dumps([dict(CANDIDATE, STATE=state)]).encode()
            ]):
                if state == "Discovered":
                    with self.assertRaises(ValueError):
                        c.verify_add(ID, Path(tmp))
                else:
                    c.verify_add(ID, Path(tmp))

    @patch("builtins.print")
    def test_preview_does_not_write_to_device(self, out):
        import os
        with TemporaryDirectory() as temp, patch.object(c, "post") as post, \
             patch.object(c.pvs, "get", return_value=json.dumps([CANDIDATE]).encode()), \
             patch("sys.argv", ["commission.py", "add", ID]):
            previous = os.getcwd()
            oldmask = os.umask(0o077)
            try:
                os.chdir(temp)
                c.main()
                self.assertTrue(list(Path(".local/commission").glob("*/before.json")))
                post.assert_not_called()
            finally:
                os.chdir(previous)
                os.umask(oldmask)
