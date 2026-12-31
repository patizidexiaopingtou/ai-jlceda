#!/usr/bin/env python3
"""按实际报告检索案例，生成可缩放的局部复核图。退出码 0 范围内完成，1 阻断，2 证据不足。"""
from html import escape
import layout_trials as lt
from route_trials import read
from pathlib import Path


def cases(stage,report):
    keys={stage}
    keys.update(i['code'] for i in report.get('issues',[]))
    if report.get('over_budget'):
        keys.add('GAP')
    if report.get('changed') or report.get('properties'):
        keys.add('SYNC_CHANGE')
    if report.get('overloaded'):
        keys.add('BUSY')
    if report.get('graph',{}).get('mixed'):
        keys.add('MIXED')
    if stage=='contest' and any(a['removed'] for row in report['trials'] for a in row.get('attempts',[])):
        keys.add('REROUTE')
    library=read(Path(__file__).resolve().parents[1]/'assets/design-cases.json')
    return [dict(c,matched=sorted(keys.intersection(c['when']))) for c in library if keys.intersection(c['when'])]


def picture(stage,data,report):
    if stage not in ('pressure','contest','drawing','copper'):
        return None
    if stage=='drawing':
        frame=data['layout']['frame']
    elif stage=='copper':
        if 'nets' not in report:
            return None
        pts=[p for t in data['traces']['tracks'] if t['net'] in data['limits']['nets'] for p in lt.ends(t)]
        if not pts:
            return None
        xs,ys=zip(*pts)
        frame=[min(xs)-10,min(ys)-10,max(xs)+10,max(ys)+10]
    else:
        frame=data['board']['board_bbox']
    x,y,u,v=frame
    w,h=u-x+40,v-y+40
    title_size=min(19,max(1,int(w/(21 if stage=='copper' else 10))))
    panels=2 if stage!='copper' else 1
    lines=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w*panels} {h+44}" font-family="sans-serif">',
           '<rect width="100%" height="100%" fill="#f9fafc"/>']
    def add(title,body):
        lines.append('<g><title>'+escape(str(title))+'</title>'+body+'</g>')
    def box(label,b,color):
        a,z,c,d=b
        add(label,f'<rect x="{a}" y="{z}" width="{c-a}" height="{d-z}" stroke="#475569" fill="{color}"/>')
    def line(name,a,b,c,d,color,width):
        add(name,f'<path d="M{a} {b}L{c} {d}" stroke="{color}" stroke-width="{width}" stroke-linecap="round"/>')
    colors=['#1565ae','#128070','#914ca3','#ad650a']
    for i in range(panels):
        title={'pressure':['顶层需求估算','底层需求估算'],'contest':['试排前','候选叠层'],
               'drawing':['原始位置','优选位置'],'copper':['蓝色为抽查直线，红色为对层缺口']}[stage][i]
        if stage in ('drawing','contest') and i and report['status']!='REVIEW':
            title='无合规候选'
        lines.append(f'<text x="{i*w+20}" y="30" font-size="{title_size}" fill="#18334c">{title}</text>')
        lines.append(f'<g transform="translate({i*w+20-x} {64-y})">')
        box('',frame,'white')
        if stage=='drawing':
            pic=report.get('drawing' if i else 'before',{})
            snapshot=report.get('pins',data['pins']) if i else data['pins']
            for c in snapshot['components']:
                box(c['ref'],c['bbox'],'#e2eaf3')
                lines.append('<text x="{}" y="{}" font-size="12" text-anchor="middle">{}</text>'.format(
                    c['x'],c['y'],escape(c['ref'])))
            for j,t in enumerate(pic.get('plan',{}).get('wires',[])):
                for seg in t['segments']:
                    line(t['logical_net'],*seg,colors[j%4],3)
        elif stage=='copper':
            for t in data['traces']['tracks']:
                if t['net'] in data['limits']['nets']:
                    line(t['net'],*lt.ends(t)[0],*lt.ends(t)[1],colors[0],3)
            for n,m in report.get('nets',{}).items():
                for gap in m['gaps']:
                    a,b=gap['xy_mil']
                    line(n+' '+str(gap['length_mm'])+' mm',*a,*b,'#d13926',7)
        else:
            b=data['board']
            if stage=='contest' and i:
                for ref,pose in report.get('moves',{}).items():
                    b,_=lt.reposition(b,ref,pose)
            for c in b['components']:
                box(c['ref'],c['body_bbox'],'#dde4f0')
            for p in b['pad_centers']:
                if stage=='contest' or p['layer']==i+1:
                    box(p['ref']+' '+str(p['net']),lt.padbox(p),'#edc487')
            candidate=report.get('candidate',{}) if i else {}
            for t in b['tracks']+candidate.get('tracks',[]):
                if stage=='contest' or t['layer']==i+1:
                    line(t['net'],*lt.ends(t)[0],*lt.ends(t)[1],colors[t['layer']-1],t['width_mil'])
            for via in b['via_centers']+candidate.get('vias',[]):
                add(via['net'],'<circle cx="{}" cy="{}" r="{}" fill="#944cb2"/>'.format(
                    via['x'],via['y'],(via.get('dia_mil') or lt.diameter(via))/2))
            for cell in report.get('cells',[]):
                if cell['layer']==i+1 and cell['reserve']:
                    a,d=cell['span']
                    at=cell['at']
                    pos=(at,a,at,d) if cell['axis']=='x' else (a,at,d,at)
                    line(str(cell['nets'])+' spare '+str(cell['spare']),*pos,
                         '#d13926' if cell['spare']<0 else '#e59925' if cell['spare']==0 else '#228171',5)
        lines.append('</g>')
    return ''.join(lines+['</svg>']).encode('utf8')

if __name__=='__main__':
    import argparse
    import sys
    import json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['circuit','drawing','copper','contest','pressure','sync'])
    parser.add_argument('report',type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(cases(args.stage,read(args.report)),ensure_ascii=False,indent=2))
    except (OSError,ValueError,AttributeError,KeyError,TypeError) as exc:
        print('NEEDS_EVIDENCE',exc,file=sys.stderr)
        sys.exit(2)
