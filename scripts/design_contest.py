#!/usr/bin/env python3
"""两层矩形板普通网。原位、移动窗和多种次序同预算竞争，保留失败证据。退出码 0 范围内完成，1 阻断，2 证据不足。"""
import math
import board_planner as bp
import layout_trials as lt

check=lt.require


def validate(board,job,spec):
    lt.validate(board,job,spec,automatic=True)
    overview=bp.survey(board,spec['roles'])
    check(set(job['nets'])<=set(overview['queue']['ordinary']),'目标含保护网、角色不明、非双端网或已有铜')
    return overview,lt.electrical(board,job,spec)


def grid(board,job,nets):
    x,y,u,v=board['board_bbox']
    pairs=bp.pairs(board,nets)
    rows=[]
    # 两轴各五个截面，每个截面再分五个区间。跨层弦保守计入两面。
    for layer in (1,2):
        for axis in (0,1):
            key,key2=('x','y') if not axis else ('y','x')
            low,high,near,far=(x,u,y,v) if not axis else (y,v,x,u)
            for k in range(5):
                at=low+(high-low)*(k+.5)/5
                bins=[[] for _ in range(5)]
                for name,(a,b) in pairs.items():
                    if layer not in (a['layer'],b['layer']) or a[key]==b[key]:
                        continue
                    t=(at-a[key])/(b[key]-a[key])
                    if 0<t<1:
                        position=a[key2]+t*(b[key2]-a[key2])
                        bins[min(4,max(0,int(5*(position-near)/(far-near))))].append(name)
                for j,names in enumerate(bins):
                    cut=dict(axis=key,layer=layer,at=at,span=[near+(far-near)*i/5 for i in (j,j+1)],reserve=len(names))
                    c=lt.capacity(board,dict(tracks=[],vias=[]),cut,job)
                    rows.append(dict(cut,**c,nets=sorted(names)))
    return sorted(rows,key=lambda r:(r['spare'],-r['reserve']))


def pressure(board,job,spec):
    overview,elec=validate(board,job,spec)
    cells=grid(board,job,overview['queue']['ordinary'])
    return dict(status='REVIEW',cells=cells,overloaded=sum(c['spare']<0 for c in cells),
                excluded={k:v for k,v in overview['queue'].items() if k!='ordinary'},
                proximity=elec['proximity'],not_checked=['true_paths','critical_routing','return_plane'])


def score(b,job,stats,plan):
    # 端头和禁区必须先通过 assess，权重只在同批可比解内使用。
    m=stats['metrics']
    direct=sum(math.hypot(a['x']-z['x'],a['y']-z['y'])*.0254 for a,z in bp.pairs(b,job['nets']).values())
    length=sum(v['length_mm'] for v in m.values())
    vias=sum(v['vias'] for v in m.values())
    bends=sum(max(0,v['segments']-1-v['vias']) for v in m.values())
    spare=min(v['spare'] for v in stats['cuts'].values())
    parts=dict(exit=15,via=10/(1+vias),path=8*min(1,direct/max(length,1e-9)),
               turns=7/(1+bends/len(m)),space=5*spare/(1+spare))
    return dict(points=round(sum(parts.values()),5),parts={k:round(v,5) for k,v in parts.items()},
                available=45,unmeasured=dict(return_path=20,critical_loops=20,isolation=15))


def replay(board,job,spec,moves,plan):
    check(set(moves)==set(spec['windows']),'移动范围不同')
    b=board
    for ref,pose in moves.items():
        if tuple(pose)!=bp.ZERO:
            check(tuple(pose) in [tuple(p) for p in bp.allowed(spec['windows'][ref],job['grid_mil'])],'越界移动')
            b,_=lt.reposition(b,ref,pose)
    for c in b['components']:
        if c['ref'] in moves:
            check(not lt.placement_error(b,c,max(job['clearance_mil'],spec['envelope_gap_mil'])),'姿态碰撞')
    check(all(t['width_mil']==job['width_mil'] for t in plan['tracks']) and all(
        v['dia_mil']==job['via_dia_mil'] and v['drill_mil']==job['via_drill_mil'] for v in plan['vias']),'线宽孔径变化')
    actual=dict(tracks=plan['tracks'],vias=plan['vias'],per_net=[dict(net=n,status='ROUTED') for n in job['nets']])
    stats=bp.assess(b,job,spec,actual)
    check(stats['state']=='REVIEW','几何复验失败')
    return b,stats


