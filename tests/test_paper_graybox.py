import json
from pathlib import Path
import unittest

from alct.blockout import BlockoutError, digest
from alct_layout.graybox import ground_sampler, merge_building
from alct_layout.model import compile_layout, geometry
from alct_layout.review import supported
from alct_layout.scene import scene


ROOT=Path(__file__).resolve().parents[1]


class PaperGrayboxTests(unittest.TestCase):
    def setUp(self):
        self.layout=json.loads((ROOT/'examples/paper_layout.json').read_text(encoding='utf-8'))

    def box(self,key,region,role):
        return {'id':key,'region':region,'label':key,'role':role,'intent':key,'location_cm':[0,0,0],
                'components':[{'id':'part','label':'part','location_cm':[0,0,-12],
                               'shape':{'kind':'box','size_cm':[400,300,24]}}]}

    def test_landscape_roundtrips_into_build_and_preview(self):
        self.layout['heightfield']={'origin_cm':[-1000,-1000,0],'quads':[63,63],'cell_cm':100,'base_cm':-12,
                                    'patches':[{'bounds':[0,0,6,6],'mode':'flatten','value_cm':-100}]}
        content,plan=compile_layout(self.layout)
        self.assertEqual(content['heightfield'],plan['heightfield'])
        self.assertEqual(ground_sampler(plan['heightfield'])([-980,-980]),-100)
        self.assertEqual(ground_sampler(plan['heightfield'])([0,0]),-12)
        preview=scene(self.layout)
        self.assertEqual(preview['instances'][0]['role'],'terrain')
        self.assertTrue(preview['meshes']['landscape']['triangles'])

    def test_revision_requires_a_reachable_room_and_matching_base(self):
        source=self.layout
        source['structures'].append(self.box('parcel00','approach','structure'))
        regions=[{'id':k,'label':k,'type':'room','function':'Apartment',
                  'bounds_cm':[0,0,330,440],'floor_z_cm':0} for k in ('flat_hall','flat_left','flat_right')]
        links=[{'id':ident,'from':a,'to':b,'kind':'open','width_cm':140,'height_cm':235,'points_cm':[[0,0,0],[100,0,0]]}
               for ident,a,b in [('flat_entry','approach','flat_hall'),('flat_kitchen','flat_hall','flat_left'),
                                 ('flat_bed','flat_hall','flat_right')]]
        structures=[self.box('flat_wall','flat_hall','wall'),self.box('flat_hf','flat_hall','floor'),
                    self.box('flat_lf','flat_left','floor'),self.box('flat_rf','flat_right','floor')]
        building={'id':'parcel00','label':'Apartments','entry':'flat_entry','rooms':['flat_left','flat_right'],
                  'levels':[{'label':'Ground','z_cm':0,'regions':[r['id'] for r in regions],
                             'structures':[s['id'] for s in structures]}]}
        patch={'base_sha256':digest(source),'replace_structures':['parcel00'],'building':building,'regions':regions,
               'connections':links,'structures':structures}
        revised=merge_building(source,patch)
        self.assertEqual(revised['building_access'],[building])
        self.assertIn('parcel00',[s['id'] for s in source['structures']])
        self.assertNotIn('parcel00',[s['id'] for s in revised['structures']])
        with self.assertRaises(BlockoutError):
            merge_building(revised,patch)
        with self.assertRaises(BlockoutError):
            merge_building(source,{**patch,'connections':links[:-1]})

    def test_exact_floor_support_cannot_use_the_solid_hull_across_a_stair_well(self):
        group=self.box('well','approach','floor')
        group['components'][0].update(location_cm=[0,0,-22],shape={'kind':'extrusion','height_cm':22,
            'outline_cm':[[-300,-300],[300,-300],[300,300],[-300,300]],
            'holes_cm':[[[-110,-90],[110,-90],[110,90],[-110,90]]]})
        self.layout['structures'].append(group)
        _,plan=compile_layout(self.layout)
        parts=[p for p in geometry(self.layout,plan) if p['structure']=='well']
        self.assertTrue(supported((160,40,0),parts,20,exact=True))
        self.assertFalse(supported((0,0,0),parts,20,exact=True))
