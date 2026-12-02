import copy, json, pathlib, unittest
from alct.core import validate, road_bounds, affected
P=json.loads((pathlib.Path(__file__).parent.parent/'examples/forest.json').read_text())
class Tests(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(validate(P),[])
        self.assertAlmostEqual(road_bounds(P)[1]['minimum_horizontal_path_cm'],3500/.12)
        self.assertEqual(road_bounds(P)[1]['route_status'],'not_solved')
    def test_invalid(self):
        p=copy.deepcopy(P); p['roads'][0]['max_grade']=0; p['roads'][0]['to']='missing'
        self.assertEqual({e['code'] for e in validate(p)},{'INVALID_ROAD','MISSING_REFERENCE'})
    def test_incremental_hint(self):
        p=copy.deepcopy(P); p['regions'][2]['center_cm'][2]+=500
        self.assertEqual(affected(P,p)['affected_ids'],['camp-c','road-bc'])
        self.assertFalse(affected(P,p)['complete'])
    def test_nan_and_duplicate(self):
        p=copy.deepcopy(P); p['regions'][0]['center_cm'][0]=float('nan'); p['roads'][0]['id']='camp-a'
        self.assertEqual({e['code'] for e in validate(p)},{'INVALID_POSITION','DUPLICATE_ID'})
if __name__=='__main__': unittest.main()
