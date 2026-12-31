#!/usr/bin/env python3
"""整板网络分组、局部试放与失败重排。退出码 0 待复核，1 无可用方案，2 输入不足。只读工程。"""
import argparse
from collections import defaultdict
import itertools
import math
import re
import sys

import layout_trials as lt
import pcb_router as router
import route_trials as rt

require = lt.require
ORDINARY = 'ordinary'
ROLES = {ORDINARY, 'power', 'return', 'special', 'noisy', 'sensitive'}
ZERO = (0,0,0)


def survey(board, roles):
    """以普通双端网为边，仅跨明确的两脚串件合并，其他脚保留为模块边界。"""
    require(board.get('unit') == 'pcb_mil' and isinstance(roles,dict), '需板坐标及角色表')
    by_net, by_ref = defaultdict(list), defaultdict(list)
    seen = set()
    open_pins = []
    for p in board['pad_centers']:
        ref, pin = p['ref'], p['pad_number']
        key = (ref,str(pin))
        require(isinstance(ref,str) and ref.strip() and pin is not None and str(pin).strip() and key not in seen
                and lt.finite(p['x'],p['y']), '需不重复的位号、脚号和真实坐标')
        seen.add(key)
        by_ref[ref].append(p)
        n = p['net']
        if n is None or n == '':
            open_pins.append(ref+'.'+str(pin))
            continue
        require(isinstance(n,str) and n.strip()==n, '网名有歧义')
        by_net[n].append(p)
    copper = {x['net'] for k in ('tracks','via_centers','polylines','arc_endpoints','fill_centers','pours')
              for x in board.get(k,[]) if x.get('net')}
    names = set(by_net)|copper
    require(isinstance(board.get('tracks'),list) and isinstance(board.get('via_centers'),list),'缺少线或过孔清单')
    require(seen and names and set(roles)<=names and all(r in ROLES for r in roles.values()), '检查焊盘及角色表')
    queue = {k:[] for k in ('resolve','critical','power_return','existing','other_topology','ordinary')}
    entries = {}
    for n in sorted(names):
        pair = by_net[n]
        hint, declared = lt.hints(n),roles.get(n)
        labels = hint | ({declared} if declared else set())
        if not labels or (hint and declared and declared not in hint and declared!='special'):
            stage = 'resolve'
        elif labels & {'sensitive','noisy','special'}:
            stage = 'critical'
        elif labels & {'power','return'}:
            stage = 'power_return'
        elif n in copper:
            stage = 'existing'
        elif len(pair)!=2 or pair[0]['ref']==pair[1]['ref'] or any(
                p.get('is_th') or p.get('layer') not in (1,2) for p in pair):
            stage = 'other_topology'
        else:
            stage = ORDINARY
        entries[n] = dict(stage=stage,roles=sorted(labels),has_copper=n in copper,
                          pins=sorted(p['ref']+'.'+str(p['pad_number']) for p in pair))
        queue[stage].append(n)
    # 串件另一侧的专用信号可能换名。沿两脚串件传播复核要求，绝不传播普通网许可。
    special = set(queue['critical'])
    links = defaultdict(set)
    for ref,pins in by_ref.items():
        if len(pins)==2 and re.fullmatch(r'(?:R|FB|L|F)\d+',ref,re.I):
            a,b = [p['net'] for p in pins]
            if a and b and a!=b:
                links[a].add(b)
                links[b].add(a)
    todo = sorted(special)
    while todo:
        n = todo.pop()
        for other in sorted(links[n]):
            if other in special or entries[other]['stage']=='power_return':
                continue
            special.add(other)
            todo.append(other)
            entries[other]['check_series_from'] = n
            if entries[other]['stage']==ORDINARY:
                queue[ORDINARY].remove(other)
                queue['critical'].append(other)
                entries[other]['stage']='critical'
    graph = {n:set() for n in queue[ORDINARY]}
    interior = set()
    for ref,pads in by_ref.items():
        if len(pads)==2 and re.fullmatch(r'(?:R|FB|L|F)\d+',ref,re.I):
            a,b = [p['net'] for p in pads]
            if a in graph and b in graph and a!=b:
                graph[a].add(b)
                graph[b].add(a)
                interior.add(ref)
    modules,done = [],set()
    for name in graph:
        if name in done:
            continue
        nets, todo = set(),[name]
        while todo:
            n = todo.pop()
            if n not in nets:
                nets.add(n)
                todo.extend(graph[n]-nets)
        done.update(nets)
        refs = {p['ref'] for n in nets for p in by_net[n]}
        modules.append(dict(nets=sorted(nets),series=sorted(refs & interior),anchors=sorted(refs-interior)))
    # 只有直连投影在内部真正相交才计竞争，公共端点不计。
    def side(a,b,p):
        return (b['x']-a['x'])*(p['y']-a['y'])-(b['y']-a['y'])*(p['x']-a['x'])
    for i,n in enumerate(queue[ORDINARY]):
        a,b = by_net[n]
        entries[n].update(crossings=0,distance_mm=round(math.hypot(a['x']-b['x'],a['y']-b['y'])*.0254,5))
        for other in queue[ORDINARY][:i]:
            c,d = by_net[other]
            if len({p['layer'] for p in (a,b,c,d)}) != 1:
                continue
            if side(a,b,c)*side(a,b,d)<0 and side(c,d,a)*side(c,d,b)<0:
                entries[n]['crossings']+=1
                entries[other]['crossings']+=1
    queue[ORDINARY].sort(key=lambda n:(-entries[n]['crossings'],-entries[n]['distance_mm'],n))
    return dict(status='REVIEW',queue=queue,nets=entries,modules=modules,open_pins=sorted(open_pins),
                not_checked=['schematic_intent','current_paths','physical_connectivity'])


