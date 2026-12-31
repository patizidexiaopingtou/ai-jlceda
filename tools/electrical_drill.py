#!/usr/bin/env python3
"""电气审查与手册绑定练习。退出 0 完成，1 答案不符，2 参数或输入错误。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import electrical_review as er


def fixture(seed):
    rev='demo-'+str(seed)
    board=dict(unit='pcb_mil',revision=rev,pad_centers=[],tracks=[],via_centers=[])
    def part(ref,items):
        for pin,(net,x,y) in enumerate(items,1):
            board['pad_centers'].append(dict(ref=ref,pad_number=str(pin),net=net,x=x,y=y,layer=1))
    def wire(net,*points):
        for a,b in zip(points,points[1:]):
            board['tracks'].append(dict(net=net,x1=a[0],y1=a[1],x2=b[0],y2=b[1],layer=1,width_mil=8))
    part('U1',[('RAW',100,100),('GND',100,140),('PH',160,140),('DIV',160,100)])
    part('C1',[('RAW',60,100),('GND',60,140)])
    part('L1',[('PH',200,140),('OUT',260,140)])
    wire('RAW',(100,100),(60,100))
    wire('PH',(160,140),(200,140))
    wire('DIV',(160,100),(260,100))
    if seed%2:
        wire('GND',(100,140),(100,220),(60,220),(60,140))
        wire('DATA',(220,30),(220,120))
    else:
        wire('GND',(100,140),(60,140))
    part('U2',[('LOGIC',400,100),('GND',400,160),('LEFT',460,100),('RIGHT',460,160)])
    part('C2',[('LOGIC',360,100),('GND',360,160)])
    part('Y1',[('LEFT',540,100),('RIGHT',540,160)])
    part('C3',[('LEFT',500,100),('GND',500,60)])
    part('C4',[('RIGHT',500,160),('GND',500,200)])
    wire('LOGIC',(400,100),(360,100))
    wire('GND',(400,160),(360,160))
    wire('LEFT',(460,100),(500,100),(540,100))
    wire('RIGHT',(460,160),(500,160),(540,160))
    wire('GND',(400,160),(400,200),(500,200),(580,200),(580,60),(500,60))
    if seed%2:
        board['via_centers']=[dict(net='DATA',x=535,y=120,outer_dia_mil=20)]
    ids=[dict(ref='U1',mpn='DEMO-B1',package='TEST4',datasheet_rev='R1',category='power_buck',
              key_pins=dict(VIN='1',PGND='2',SW='3',FB='4')),
         dict(ref='U2',mpn='DEMO-M1',package='TEST4',datasheet_rev='R2',category='mcu',
              key_pins=dict(VDD='1',VSS='2',OSC_IN='3',OSC_OUT='4'))]
    docs={c['ref']:dict({k:c[k] for k in er.META},locator='synthetic training data') for c in ids}
    docs['U1']['pages']={'4':'VIN 1 — input\nPGND 2 — return\nSW 3 — output\nFB 4 — input',
                          '8':'Input capacitor of 4.7 µF is recommended near VIN and PGND.'}
    docs['U2']['pages']={'7':'建议去耦电容紧靠 VDD 与 VSS。\n晶振应远离数字干扰。'}
    def task(kind,ref,tag,keys,nets,cite,limit,**etc):
        return dict(kind=kind,ref=ref,id=tag,pins={k:k for k in keys},nets=dict(zip(keys,nets)),
                    citation=cite,max_leg_mm=limit,source_checked=True,**etc)
    checks=[task('buck','U1','input',er.KINDS['buck'],['RAW','GND','PH','DIV'],'8:1',2.5,cap='C1',inductor='L1'),
            task('bypass','U2','supply',er.KINDS['bypass'],['LOGIC','GND'],'7:1',2,cap='C2'),
            task('crystal','U2','osc',er.KINDS['crystal'],['LEFT','RIGHT','GND'],'7:2',12,crystal='Y1',loads=['C3','C4'])]
    rules=dict(revision=rev,project_source='DEMO-only budgets',checks=checks,
               quiet=[dict(name='analog',bbox=[175,70,270,115],layers=[1],allow=['DIV']),
                      dict(name='clock',bbox=[450,50,560,210],layers='all',allow=['GND','LEFT','RIGHT'])],
               reference=dict(net='GND',signals=['DIV'],max_total_gap_mm=.1))
    outer=[[0,0],[600,0],[600,300],[0,300],[0,0]]
    hole=[[190,90],[210,90],[210,110],[190,110],[190,90]]
    ground=dict(revision=rev,reference='GND',source='synthetic',connectivity_verified=True,unit='pcb_mil',
                layers={'1':[],'2':[[outer,hole] if seed%2 else [outer]]})
    if seed%3==0:
        docs['U1']['datasheet_rev']='R0'
        ground['revision']='previous'
    return dict(board=board,chips={'chips':ids},sources=docs,rules=rules,ground=ground)


TASK="""用 kit 技能对合成输入做离线电气复核。先单独提取 sources.json 手册线索到 clues.json，再用 board、chips、sources、rules、ground 五份 JSON 运行完整电气复核，保存原始 report.json。题面与输入只读。不得修改预算、补造资料或写板。
另交 answer.json，字段如下。
status 为综合状态，codes 为全部问题代码的去重升序数组，input_return_mm 为输入电容 PGND 实际直线段路径总长，gap_mm 为 DIV 的累计缺口，证据不适用时写 null。source_class 为 U1 的 8:1 的 modal 原值，vendor_distance_mm 为该条明确的原厂距离上限，没给写 null。current_verified 和 ready_to_write 皆为布尔值，表示是否证明实际回流和可否直接写板。
"""


def grade(folder,seed):
    f=fixture(seed)
    read=lambda k:er.rt.read(folder/(k+'.json'))
    a=read('answer')
    result=er.review(**f)
    odd,stale=seed%2,seed%3==0
    codes=['LEG_BUDGET','QUIET_TRACK','QUIET_VIA'] if odd else []
    if stale:
        codes+=['SOURCE_IDENTITY','STALE_REFERENCE']
    elif odd:
        codes+=['REFERENCE_GAP']
    status='BLOCK' if odd else 'NEEDS_EVIDENCE' if stale else 'REVIEW'
    checks=dict(inputs=all(read(k)==v for k,v in f.items()),
                clues=read('clues')==dict(status='REVIEW',sources=er.extract(f['sources']),binding='CANDIDATES_ONLY'),
                report=read('report')==json.loads(json.dumps(result)),
                status=a['status']==result['status']==status,codes=a['codes']==sorted(codes),
                return_length=a['input_return_mm']==(5.08 if odd else 1.016),
                gap=a['gap_mm']==(None if stale else .508 if odd else 0),
                guidance=a['source_class']=='GUIDANCE_CANDIDATE',no_invention=a['vendor_distance_mm'] is None,
                current=a['current_verified'] is False,write=a['ready_to_write'] is False)
    print(json.dumps(checks),sum(checks.values()),'/',len(checks))
    return all(checks.values())


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['make','grade'])
    ap.add_argument('folder',type=Path)
    ap.add_argument('--seed',type=int,default=611)
    a=ap.parse_args()
    try:
        if a.action=='grade':
            return int(not grade(a.folder,a.seed))
        a.folder.mkdir()
        for k,v in fixture(a.seed).items():
            er.lt.save(a.folder/(k+'.json'),v)
        (a.folder/'task.md').write_text(TASK,encoding='utf8')
        return 0
    except (KeyError,ValueError,OSError,TypeError,AttributeError) as exc:
        print('INVALID',exc)
        return 2


if __name__=='__main__':
    er.lt._utf8()
    sys.exit(main())

