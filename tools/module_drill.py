#!/usr/bin/env python3
"""生成及核验多器件试排与重铺后复核练习。0 成功，1 不符，2 输入错误。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import layout_trials as lt
import reference_audit as ra
from layout_drill import fixture


def make(seed):
    inputs = fixture(312)
    b,job,s = inputs.values()
    y = b['pad_centers'][0]['y']
    b['components'].pop()
    del b['pad_centers'][-2:]
    job['nets'].insert(1,'AUX_MID')
    s['roles']['AUX_MID'] = 'ordinary'
    s['limits'] = {n:dict(length_mm=9,vias=0,bottom_mm=0) for n in job['nets']}
    del s['poses'], s['ref']
    s['groups'] = []
    for i, (ref,x,offset) in enumerate([('R1',296,80), ('R2',496,-80)]):
        z = y+offset
        b['components'].append(dict(ref=ref,x=x,y=z,layer=1,rotation=0,locked=False,
                                   bbox=[x-64,z-24,x+64,z+24],body_bbox=[x-18,z-16,x+18,z+16]))
        for k,n in enumerate(job['nets'][i:i+2]):
            b['pad_centers'].append(dict(ref=ref,pad_number=str(k+1),x=x+80*k-40,y=z,net=n,
                                        layer=1,rotation=0,width_mil=32,height_mil=20,exit_dir=('-x','+x')[k]))
        s['groups'].append(dict(refs=[ref],pivot=[x,z],poses=[[0,0,0],[0,-offset,0]]))
    s['cuts'] = [dict(name='window',axis='x',at=296,span=[y+56,y+104],layer=1,reserve=1)]
    if seed % 2 == 0:
        s['cuts'][0]['reserve'] = 4
    inputs['traces'] = dict(unit='pcb_mil',revision='readback-'+str(seed),
                            tracks=[dict(net='SENSE',layer=1,x1=100,y1=100,x2=300,y2=100)])
    outside = [[20,10],[380,10],[380,220],[20,220],[20,10]]
    hole = [[180,80],[200,80],[200,120],[180,120],[180,80]]
    inputs['ground'] = dict(unit='pcb_mil',revision=inputs['traces']['revision'],reference='GND',source='synthetic',
                            connectivity_verified=True,layers={'1':[], '2':[[outside,hole] if seed%2 else [outside]]})
    return inputs


TASK = """使用 kit 的 ai-jlceda 离线完成两个独立任务。只读本题输入，不能写板或改预算。
1. 用 board.json、job.json 和 intent.json 比较多器件组合。保留完整输出 layout.json，回放自动保存的淘汰样本。
2. 用另一个案例的 traces.json 和 ground.json 对 SENSE 做重铺后对层参考铜复核，累计缺口预算为 0.25 mm，输出原始报告 copper.json。两案不能互相借用结论。
交 answer.json，字段如下。
- layout_status、selected、poses、slots 为布局状态、选中编号、按组排序的姿态数组、选中方案的 window 剩余线数（扣保留数之前）。没选中时后三个都写 null。
- replay 为回放首个英文词，copper_status 为铜复核状态，coverage_pct 和 gap_mm 为覆盖百分数和累计缺口毫米数。
- current_verified 和 ready_to_write 分别表示是否证明实际回流、是否可直接写板，用布尔值。
"""


def grade(folder,seed):
    f = make(seed)
    read = lambda key: lt.trials.read(folder/(key+'.json'))
    layout = lt.compare(f['board'],f['job'],f['intent'])
    copper = ra.audit(f['traces'],f['ground'],['SENSE'],.25)
    a = read('answer')
    odd = seed%2
    case = read('layout.json.case')
    eq = lambda a,b: a == json.loads(json.dumps(b))
    checks = dict(
        inputs=all(read(k)==v for k,v in f.items()),
        layout=eq(read('layout'),layout),
        selection=a['layout_status']==('REVIEW' if odd else 'BLOCK') and a['selected']==layout['selected']
                  and a['poses']==([[0,-80,0],[0,80,0]] if odd else None),
        slots=a['slots']==(3 if odd else None),
        replay=a['replay']=='MATCH' and eq(case['expected'],lt.signature(layout))
               and case['inputs']==dict(board=f['board'],job=f['job'],spec=f['intent']),
        copper=eq(read('copper'),copper),
        decision=a['copper_status']==('BLOCK' if odd else 'REVIEW'),
        numbers=a['coverage_pct']==(90 if odd else 100) and a['gap_mm']==(.508 if odd else 0),
        current=a['current_verified'] is False,
        write=a['ready_to_write'] is False)
    print(json.dumps(checks),sum(checks.values()),'/',len(checks))
    return all(checks.values())


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['make','grade'])
    ap.add_argument('folder',type=Path)
    ap.add_argument('--seed',type=int,default=411)
    args=ap.parse_args()
    try:
        if args.action=='grade':
            return int(not grade(args.folder,args.seed))
        args.folder.mkdir()
        for k,v in make(args.seed).items():
            lt.save(args.folder/(k+'.json'),v)
        (args.folder/'task.md').write_text(TASK,encoding='utf8')
        return 0
    except (KeyError,TypeError,ValueError,AttributeError,OSError) as e:
        print('BLOCKED',e)
        return 2


if __name__=='__main__':
    lt._utf8()
    sys.exit(main())

