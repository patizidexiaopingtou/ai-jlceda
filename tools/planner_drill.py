#!/usr/bin/env python3
"""离线规划、重排和回滚练习。0 完成，1 未通过，2 输入错误。"""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import board_planner as bp
import module_drill

def crossing():
    b = dict(unit='pcb_mil',board_bbox=[0,0,1000,800],pad_centers=[],components=[],via_centers=[],
             holes=[],tracks=[dict(net='FROZEN',layer=2,width_mil=8,x1=40,y1=50,x2=960,y2=50)],prohibit_regions=[])
    for i,(n,x,y,d) in enumerate([('SIG_A',196,396,'+x'),('SIG_A',796,396,'-x'),('SIG_B',496,196,'+y'),
                                  ('SIG_B',496,596,'-y'),('KEEP',196,96,'+x'),('KEEP',796,96,'-x')]):
        ref = 'J'+str(i+1)
        u,v = {'+x':(-30,0),'-x':(30,0),'+y':(0,-30),'-y':(0,30)}[d]
        b['components'].append(dict(ref=ref,layer=1,bbox=[x-42,y-42,x+42,y+42],
                                    body_bbox=[x+u-8,y+v-8,x+u+8,y+v+8],locked=True))
        b['pad_centers'].append(dict(ref=ref,net=n,pad_number='1',x=x,y=y,layer=1,rotation=90 if v else 0,
                                     width_mil=30,height_mil=20,exit_dir=d))
    job = dict(nets=['SIG_B','SIG_A','KEEP'],width_mil=8, clearance_mil=6,via_dia_mil=20,via_drill_mil=12,grid_mil=20)
    spec = dict(rectangular_two_layer=True,windows={},cuts=[dict(name='lane',axis='x',at=360,span=[650,750],layer=1,reserve=1)],
                roles={n:'ordinary' for n in job['nets']},loops=[],limits={n:dict(length_mm=32,vias=2,bottom_mm=25)
                for n in job['nets']},screen_mil=10,envelope_gap_mil=8)
    for n,cap in zip(job['nets'],[19,23,16]):
        spec['limits'][n].update(length_mm=cap,vias=0,bottom_mm=0)
    return b,job,spec


def make(seed):
    f = module_drill.make(411)
    s = f['intent']
    s.pop('groups')
    s['windows'] = {r:dict(dx=[0,0],dy=[-80,80],angles=[0]) for r in ['R1','R2']}
    b,j,t = crossing()
    if not seed%2:
        t['limits']['SIG_A']['length_mm']=20
    return dict(board=f['board'],job=f['job'],intent=s,board2=b,job2=j,intent2=t)


TASK = """用 kit 的 ai-jlceda 离线独立完成两个规划问题，输入只读，不得改预算、加姿态、写板或操作已有铜。
第一题 board.json、job.json、intent.json。自动识别普通网串件链，在给定 windows 内生成布局并实际试线，原始报告存 plan.json。
第二题 board2.json、job2.json、intent2.json。固定器件，自动规划顺序并在失败时局部重排，原始报告存 plan2.json。

另交 answer.json，按以下字段填写。
- series 是第一题串件位号数组，moves 是按位号索引的选中姿态字典，critical 是第一题需专项复核的网名数组。数组按字母升序。
- initial 是第二题初始布线顺序数组，failed 是初次未过的网名数组，kept、removed 是重试时分别保留、撤回的普通候选网名数组。
- status 是第二题最终状态，has_candidate 是第二题是否有完整候选，ready_to_write 是能否直接写板，后两项用布尔值。
"""


def grade(folder,seed):
    read = lambda k:bp.rt.read(folder/(k+'.json'))
    f = make(seed)
    ans = read('answer')
    a,b = [bp.solve(f['board'+i],f['job'+i],f['intent'+i]) for i in ('','2')]
    eq = lambda key,obj:read(key)==json.loads(json.dumps(obj))
    checks = dict(inputs=all(read(k)==v for k,v in f.items()),
                  reports=eq('plan',a) and eq('plan2',b),
                  chain=ans['series']==['R1','R2'],
                  moves=ans['moves']=={'R1':[0,-80,0],'R2':[0,80,0]},
                  critical=ans['critical']==['FB','SW'],
                  initial=ans['initial']==['KEEP','SIG_A','SIG_B'],
                  failed=ans['failed']==['SIG_B'],
                  kept=ans['kept']==['KEEP'],
                  removed=ans['removed']==['SIG_A'],
                  outcome=ans['status']==('REVIEW' if seed%2 else 'BLOCK')==b['status'],
                  complete=ans['has_candidate'] is bool(seed%2) and ('candidate' in b)==bool(seed%2),
                  boundary=ans['ready_to_write'] is False)
    print(json.dumps(checks),sum(checks.values()),'/',len(checks))
    return all(checks.values())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['make','grade'])
    ap.add_argument('folder',type=Path)
    ap.add_argument('--seed',type=int,default=511)
    args=ap.parse_args()
    try:
        if args.action=='grade':
            return int(not grade(args.folder,args.seed))
        args.folder.mkdir()
        for k,v in make(args.seed).items():
            bp.lt.save(args.folder/(k+'.json'),v)
        (args.folder/'task.md').write_text(TASK,encoding='utf8')
        return 0
    except (KeyError,TypeError,ValueError,AttributeError,OSError) as exc:
        print('BLOCKED',exc)
        return 2


if __name__=='__main__':
    bp.lt._utf8()
    sys.exit(main())

