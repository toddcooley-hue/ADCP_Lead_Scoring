"""Synthetic unit tests only: no institutional data."""
import csv
import io
import unittest
from datetime import date, timedelta
from capture_snapshot import read_source, process, key_for, click_delta, ALIASES, REQUIRED, VERIFY
class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 8)
        self.secret = b"synthetic-test-key-not-real-data"
        self.header = [ALIASES[k][0] for k in REQUIRED]
        self.rec = ["fake-id", "Accelerated Bachelor's Example", "", "", "", "", "5", "2026-12-07"]
    def csv_bytes(self, header, rows):
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(header)
        writer.writerows(rows)
        return buf.getvalue().encode()
    def test_provisional_and_delta(self):
        raw = self.csv_bytes(self.header, [self.rec])
        rows, missing = read_source(raw)
        key = key_for("fake-id", self.secret)
        history = {self.today-timedelta(days=7): {key: {"click_count":"2"}}}
        snaps, q = process(rows, missing, history, self.today, self.secret, {key})
        self.assertEqual(snaps[0]["eligibility_verified"],"FALSE")
        self.assertEqual(snaps[0]["clicks_7d"],3)
        self.assertEqual(snaps[0]["clicks_14d"],"")
        self.assertEqual(q[0]["intent_tier"],3)
        self.assertNotIn("fake-id", str(snaps))
    def test_verified_and_converted(self):
        header = self.header + [ALIASES[k][0] for k in VERIFY]
        rec = self.rec + ["PROSPECT", "Accelerated Bachelor's Example", "", "2026-12-01"]
        rows, missing = read_source(self.csv_bytes(header,[rec]))
        snaps,q = process(rows,missing,{},self.today,self.secret,set())
        self.assertEqual(snaps[0]["eligibility_verified"],"TRUE")
        rec[2] = "2026-12-05"
        rows, missing = read_source(self.csv_bytes(header,[rec]))
        snaps,q = process(rows,missing,{},self.today,self.secret,set())
        self.assertEqual(len(snaps),1)
        self.assertEqual(q,[])
    def test_duplicate_id_rejected(self):
        with self.assertRaises(ValueError):
            read_source(self.csv_bytes(self.header,[self.rec,self.rec]))
    def test_reset_not_imputed(self):
        key = "synthetic"
        history = {self.today-timedelta(days=7):{key:{"click_count":"5"}},
                   self.today-timedelta(days=2):{key:{"click_count":"1"}}}
        self.assertEqual(click_delta(key,self.today,10,7,history),"")
    def test_missing_field_rejected(self):
        with self.assertRaises(ValueError):
            read_source(self.csv_bytes(self.header[:-1],[self.rec[:-1]]))
if __name__=="__main__":
    unittest.main()