def allowed(window,grid):
    require(set(window)=={'dx','dy','angles'}, '窗口仅含 dx、dy 和 angles')
    axes = []
    for k in ('dx','dy'):
        bounds = window[k]
        require(isinstance(bounds,list) and len(bounds)==2 and lt.finite(*bounds)
                and bounds[0]<=0<=bounds[1], '位移边界须包含原位')
        lo,hi = math.ceil(bounds[0]/grid),math.floor(bounds[1]/grid)
        require(hi-lo<=16,'单轴最多 17 个网格点')
        axes.append([i*grid for i in range(lo,hi+1)])
    angles = window['angles']
    require(isinstance(angles,list) and 0 in angles and len(set(angles))==len(angles)
            and all(lt.finite(v) and v in (0,90,180,270) for v in angles), '须包含原角且仅允许正交增量')
    choices = sorted(itertools.product(*axes,angles))
    require(1<len(choices)<=100,'每个窗口需有 2–100 个不同姿态')
    return choices


def pairs(board,nets):
    pads = {n:[] for n in nets}
    for p in lt.geo.pad_rules(board):
        if p.get('net') in pads:
            pads[p['net']].append(p)
    return pads


def score(board,job,spec):
    """预筛只看出口、曼哈顿距离和长度下界，入围后重新寻路。"""
    wrong, span, over = 0,0.,0
    for n,(a,b) in pairs(board,job['nets']).items():
        x,y = b['x']-a['x'],b['y']-a['y']
        over += int(math.hypot(x,y)*.0254 > spec['limits'][n]['length_mm']+.00005)
        span += abs(x)+abs(y)
        for p,sign in ((a,1),(b,-1)):
            u,v = router.DIRS_8[p['_dirs'][0]]
            wrong += int((x*u+y*v)*sign<=0)
    return over,wrong,span


def placements(board,job,spec,modules):
    windows = spec['windows']
    seq = [r for m in modules for r in m['series'] if r in windows]
    seq += sorted(set(windows)-set(seq))
    beam = [({},board)]
    examined = 0
    gap = max(job['clearance_mil'],spec['envelope_gap_mil'])
    for i,ref in enumerate(seq):
        choices = allowed(windows[ref],job['grid_mil'])
        ranked = []
        for moves,b in beam:
            for pose in choices:
                trial,c = lt.reposition(b,ref,pose)
                examined += 1
                # 后续件暂时不算固定障碍，只有终态才可判相互碰撞。
                check = dict(trial,components=[k for k in trial['components'] if k['ref'] not in seq[i+1:]])
                if lt.placement_error(check,c,gap):
                    continue
                new = dict(moves)
                new[ref] = pose
                key = score(trial,job,spec) + (sum(math.hypot(*p[:2]) for p in new.values()),
                                               sum(min(p[2],360-p[2]) for p in new.values()),tuple(new.values()))
                ranked.append((key,new,trial))
                ranked.sort(key=lambda row:row[0])
                del ranked[8:]
        beam = [(m,b) for _,m,b in ranked]
    baseline = {r:ZERO for r in seq}
    choices = [(baseline,board)] + [(m,b) for m,b in beam if m!=baseline][:5]
    return choices,examined


def routing_order(board,job,spec):
    rows = []
    for n,(a,b) in pairs(board,job['nets']).items():
        length = math.hypot(a['x']-b['x'],a['y']-b['y'])*.0254
        rows.append(dict(net=n,slack_mm=round(spec['limits'][n]['length_mm']-length,6),
                         layer_change=a['layer']!=b['layer']))
    return sorted(rows,key=lambda r:(r['slack_mm'],not r['layer_change'],r['net']))


