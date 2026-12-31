"""功能引脚训练板与真实约束草案的独立负向回归。"""
from pathlib import Path
import copy
import sys
import unittest
from xml.etree.ElementTree import fromstring

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'scripts'),str(root/'tools')]
import electrical_drill as ed
import constraint_draft as cd
import grid_verify as gv
import grid_plan as gp
import grid_view


def simple():
    return dict(width=42,height=32,parts=[dict(ref='J1',value='port',x=6,y=9,pins={'p':'A'},flip=True),
                  dict(ref='J2',value='port',x=34,y=9,pins={'p':'A'})],
                notes=['test'],tracks=[['A',1,8,9,32,9]],vias=[])


def codes(board):
    return {i['code'] for i in gv.audit(board)['issues']}


class Grid(unittest.TestCase):
    def test_verify(self):
        self.assertEqual(gv.audit(simple())['status'],'REVIEW')
        self.assertFalse(gv.audit(simple())['ready_to_write'])

    def test_tail(self):
        b=simple()
        b['tracks'].append(['A',1,13,9,13,10])
        self.assertEqual(codes(b),{'STUB'})

    def test_body_both(self):
        b=simple()
        b['tracks'].append(['A',2,4,9,8,9])
        self.assertIn('BODY',codes(b))

    def test_pad_shadow(self):
        b=simple()
        b['tracks'].append(['A',2,8,9,10,9])
        self.assertIn('PAD_PROJECTION',codes(b))

    def test_underside(self):
        b=simple()
        b['tracks'].append(['A',2,20,9,22,9])
        self.assertIn('OPEN_OR_ISLAND',codes(b))

    def test_cross(self):
        b=simple()
        b['parts'].extend([dict(ref='J3',value='port',x=14,y=6,pins={'p':'B'},flip=True),
                           dict(ref='J4',value='port',x=20,y=12,pins={'p':'B'})])
        b['tracks'] += [['B',1,16,6,17,6],['B',1,17,6,17,12],['B',1,17,12,18,12]]
        self.assertIn('SHORT',codes(b))
        b['tracks'][2][1]=2
        b['vias']=[['B',17,6],['B',17,12]]
        self.assertFalse(codes(b))

    def test_side(self):
        b=simple()
        b['tracks'].append(['A',1,8,9,8,11])
        self.assertIn('EXIT',codes(b))

    def test_reversed_duplicate(self):
        b=simple()
        b['tracks'].append(['A',1,32,9,8,9])
        self.assertIn('DUPLICATE',codes(b))

    def test_hole(self):
        b=simple()
        b['vias']=[['A',8,9]]
        self.assertIn('VIA',codes(b))

    def test_edge_and_fixed(self):
        b=simple()
        draft=copy.deepcopy(b)
        b['parts'][0]['x']+=1
        self.assertIn('FIXED_MOVED',{i['code'] for i in gv.audit(b,draft)['issues']})
        b['parts'][0]['edge']='top'
        self.assertIn('EDGE',codes(b))

    def test_net_renamed(self):
        b=simple()
        draft=copy.deepcopy(b)
        for c in b['parts']:
            c['pins']['p']='B'
        b['tracks'][0][0]='B'
        self.assertEqual(gv.audit(b,draft)['status'],'BLOCK')

    def test_swapped_pins(self):
        b=simple()
        b['parts'][0]['pins']['q']='A'
        draft=copy.deepcopy(b)
        b['parts'][0]['pins']={'q':'A','p':'A'}
        self.assertEqual(gv.compare_intent(b,draft)[0]['code'],'PIN_ORDER_OR_BOM')

    def test_no_clear(self):
        with self.assertRaises(ValueError):
            gp.solve(simple())

    def test_single(self):
        b=simple()
        b['tracks']=[]
        b['parts'][0]['pins']['p']='OTHER'
        c,r=gp.solve(b)
        self.assertEqual(r['status'],'BLOCK')
        self.assertFalse(c['tracks'])

    def test_invalid_field(self):
        b=simple()
        b.update(tracks=[],keepout=[5,10])
        with self.assertRaises(ValueError):
            gp.solve(b)

    def test_fixed_collision(self):
        b=simple()
        b['tracks']=[]
        b['parts'][0]['x']=34
        with self.assertRaises(ValueError):
            gp.solve(b)

    def test_evidence(self):
        parts=[dict(ref=k,value=v,pins={'1':'A','2':'B'}) for k,v in
               [('U1','LM2596S-3.3'),('Q1','IRLZ44N'),('Y1','demo')]]
        self.assertEqual(len(gv.evidence(parts)),3)

    def test_xml(self):
        b=simple()
        b['parts'][0]['value']='R < T & "quoted"'
        b['notes']=['a'*200]
        for body in grid_view.render(b,gv.audit(b)).values():
            fromstring(body)

    def test_generate(self):
        f=ed.fixture(734)
        d=cd.generate(f['board'],f['chips'],f['sources'])
        self.assertEqual(len(d['draft']['checks']),3)
        self.assertIn('OUT',d['via_series'])
        self.assertTrue(all(c['source_checked'] is False and c['max_leg_mm'] is None for c in d['draft']['checks']))
        self.assertEqual(d['status'],'NEEDS_EVIDENCE')

    def test_not_same_mpn(self):
        f=ed.fixture(734)
        f['chips']['chips'][0]['mpn']='OTHER'
        d=cd.generate(f['board'],f['chips'],f['sources'])
        self.assertNotIn('U1',{c['ref'] for c in d['draft']['checks']})

    def test_ambiguity(self):
        f=ed.fixture(734)
        pads=f['board']['pad_centers']
        pads.extend([dict(p,ref='C9') for p in pads if p['ref']=='C1'])
        d=cd.generate(f['board'],f['chips'],f['sources'])
        self.assertNotIn('buck',{c['kind'] for c in d['draft']['checks']})

    def test_shared_pin(self):
        errors,p=gv.package_check('U1','STM32G031K8U6',dict(VDD='A',VDDA='B',OSC_OUT='Y'))
        self.assertEqual({v['code'] for v in errors},{'SHARED_PIN_SPLIT','UNAVAILABLE_FUNCTION'})
        self.assertEqual(p['pins']['VDDA'],'4')

    def test_no_family_guess(self):
        errors,p=gv.package_check('U1','STM32G031C8T6',dict(OSC_OUT='Y'))
        self.assertIsNone(p)

    def test_card_number(self):
        errors,p=gv.package_check('U1','STM32F103C8T6',dict(OSC_IN='5',OSC_OUT='6',VDDA='8'),True)
        self.assertEqual([v['code'] for v in errors],['PACKAGE_PIN_NUMBER'])

    def test_dense(self):
        parts=[dict(ref='U1',value='demo',x=30,y=25,locked=True,
                    pins={str(i):chr(65+i) for i in range(26)})]
        for i in range(13):
            parts.append(dict(ref='J'+str(i+1),x=5 if i<7 else 53,y=6*(i%7+1),value='demo',
                              pins={'1':chr(65+i),'2':chr(90-i),'3':'GND','4':'3V3'}))
        b=dict(width=64,height=52,parts=parts,notes=['demo'])
        original=copy.deepcopy(b)
        c,r=gp.solve(b)
        self.assertEqual(b,original)
        self.assertEqual(len(r['clean_nets']),28)
        self.assertEqual(gv.audit(c,b)['issues'],[])
        self.assertTrue(all(t['retry']>0 for t in r['trials']))


if __name__=='__main__':
    unittest.main()