#!/usr/bin/env python3
"""虚拟双层板训练求解器。0 仅拓扑待核，1 未布通，2 缺输入。"""
import argparse
import copy
from collections import defaultdict,Counter
import heapq
import json
from pathlib import Path
import re
import sys
from grid_verify import fixed, check_input, require, pads, envelope, audit, read


def port_map(parts):
    out=defaultdict(list)
    for c in parts:
        for k,n,x,y,d in pads(c):
            out[n].append((c['ref'],k,x,y,d))
    return out


def constraints(parts):
    groups=port_map(parts)
    answer={}
    for net,pp in groups.items():
        types=set()
        evidence=[]
        for ref,key,x,y,d in pp:
            for kind,pat in (
                ('crystal',r'XTAL|OSC[_0-9]|XIN|XOUT|HSE|晶振'),
                ('switch',r'^(SW|LX|BST|BOOTSTRAP)\d*$|_SW$'),
                ('sense',r'^(FB|VREF|ADC|AIN|SENSE|ANALOG)'),
                ('bus',r'^(RS485|CANH|CANL|USB|D[+-]$|485)'),
                ('supply',r'^(VCC|VDD|VSS|VIN|GND|PGND|AGND|AVDD|VDDA|VSSA|[+]?\d+V)')):
                if re.search(pat,key,re.I) or re.search(pat,net,re.I):
                    types.add(kind)
                    evidence.append([ref,key,kind])
        answer[net]=dict(tags=sorted(types),pins=len(pp),evidence=evidence)
    return answer


def arrange(b,mode):
    w,h=b['width'],b['height']
    parts=copy.deepcopy(b['parts'])
    count=Counter(n for c in parts for n in c['pins'].values())
    for c in parts:
        if fixed(c):
            c['locked']=True
    frozen=[]
    for c in sorted(parts,key=lambda c:(not c.get('locked'),not c.get('edge'),-len(c['pins']),c['ref'])):
        x,y=c['x'],c['y']
        k=envelope(c)
        edge=c.get('edge')
        def legal(u,v):
            return (4<=u<=w-4 and 1+k<=v<=h-1-k and
                    (not edge or {'left':u==4,'right':u==w-4,'top':v==1+k,'bottom':v==h-1-k}[edge]) and
                    all(abs(u-z['x'])>=8 or abs(v-z['y'])>=k+envelope(z)+3 for z in frozen))
        if c.get('locked'):
            require(legal(x,y),'锁定件越界或无出口 '+c['ref'])
        else:
            near=[(xx,yy,n) for z in frozen for _,n,xx,yy,_ in pads(z)
                  if n in c['pins'].values() and count[n]<=6]
            options=[]
            for v in range(1+k,h-k):
                for u in range(4,w-3):
                    if not legal(u,v):
                        continue
                    displacement=abs(u-x)+abs(v-y)
                    cost=displacement*(4 if mode==1 else 2 if mode else 1)
                    if mode:
                        cost+=sum(abs(u-a)+abs(v-bb) for a,bb,n in near)
                    options.append((cost,displacement,v,u))
            require(options,'无可放置位置 '+c['ref'])
            _,_,c['y'],c['x']=min(options)
            if mode and near:
                def cost_flip(m):
                    return sum(abs(u-a)+abs(v-z) for _,n,u,v,d in pads(dict(c,flip=m))
                               for a,z,t in near if n==t)
                c['flip']=min([c.get('flip',False),not c.get('flip',False)],key=cost_flip)
        frozen.append(c)
    return parts


def connect(start,tree,blocked,owner,penalty,w,h,via_cost):
    """从新端点到已有树的多目标寻路。以已有树的包围盒给出下界。"""
    xs,ys,_=zip(*tree)
    lo,hi,bot,top=min(xs),max(xs),min(ys),max(ys)
    todo=[(0,0,start)]
    best={start:0}
    prev={start:None}
    while todo:
        _,g,u=heapq.heappop(todo)
        if best[u]!=g:
            continue
        if u in tree:
            path=[u]
            while prev[path[-1]] is not None:
                path.append(prev[path[-1]])
            return path
        x,y,l=u
        for v in ((x-1,y,l),(x+1,y,l),(x,y-1,l),(x,y+1,l),(x,y,3-l)):
            a,b,m=v
            if a<=0 or a>=w or b<=0 or b>=h or v in blocked or v in owner:
                continue
            cost=via_cost if m!=l else 1
            if prev[u] and prev[u][2]==l==m and prev[u][0]!=a and prev[u][1]!=b:
                cost+=2
            new=g+cost+penalty.get(v,0)
            if new>=best.get(v,10**9):
                continue
            best[v]=new
            prev[v]=u
            est=max(lo-a,a-hi,0)+max(bot-b,b-top,0)
            heapq.heappush(todo,(new+est,new,v))
    return None


def compress(n,chain,tracks,vias):
    start=chain[0]
    delta=None
    for a,z in zip(chain,chain[1:]):
        d=(z[0]-a[0],z[1]-a[1])
        if d!=delta and start!=a:
            tracks.append([n,a[2],*start[:2],*a[:2]])
            start=a
        if a[2]!=z[2]:
            vias.append([n,*a[:2]])
            start=z
        delta=d
    if start!=chain[-1]:
        tracks.append([n,start[2],*start[:2],*chain[-1][:2]])