def contest(board,job,spec):
    overview,elec=validate(board,job,spec)
    variants,count=bp.placements(board,job,spec,overview['modules'])
    report=dict(status='BLOCK',selected=None,considered=count,trials=[],electrical=elec,
                not_checked=['actual_return_copper','critical_loops','isolation','native_DRC','assembly','global_optimum'])
    best=None
    known={}
    for moves,b in variants:
        bad=[c['ref'] for c in b['components'] if c['ref'] in moves and
             lt.placement_error(b,c,max(job['clearance_mil'],spec['envelope_gap_mil']))]
        if bad:
            report['trials'].append(dict(moves=moves,state='BLOCK',collision=bad))
            continue
        order=[r['net'] for r in bp.routing_order(b,job,spec)]
        busy={n:0 for n in order}
        for cell in grid(b,job,overview['queue']['ordinary']):
            for n in set(cell['nets']) & set(order):
                busy[n]+=cell['reserve']/(cell['slots']+1)
        ends={p['layer'] for p in b['pad_centers'] if p['net'] in order}
        layers=tuple(sorted(ends)) if len(ends)==1 and all(v['vias']==0 for v in spec['limits'].values()) else (1,2)
        for names in dict.fromkeys([tuple(order),tuple(sorted(order,key=lambda n:-busy[n])),tuple(reversed(order))]):
            hist,plan=bp.retry(b,job,spec,list(names),layers)
            i=len(report['trials'])
            row=dict(id=i,state='BLOCK',moves=moves,order=names,attempts=hist)
            report['trials'].append(row)
            if plan is None:
                continue
            key=(tuple(sorted(moves.items())),bp.rt.geometry_key(plan))
            if key in known:
                row.update(state='DUPLICATE',same_as=known[key])
                continue
            known[key]=i
            stats=hist[-1]
            points=score(b,job,stats,plan)
            row.update(state='REVIEW',score=points)
            rank=(-points['points'],stats['rank'],sum(math.hypot(*m[:2]) for m in moves.values()),
                  sum(min(m[2],360-m[2]) for m in moves.values()))
            if best is None or rank<best:
                best=rank
                report.update(status='REVIEW',selected=i,score=points,moves=moves,metrics=stats['metrics'],
                              candidate={k:plan[k] for k in ('tracks','vias')})
    report['unique']=len(known)
    return report


def check_graph(b,job,plan):
    """按无向端点图逐网复核，不依赖路由器的线段顺序或成功状态。"""
    from collections import defaultdict
    counts={}
    for name,(p,q) in bp.pairs(b,job['nets']).items():
        graph=defaultdict(set)
        def link(a,z):
            check(a!=z and z not in graph[a],'重复铜线或零长线')
            graph[a].add(z)
            graph[z].add(a)
        for t in plan['tracks']:
            if t['net']==name:
                a,z=lt.ends(t)
                link((*a,t['layer']),(*z,t['layer']))
        for h in plan['vias']:
            if h['net']==name:
                check({h['from_layer'],h['to_layer']}=={1,2},'过孔跨度错误')
                link((h['x'],h['y'],1),(h['x'],h['y'],2))
        ends={(round(a['x'],3),round(a['y'],3),a['layer']) for a in (p,q)}
        check(len(ends)==2 and ends=={k for k,v in graph.items() if len(v)==1}
              and all(len(v)<=2 for v in graph.values()),'端点不匹配或意外支路 '+name)
        todo=[next(iter(ends))]
        seen=set(todo)
        while todo:
            for other in graph[todo.pop()]-seen:
                seen.add(other)
                todo.append(other)
        check(seen==set(graph),'存在孤立线段 '+name)
        counts[name]=len(seen)
    return counts


def audit(board,job,spec,report):
    validate(board,job,spec)
    b,stats=replay(board,job,spec,report['moves'],report['candidate'])
    nodes=check_graph(b,job,report['candidate'])
    points=score(b,job,stats,report['candidate'])
    check(stats['metrics']==report['metrics'] and points==report['score'],'评分或逐网指标与几何不符')
    check(report['trials'][report['selected']]['state']=='REVIEW' and
          points['points']==max(t['score']['points'] for t in report['trials'] if t['state']=='REVIEW'),'选中项异常')
    return dict(status='REVIEW',metrics=stats['metrics'],score=points,selected=report['selected'],
                graph_nodes=nodes,cuts=stats['cuts'],not_checked=report['not_checked'],ready_to_write=False)

if __name__=='__main__':
    import argparse
    import sys
    from pathlib import Path
    import design_run
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,help='同版 routing 任务包')
    args=parser.parse_args()
    try:
        if design_run.unpack((args.folder/'task.json').read_bytes())['goal']!='routing':
            parser.error('需 routing 任务包')
        sys.exit(design_run.main())
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.error(str(exc))