def route(board,job,names,layers):
    return router.route_pcb_nets(board,names,layers=layers,grid_mil=job['grid_mil'],
                                 default_width_mil=job['width_mil'],clearance_mil=job['clearance_mil'],
                                 via_dia_mil=job['via_dia_mil'],via_drill_mil=job['via_drill_mil'])


def assess(board,job,spec,plan):
    """重查整批几何。局部重排的子任务通过不能直接接受。"""
    nets = job['nets']
    pads = pairs(board,nets)
    actual = {t['net'] for t in plan['tracks']+plan['vias']}
    require(actual<=set(nets),'候选混入了任务之外的网络')
    failed = {row['net']:row.get('blockers',[]) for row in plan['per_net'] if row['status']!='ROUTED'}
    metrics = {}
    for n in nets:
        m = rt.path_metrics(n,pads[n],plan)
        if not m:
            failed.setdefault(n,['DISCONNECTED'])
            continue
        metrics[n] = m
        excess = [k for k,v in spec['limits'][n].items() if m[k]>v]
        if excess:
            failed[n] = excess
    result = dict(state='BLOCK',metrics=metrics,failed=failed)
    if failed:
        return result
    require(actual==set(nets),'缺失目标线')
    conflict = next(router.conflicts(board,plan,job['clearance_mil']),None)
    gap = lt.copper_error(board,plan,job['clearance_mil'])
    vias = [dict(v,outer_dia_mil=v['dia_mil'],hole_dia_mil=v['drill_mil']) for v in plan['vias']]
    geometry = dict(board,tracks=plan['tracks'],via_centers=board['via_centers']+vias)
    audit = rt.guard.check_routing_angles(geometry,rt.guard.load_routing_rules(),candidate_vias=vias)
    warnings = result['warnings'] = audit['warnings']
    hard = [w for w in warnings if w.get('code')!='PCB.ROUTE.TEARDROP_RECOMMENDED']
    cuts = result['cuts'] = {c['name']:lt.capacity(board,plan,c,job) for c in spec['cuts']}
    short = [name for name,v in cuts.items() if v['spare']<0]
    result['reason'] = conflict or gap or audit['violations'] or hard or short
    if not result['reason'] and audit['overall'] in ('PASS','PASS_WITH_WARN'):
        result['state'] = 'REVIEW'
        result['rank'] = [sum(m['vias'] for m in metrics.values()),round(sum(m['bottom_mm'] for m in metrics.values()),4),
                          -min(v['spare'] for v in cuts.values()),sum(m['segments'] for m in metrics.values()),
                          round(sum(m['length_mm'] for m in metrics.values()),4)]
    return result


def affected(board,job,plan,failed):
    """只考虑本批已有候选里与失败网通道相交或被寻路器点名的网。"""
    suspects = set()
    for name,(a,b) in pairs(board,failed).items():
        chord = dict(x1=a['x'],y1=a['y'],x2=b['x'],y2=b['y'])
        for t in plan['tracks']:
            if (a['layer']!=b['layer'] or t['layer']==a['layer']) and (
                    router.line_distance(t,chord) <= job['clearance_mil']+job['width_mil']):
                suspects.add(t['net'])
        suspects.update(v[4:] for v in failed[name] if v.startswith('NET:'))
    return sorted((suspects & set(job['nets']))-set(failed))


def retry(board,job,spec,order,layers):
    first = route(board,job,order,layers)
    base = assess(board,job,spec,first)
    history = [dict(base,order=order,kept=[],removed=[])]
    if base['state']=='REVIEW':
        return history,first
    failed = base['failed']
    if not failed:
        return history,None
    conflicts = affected(board,job,first,failed)
    targets = [n for n in order if n in failed]
    # 各次重试都从相同初始解出发，不沿用失败重试的半成品。
    for blocker in conflicts[:3]:
        names = targets+[blocker]
        kept = [n for n in order if n not in names]
        frozen = {key:[t for t in first[key] if t['net'] in kept] for key in ('tracks','vias','per_net')}
        fixed = dict(board,tracks=board['tracks']+frozen['tracks'],
                     via_centers=board['via_centers']+[dict(v,outer_dia_mil=v['dia_mil']) for v in frozen['vias']])
        rerouted = route(fixed,job,names,layers)
        merged = {key:frozen[key]+rerouted[key] for key in frozen}
        checked = assess(board,job,spec,merged)
        history.append(dict(checked,order=names,kept=kept,removed=[blocker]))
        if checked['state']=='REVIEW':
            return history,merged
    return history,None


def prepare_electrical(board,job,inputs):
    import electrical_review as er
    result=er.review(board,**inputs)
    require(result['status']=='REVIEW','电气复核未满足前提，先查看专项报告 '+result['status'])
    require(not set(job['nets']).intersection(result['protected']),'目标网包含受保护功能脚，禁止普通试排')
    updated=dict(board,route_zones=board.get('route_zones',[])+result['route_zones'])
    return updated,result


