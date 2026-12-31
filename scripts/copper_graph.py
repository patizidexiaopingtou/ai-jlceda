#!/usr/bin/env python3
"""两层正片合并铜面与钻孔重建，按实际锚点标网，排除孤岛。可选依赖 Shapely 2。退出码 0 范围内完成，1 阻断，2 证据不足。"""
from collections import defaultdict
import reference_audit as ra
from layout_trials import finite, require


def reconstruct(g):
    try:
        import shapely as sh
        from shapely.geometry import Point,Polygon,mapping
    except ImportError as exc:
        raise ValueError('此分支需要 Shapely 2') from exc
    require(g['unit']=='pcb_mil' and g['source'] in ('gerber','rebuilt','synthetic') and
            set(g['layers'])=={'1','2'} and g['positive_image'] is True and
            g['drills_complete'] is True and g['anchors_complete'] is True,'需核实实际正片、完整孔表及锚点')
    ref=g['reference']
    require(isinstance(ref,str) and ref.strip() and g['anchors'],'缺少参考网或锚点')
    contact_witness_pct=1
    links=[]
    holes=[]
    for d in g['drills']:
        x,y,r=d['x'],d['y'],d['diameter']/2
        require(finite(x,y,r) and r>0 and type(d['plated']) is bool,'缺孔尺寸或金属化声明')
        p=Point(x,y)
        hole=p.buffer(r,quad_segs=32)
        holes.append(hole)
        if d['plated']:
            # 需全周有铜，宽度为几何接触见证，不能解释为工艺环宽。
            links.append((p.buffer(r*(1+contact_witness_pct/100),quad_segs=32).difference(hole),[x,y]))
    drillmask=sh.union_all(holes)
    planes={}
    parent={}
    def root(v):
        while parent[v]!=v:
            parent[v]=parent[parent[v]]
            v=parent[v]
        return v
    for layer in (1,2):
        polys=[]
        for poly in g['layers'][str(layer)]:
            for ring in poly:
                ra.ring_data(ring)
            p=Polygon(poly[0],poly[1:])
            require(p.is_valid and not p.is_empty,'铜区自交或孔洞无效')
            polys.append(p)
        pieces=sh.get_parts(sh.union_all(polys).difference(drillmask))
        require(all(p.geom_type=='Polygon' and p.is_valid and p.area>0 for p in pieces),'铜面拓扑异常')
        for i in range(len(pieces)):
            parent[layer,i]=(layer,i)
        planes[layer]=(pieces,sh.STRtree(pieces))
    def locate(layer,shape):
        pieces,index=planes[layer]
        found=[(layer,int(i)) for i in index.query(shape) if pieces[i].covers(shape)]
        require(len(found)==1,'接触点未落在唯一完整铜面 '+str(shape.bounds))
        return found[0]
    for annulus,xy in links:
        a,b=[locate(l,annulus) for l in (1,2)]
        parent[root(a)]=root(b)
    labels=defaultdict(set)
    for a in g['anchors']:
        n=a['net']
        require(type(a['layer']) is int and a['layer'] in (1,2) and finite(a['x'],a['y']) and
                isinstance(n,str) and n.strip(),'缺有效锚点')
        labels[root(locate(a['layer'],Point(a['x'],a['y'])))].add(n)
    ids={k for k,v in labels.items() if ref in v}
    require(ids,'参考网无锚点')
    conflicts=[sorted(v) for v in labels.values() if len(v)>1]
    stats=dict(reference_groups=len(ids),mixed=conflicts,plated_links=len(links),
               unlabeled_groups=len(set(map(root,parent))-set(labels)),
               anchors=len(g['anchors']),islands=len(parent))
    stats['split_nets']=sorted(n for n in set().union(*labels.values()) if sum(n in v for v in labels.values())>1)
    if conflicts or len(ids)!=1:
        return stats,None,None
    layers={'1':[],'2':[]}
    signal={}
    for (l,i) in parent:
        v=root((l,i))
        p=planes[l][0][i]
        if v in ids:
            layers[str(l)].append([[list(t) for t in ring] for ring in mapping(p)['coordinates']])
        if v in labels:
            n=next(iter(labels[v]))
            signal.setdefault((l,n),[]).append(p)
    return stats,dict(reference=ref,layers=layers,source=g['source'],unit=g['unit'],
                      revision=g['revision'],connectivity_verified=True),signal


def check(traces,ground,limits):
    try:
        return _check(traces,ground,limits)
    except Exception as exc:
        if type(exc).__module__.startswith('shapely'):
            raise ValueError('铜面几何处理失败 '+str(exc)) from exc
        raise


def _check(traces,ground,limits):
    require(all(traces[k]==ground[k] and traces[k] for k in ('board','revision','unit')),'铜面与走线板版不一致')
    require(set(limits)=={'nets','max_total_gap_mm'} and isinstance(limits['nets'],list),'核对检查网和缺口预算')
    info,connected,signal=reconstruct(ground)
    if connected is None:
        return dict(status='BLOCK',graph=info,reason='混网或参考锚点分裂')
    from shapely.geometry import LineString
    for t in traces['tracks']:
        if t['net'] not in limits['nets']:
            continue
        line=LineString(ra.lt.ends(t))
        require(any(p.covers(line) for p in signal.get((t['layer'],t['net']),[])),'待测直线未被同名信号铜完整覆盖')
    report=ra.audit(traces,connected,limits['nets'],limits['max_total_gap_mm'])
    report['graph']=info
    report['not_checked']=['trace_width_coverage','current_distribution','impedance','arcs','return_detour','EMC','plating_quality']
    if set(info['split_nets']).intersection(limits['nets']):
        report['status']='BLOCK'
    elif limits['max_total_gap_mm'] is None:
        report['status']='NEEDS_EVIDENCE'
    return report

if __name__=='__main__':
    import argparse
    import sys
    from pathlib import Path
    import design_run
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,help='同版 copper 任务包')
    args=parser.parse_args()
    try:
        if design_run.unpack((args.folder/'task.json').read_bytes())['goal']!='copper':
            parser.error('需 copper 任务包')
        sys.exit(design_run.main())
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.error(str(exc))
