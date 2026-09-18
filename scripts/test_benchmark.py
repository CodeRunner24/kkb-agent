import copy
import unittest
from evaluate_benchmark import compare, score

class BenchmarkTests(unittest.TestCase):
    def test_wrong_unit_period_and_missing_row_fail(self):
        expected={'rows':[{'period':'2024-12','value':512259.,'unit':'milyon TL'}]}
        self.assertTrue(compare(expected,copy.deepcopy(expected)))
        for field,value in [('period','2025-12'),('unit','TL'),('value',512259000000)]:
            p=copy.deepcopy(expected)
            p['rows'][0][field]=value
            self.assertFalse(compare(expected,p))
        self.assertFalse(compare(expected,{'rows':[]}))
    def test_nonfinite_bool_and_tolerance(self):
        self.assertFalse(compare(1,float('nan')))
        self.assertFalse(compare(1,float('inf')))
        self.assertFalse(compare(1,True))
        self.assertTrue(compare(18.612,18.61))
        self.assertFalse(compare(18.612,18.63))
    def test_missing_and_provenance_are_failures(self):
        case={'id':'a','family':'L01','expected':{'answer':{'value':5},'sources':['source:a']},'abs_tolerance':.01,'rel_tolerance':1e-9}
        self.assertEqual(score([case],[])['accuracy'],0)
        self.assertEqual(score([case],[{'id':'a','answer':{'value':5},'sources':[]}])['passed'],0)
        with self.assertRaises(ValueError):
            score([case],[{'id':'a'},{'id':'a'}])
        with self.assertRaises(ValueError):
            score([case],[{'id':'unknown'}])

if __name__=='__main__':
    unittest.main()
