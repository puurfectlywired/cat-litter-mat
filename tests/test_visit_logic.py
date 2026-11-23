"""Offline regression tests: no Firebase, camera or Pi required."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from visit_tracker import decide, choose_weight, VisitTracker
from weight_monitor import WeightMonitor, GRAMS_PER_POUND
import threading

class VisitTests(unittest.TestCase):
    refs = {'Okja': 10.5, 'Kujza': 7.5, 'Zeusu': 14.0}
    def test_weight_ranges(self):
        self.assertEqual(choose_weight(10.2,self.refs), ('Okja','strong'))
        self.assertEqual(choose_weight(9.5,self.refs), ('Okja','acceptable'))
        self.assertEqual(choose_weight(9.4,self.refs), (None,'outside_range'))
        self.assertEqual(choose_weight(10.2,{'Okja':10.5,'Kujza':10}), (None,'ambiguous'))
    def test_consensus(self):
        self.assertTrue(decide('Okja',.4,'Okja',10.2,self.refs)['automatic'])
        self.assertFalse(decide('Okja',.9,'Kujza',10.2,self.refs)['automatic'])
        self.assertFalse(decide('Okja',.9,'Okja',12,self.refs)['automatic'])
        self.assertFalse(decide('Okja',.4,None,10.2,self.refs)['automatic'])
        self.assertFalse(decide(None,0,'Okja',10.2,self.refs)['automatic'])
        self.assertFalse(decide('Okja',.9,'Okja',None,self.refs)['automatic'])
        self.assertTrue(decide('Okja',.9,'Okja',10.2,self.refs)['automatic'])
        self.assertFalse(decide('Kujza',.9,'Okja',10.2,self.refs)['automatic'])
    def test_one_visit_on_release(self):
        with tempfile.TemporaryDirectory() as directory:
            tracker=VisitTracker(Path(directory))
            monitor=WeightMonitor(lambda *a:None,lambda *a:None,threading.Event(),tracker.start,tracker.end,tracker.sample,tracker.abort)
            for _ in range(10): monitor._consume_grams(10.2*GRAMS_PER_POUND)
            event=tracker.active_id()
            for _ in range(3): tracker.observe(event,'Okja',.8,'Okja',-60,b'jpeg')
            for _ in range(10): monitor._consume_grams(0)
            files=list(tracker.spool.glob('*.json'))
            self.assertEqual(len(files),1)
            self.assertTrue(files[0].with_suffix('.jpg').exists())
            self.assertIsNone(tracker.active_id())
    def test_no_animal_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            t=VisitTracker(Path(directory)); t.start(); t.sample(10); t.end()
            self.assertFalse(list(t.spool.glob('*.json')))

if __name__=='__main__': unittest.main()
