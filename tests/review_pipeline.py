"""含负例的离线流程复测。"""

from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree.ElementTree import fromstring
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'tools'),str(root/'scripts')]
import review_drill as drill
import design_run as dr
import design_contest as dc
import drawing_trials as dt
import copper_graph as cg


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder=Path(self.tmp.name)
        self.out=self.folder/'_review'
        self.inputs=drill.inputs(853)
        self.packet=self.inputs['A']

    def put(self,obj):
        for k,v in obj.items():
            (self.folder/(k+'.json')).write_bytes(dr.encode(v))

    def report(self,result,stage):
        return dr.unpack((self.out/result['steps'][stage]['file']).read_bytes())

    def test_resume(self):
        self.put(self.packet)
        self.assertEqual(dr.flow(self.folder,single=True)['next'],'pressure')
        res=dr.flow(self.folder)
        self.assertEqual(res['reused'],['survey'])
        self.assertEqual(res['status'],'REVIEW')
        self.assertEqual(len(dr.flow(self.folder)['reused']),4)
        self.assertFalse(res['ready_to_write'])
        for key in ('pressure','contest'):
            fromstring((self.out/res['steps'][key]['view']).read_bytes())

    def test_corrupt_state(self):
        self.put(self.packet)
        dr.flow(self.folder,single=True)
        (self.out/'state.json').write_bytes(b'{')
        self.assertEqual(dr.flow(self.folder,single=True)['ran'],['survey'])

    def test_invalidated(self):
        self.put(self.packet)
        dr.flow(self.folder,single=True)
        self.packet['constraints']['limits']['AUX_IN']['length_mm']=1
        self.put(self.packet)
        res=dr.flow(self.folder)
        self.assertFalse(res['reused'])
        self.assertEqual(res['status'],'BLOCK')
        self.assertNotIn('audit',res['steps'])
        self.assertNotIn('candidate',self.report(res,'contest'))

    def test_wrong_revision(self):
        self.packet['board']['revision']='A'
        self.put(self.packet)
        self.assertEqual(dr.flow(self.folder)['status'],'NEEDS_EVIDENCE')

    def test_cache_repair(self):
        self.put(self.packet)
        res=dr.flow(self.folder,single=True)
        (self.out/res['steps']['survey']['file']).write_bytes(b'{}')
        self.assertEqual(dr.flow(self.folder,single=True)['ran'],['survey'])

    def test_no_workaround(self):
        self.put(self.inputs['B'])
        result=dr.flow(self.folder)
        self.assertEqual(result['status'],'BLOCK')
        self.assertNotIn('candidate',self.report(result,'contest'))

    def test_preserve_old(self):
        self.put(self.packet)
        res=dr.flow(self.folder)
        path=self.out/res['steps']['contest']['file']
        before=path.read_bytes()
        self.put(self.inputs['B'])
        self.assertEqual(dr.flow(self.folder)['status'],'BLOCK')
        self.assertEqual(path.read_bytes(),before)

    def test_critical(self):
        self.packet['constraints']['roles']['AUX_IN']='special'
        self.put(self.packet)
        self.assertNotIn('contest',dr.flow(self.folder)['steps'])

    def test_missing_electrical(self):
        self.put(dict(self.packet,electrical={}))
        self.assertEqual(dr.flow(self.folder)['status'],'NEEDS_EVIDENCE')

    def test_rescore(self):
        b,j,s=[self.packet[k] for k in ('board','job','constraints')]
        result=dc.contest(b,j,s)
        self.assertGreater(result['unique'],1)
        self.assertEqual(result['score']['available'],45)
        self.assertEqual(sum(result['score']['unmeasured'].values()),55)
        self.assertEqual(set(dc.audit(b,j,s,result)['graph_nodes']),set(j['nets']))
        result['score']['points']+=1
        with self.assertRaises(ValueError):
            dc.audit(b,j,s,result)
        result['candidate']['tracks'][0]['width_mil']-=1
        with self.assertRaisesRegex(ValueError,'线宽'):
            dc.audit(b,j,s,result)

    def test_fork(self):
        b,j,s=[self.packet[k] for k in ('board','job','constraints')]
        report=dc.contest(b,j,s)
        b,_=dc.replay(b,j,s,report['moves'],report['candidate'])
        tracks=report['candidate']['tracks']
        tracks.append(dict(tracks[0],x2=88,y2=76))
        with self.assertRaisesRegex(ValueError,'支路'):
            dc.check_graph(b,j,report['candidate'])

    def test_hard_body(self):
        self.packet['board']['route_zones']=[dict(name='U55',bbox=[200,0,230,600],layers='all')]
        self.put(self.packet)
        res=dr.flow(self.folder)
        self.assertEqual(res['status'],'BLOCK')
        self.assertNotIn('audit',res['steps'])

    def test_cases(self):
        self.put(self.inputs['D'])
        res=dr.flow(self.folder)
        self.assertEqual(res['status'],'NEEDS_EVIDENCE')
        self.assertEqual({c['id'] for c in self.report(res,'circuit')['cases']},{'off','sequence'})

    def test_layout(self):
        pins=dr.unpack((root/'assets/schematic-pins.example.json').read_bytes())
        data=drill.schematic_drill.fixture(713)
        layout=dict(nets=['SDA','SCL','TX','RX'],windows={'U3':dict(dx=0,dy=60)},frame=[0,0,700,560],gap=10)
        c=pins['components'][-1]
        c['locked']=False
        dt.translate(c,0,40)
        self.put(dict(data,pins=pins,layout=layout,task=dict(board='demo',revision='S713',goal='drawing')))
        res=dr.flow(self.folder)
        self.assertEqual(res['status'],'REVIEW')
        out=self.report(res,'drawing')
        self.assertEqual(out['rank'][1],8)
        self.assertEqual(out['trials'][0]['rank'][1],10)
        self.assertEqual(out['drawing']['contacts'],out['drawing']['expected'])
        c['locked']=True
        with self.assertRaises(ValueError):
            dt.compare(data['intent'],pins,layout)

    def test_bad_task(self):
        self.put(dict(task=dict(self.packet['task'],command='unsupported')))
        with self.assertRaises(ValueError):
            dr.flow(self.folder)

    def test_copper(self):
        try:
            import shapely
        except ImportError:
            self.skipTest('optional shapely')
        self.put(self.inputs['C'])
        res=dr.flow(self.folder)
        report=self.report(res,'copper')
        self.assertEqual(report['status'],'BLOCK')
        self.assertAlmostEqual(report['nets']['DATA']['gap_mm'],.8382)
        self.assertEqual(report['graph']['unlabeled_groups'],1)
        svg=fromstring((self.out/res['steps']['copper']['view']).read_bytes())
        title=svg.find('{http://www.w3.org/2000/svg}text')
        self.assertLessEqual(len(title.text)*int(title.get('font-size'))+20,int(svg.get('viewBox').split()[2]))
        obj=drill.copper(30)
        obj['limits']['max_total_gap_mm']=None
        self.assertEqual(cg.check(**obj)['status'],'NEEDS_EVIDENCE')
        obj['limits']['max_total_gap_mm']=1
        self.assertEqual(cg.check(**obj)['status'],'REVIEW')
        g=obj['ground']
        g['anchors'].append(dict(layer=2,x=155,y=40,net='VDD'))
        self.assertTrue(cg.check(**obj)['graph']['mixed'])
        g['anchors'][-1]['net']='GND'
        g['drills'][0]['plated']=False
        self.assertEqual(cg.check(**obj)['graph']['reference_groups'],2)
        g['drills'][0]['plated']=True
        g['drills'][0]['x']=25
        with self.assertRaises(ValueError):
            cg.check(**obj)


if __name__=='__main__':
    unittest.main()
