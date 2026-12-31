#!/usr/bin/env python3
"""仅在给定局部窗口内对齐引脚，重画并从几何触点验收。退出码 0 范围内完成，1 阻断，2 证据不足。"""
import copy
import itertools
import layout_trials as lt
import schematic_modules as sm

check=lt.require


def translate(c,x,y):
    c['x']+=x
    c['y']+=y
    c['bbox']=[v+d for v,d in zip(c['bbox'],[x,y,x,y])]
    for p in c['pins']:
        p['x']+=x
        p['y']+=y


def compare(intent,pins,layout):
    check(set(layout)=={'nets','windows','frame','gap'} and lt.geo.valid_box(layout['frame'])
          and lt.finite(layout['gap']) and layout['gap']>0,'核对图框和间距')
    windows=layout['windows']
    comps={c['ref']:c for c in pins['components']}
    check(len(comps)==len(pins['components']) and isinstance(windows,dict) and len(windows)<=4 and
          all(r in comps and comps[r].get('locked') is False for r in windows),'最多四个明确可移动符号')
    check(not any(pins.get(k) for k in ('wires','texts','labels','obstacles')),'需独立空白局部图框')
    mapping,_=sm.expand(intent)
    index={}
    for r,c in comps.items():
        check(lt.geo.valid_box(c['bbox']) and lt.finite(c['x'],c['y']),'符号框异常')
        for p in c['pins']:
            token=r+'.'+str(p['number'])
            check(token in mapping and token not in index and lt.finite(p['x'],p['y']),'引脚缺失或重复')
            index[token]=p
    choices=[]
    for r,w in windows.items():
        check(set(w)=={'dx','dy'} and all(lt.finite(w[v]) and w[v]>=0 for v in w),'dx、dy 填非负最大偏移')
        axes=[]
        for k in ('x','y'):
            delta={0}
            for token,p in index.items():
                if token.rsplit('.',1)[0]!=r or mapping[token] not in layout['nets']:
                    continue
                for other,q in index.items():
                    d=q[k]-p[k]
                    if mapping[other]==mapping[token] and abs(d)<=w['d'+k]:
                        delta.add(d)
            axes.append(sorted(delta,key=lambda v:(abs(v),v))[:3])
        choices.append(sorted(itertools.product(*axes),key=lambda pair:sum(map(abs,pair))))
    variants=sorted(itertools.product(*choices),key=lambda row:sum(abs(n) for p in row for n in p))
    out=dict(status='BLOCK',trials=[],available=len(variants),selected=None,
             not_checked=['text','other_sheets','native_ERC','power_pins_outside_batch'])
    best=None
    for i,row in enumerate(variants[:64]):
        snapshot=copy.deepcopy(pins)
        moves=dict(zip(windows,row))
        data=dict(id=i,moves=moves,state='BLOCK')
        out['trials'].append(data)
        boxes=[]
        for c in snapshot['components']:
            translate(c,*moves.get(c['ref'],(0,0)))
            boxes.append(c['bbox'])
        if any(not lt.inside(layout['frame'],b) or any(lt.overlaps(b,a,layout['gap']) for a in boxes[:j])
               for j,b in enumerate(boxes)):
            data['reason']='FRAME_OR_OVERLAP'
            continue
        try:
            d=sm.draw_batch(intent,snapshot,layout['nets'])
            segments=[s for wire in d['plan']['wires'] for s in wire['segments']]
            check(all(lt.geo.contains(layout['frame'],*p) for s in segments for p in (s[:2],s[2:])),
                  '线段超出图框')
            for x,y,u,v in segments:
                for a,b,e,f in boxes:
                    check(not (x==u and a<x<e and min(y,v)<f and max(y,v)>b or
                               y==v and b<y<f and min(x,u)<e and max(x,u)>a),'穿过符号内部')
        except ValueError as exc:
            data['reason']=str(exc)
            continue
        rank=[len(d['plan'].get('warnings',[])),len(segments),sum(abs(x-u)+abs(y-v) for x,y,u,v in segments),
              sum(abs(n) for p in row for n in p)]
        data.update(state='REVIEW',rank=rank)
        if i==0:
            out['before']=d
        if best is None or rank<best:
            best=rank
            out.update(status='REVIEW',selected=i,pins=snapshot,drawing=d,rank=rank)
    return out

if __name__=='__main__':
    import argparse
    import sys
    from pathlib import Path
    import design_run
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,help='同版 drawing 任务包')
    args=parser.parse_args()
    try:
        if design_run.unpack((args.folder/'task.json').read_bytes())['goal']!='drawing':
            parser.error('需 drawing 任务包')
        sys.exit(design_run.main())
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.error(str(exc))