def solve(board,job,spec,*,electrical_inputs=None):
    if electrical_inputs is not None:
        board,precheck=prepare_electrical(board,job,electrical_inputs)
    lt.validate(board,job,spec,automatic=True)
    overview = survey(board,spec['roles'])
    require(set(job['nets'])<=set(overview['queue']['ordinary']),'任务含未知、专用、已布或非双端网络')
    electrical = lt.electrical(board,job,spec)
    variants,count = placements(board,job,spec,overview['modules'])
    out = dict(status='BLOCK',selected=None,survey=overview,electrical=electrical,considered=count,trials=[],
               other_ordinary=sorted(set(overview['queue']['ordinary'])-set(job['nets'])),
               not_checked=['global_optimum','actual_return_copper','timing','current_capacity','assembly','native_DRC'])
    if electrical_inputs is not None:
        out['precheck']=dict(revision=precheck['revision'],protected=precheck['protected'],
                             route_zones=precheck['route_zones'],required_after_change='recheck_on_rebuilt_copper')
    best = None
    for i,(moves,b) in enumerate(variants):
        row = dict(id=i,moves=moves,state='BLOCK',attempts=[])
        out['trials'].append(row)
        collision = [(c['ref'],lt.placement_error(b,c,max(job['clearance_mil'],spec['envelope_gap_mil'])))
                     for c in b['components'] if c['ref'] in moves]
        row['rejected'] = [p for p in collision if p[1]]
        if row['rejected']:
            continue
        priority = row['priority'] = routing_order(b,job,spec)
        order = [r['net'] for r in priority]
        ends = {p['layer'] for p in b['pad_centers'] if p['net'] in order}
        layers = tuple(sorted(ends)) if len(ends)==1 and all(v['vias']==0 for v in spec['limits'].values()) else (1,2)
        history,solution = retry(b,job,spec,order,layers)
        row.update(layers=layers,attempts=history)
        if solution is None:
            continue
        final = history[-1]
        row['state'] = 'REVIEW'
        rank = row['rank'] = final['rank']+[sum(math.hypot(*p[:2]) for p in moves.values()),
                                          sum(min(p[2],360-p[2]) for p in moves.values())]
        if best is None or rank<best:
            best = rank
            out.update(status='REVIEW',selected=i,moves=moves,metrics=final['metrics'],
                       cuts=final['cuts'],candidate={k:solution[k] for k in ('tracks','vias')})
    base = out['trials'][0]
    if base['state']=='REVIEW':
        old = base['attempts'][-1]['metrics']
        out['delta'] = {n:{k:round(v-old[n][k],4) for k,v in m.items()} for n,m in out['metrics'].items()}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--board',required=True)
    ap.add_argument('--json-out',required=True)
    ap.add_argument('--job')
    ap.add_argument('--intent')
    ap.add_argument('--survey-roles',help='只做整板盘点，传网名到角色的 JSON 对象')
    for key in ('chips','sources','rules','ground'):
        ap.add_argument('--'+key)
    a = ap.parse_args()
    try:
        board = rt.read(a.board)
        evidence={k:getattr(a,k) for k in ('chips','sources','rules','ground')}
        inputs=None
        if any(evidence.values()):
            require(not a.survey_roles and all(evidence.values()),'电气约束试排须同时给 chips、sources、rules、ground')
            inputs={k:rt.read(v) for k,v in evidence.items()}
        if a.survey_roles:
            require(not a.job and not a.intent,'整板盘点只需角色表')
            result = survey(board,rt.read(a.survey_roles))
            print('queue',result['queue'],'modules',result['modules'])
        else:
            require(a.job and a.intent,'需 --job --intent 或 --survey-roles')
            result = solve(board,rt.read(a.job),rt.read(a.intent),electrical_inputs=inputs)
            print(result['status'],'selected',result['selected'],'moves',result.get('moves'))
            for t in result['trials']:
                print(t['id'],t['state'],t['rejected'],[{k:r[k] for k in ('order','kept','removed','failed')} for r in t['attempts']])
            print('modules',result['survey']['modules'],'critical',result['survey']['queue']['critical'])
            print('has_candidate','candidate' in result,'cuts',result.get('cuts'),'metrics',result.get('metrics'))
            print('not_checked',result['not_checked'])
        lt.save(a.json_out,result)
        return int(result['status']=='BLOCK')
    except (ValueError,TypeError,KeyError,IndexError,OSError,AttributeError,ArithmeticError) as exc:
        print('BLOCKED',exc,file=sys.stderr)
        return 2


if __name__=='__main__':
    lt._utf8()
    sys.exit(main())