def route(b,parts,mode):
    groups=port_map(parts)
    tags=constraints(parts)
    hard=set()
    terminals={}
    for c in parts:
        for x in range(c['x']-1,c['x']+2):
            for y in range(c['y']-envelope(c),c['y']+envelope(c)+1):
                hard.update([(x,y,1),(x,y,2)])
        for name,n,x,y,d in pads(c):
            hard.update([(x,y,1),(x,y,2)])
            terminals[x+d,y,1]=n
    def priority(n):
        kinds=tags[n]['tags']
        priority=0 if 'crystal' in kinds else 1 if 'switch' in kinds else 2 if 'sense' in kinds else 3 if 'bus' in kinds else 4
        return priority,(-1 if mode==1 else 1)*len(groups[n]),n
    order=sorted(groups,key=priority)
    critical={n for n,row in tags.items() if set(row['tags'])&{'crystal','switch','sense'}
              and 'supply' not in row['tags']}
    penalty=Counter()
    best=None
    routes={}
    occupancy=defaultdict(set)
    redo=order
    for attempt in range(16):
        failed=[]
        for n in redo:
            if n in routes:
                for v in routes.pop(n)[0]:
                    occupancy[v].discard(n)
            ports=groups[n]
            if len(ports)<2:
                failed.append(n)
                continue
            blocked=hard|{p for p,t in terminals.items() if t!=n}
            starts=[(x+d,y,1) for _,_,x,y,d in ports]
            tree={starts[0]}
            todo=set(starts[1:])-tree
            lines=[[n,1,x,y,x+d,y] for _,_,x,y,d in ports]
            holes=[]
            # 首轮严格独占。重排中允许临时争用，强制输出前剔除所有未解决的冲突。
            occupied={p for p,v in occupancy.items() if v}
            costs=dict(penalty)
            if attempt:
                for p in occupied:
                    costs[p]=costs.get(p,0)+6+attempt*3
            while todo:
                source=min(todo,key=lambda q:(min(abs(q[0]-p[0])+abs(q[1]-p[1]) for p in tree),q))
                chain=connect(source,tree,blocked,occupied if not attempt else set(),costs,b['width'],b['height'],
                              30 if set(tags[n]['tags'])&{'switch','crystal','sense'} else 10+mode*3)
                if chain is None:
                    failed.append(n)
                    break
                compress(n,chain,lines,holes)
                tree.update(chain)
                todo-=tree
            else:
                routes[n]=(tree,lines,holes)
                for p in tree:
                    occupancy[p].add(n)
        contested={p:v for p,v in occupancy.items() if len(v)>1}
        for p,v in contested.items():
            penalty[p]+=6*(len(v)-1)
        used=set()
        tracks=[]
        vias=[]
        for n in order:
            if n not in routes:
                continue
            tree,lines,holes=routes[n]
            if not used.isdisjoint(tree):
                continue
            used.update(tree)
            tracks.extend(lines)
            vias.extend(holes)
        candidate=dict(b,parts=parts,tracks=tracks,vias=vias)
        result=audit(candidate,b)
        key=(int(result['status']!='REVIEW'),len(groups)-len(result['clean_nets']),len(result['issues']),
             sum(v[0] in critical for v in vias),
             sum(abs(u-x)+abs(v-y) for n,l,x,y,u,v in tracks if n in critical),
             len(vias),result['length_grid']+2*len(tracks))
        if best is None or key<best[0]:
            best=key,candidate,result,attempt
        redo=sorted({n for nets in contested.values() for n in nets}|{n for n in failed if len(groups[n])>=2},
                    key=priority,reverse=bool(attempt%2))
        if not redo or (attempt>0 and not contested):
            break
    return best


def solve(b):
    check_input(b)
    require(b.get('tracks',[])==[] and b.get('vias',[])==[],'仅限未布线草案，不能清除已有布线')
    require(set(b)<={'width','height','parts','notes','tracks','vias'},'未识别的整板约束，不能忽略')
    require(all(set(c)<={'ref','value','x','y','pins','flip','locked','edge','note'} for c in b['parts']),
            '有未建模的器件字段，请先核实')
    best=None
    trials=[]
    for mode in range(3):
        try:
            parts=arrange(b,mode)
            key,candidate,report,retry=route(b,parts,mode)
            moved=sum(abs(c['x']-z['x'])+abs(c['y']-z['y']) for c,z in zip(parts,b['parts']))
            key=key+(moved,)
            trials.append(dict(mode=mode,rank=key,retry=retry,clean=len(report['clean_nets'])))
            if best is None or key<best[0]:
                best=(key,candidate,report,mode)
        except ValueError as exc:
            trials.append(dict(mode=mode,reason=str(exc)))
    require(best,'无可试排姿态 '+str(trials))
    _,candidate,report,selected=best
    report.update(selected=selected,trials=trials,roles=constraints(candidate['parts']),
                  rank_fields=['blocked','unclean_nets','issues','key_vias','key_length','vias','length_plus_twice_segments','movement'],
                  moves=[dict(ref=c['ref'],before=[z['x'],z['y'],z.get('flip',False)],after=[c['x'],c['y'],c.get('flip',False)])
                         for c,z in zip(candidate['parts'],b['parts']) if
                         (c['x'],c['y'],c.get('flip',False))!=(z['x'],z['y'],z.get('flip',False))])
    return candidate,report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('draft',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    try:
        draft=read(args.draft)
        b,r=solve(draft)
        from grid_view import render
        files=render(b,r)
        files['board.json' if r['status']=='REVIEW' else 'partial.json']=json.dumps(b,ensure_ascii=False,indent=2)
        files['audit.json']=json.dumps(r,ensure_ascii=False,indent=2)
        args.out.mkdir()
        for name,data in files.items():
            (args.out/name).write_bytes(data.encode('utf8'))
        print(json.dumps({k:r[k] for k in ('status','components','pins','nets','selected','trials','ready_to_write')},ensure_ascii=False))
        print('issues',r['issues'][:8])
        return int(r['status']=='BLOCK')
    except (ValueError,KeyError,TypeError,OSError,IndexError,AttributeError) as exc:
        print('NEEDS_EVIDENCE',exc,file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())