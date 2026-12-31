#!/usr/bin/env python3
"""离线教学网格板审计。退出码 0 仅待核，1 违规，2 输入不足。"""
import argparse
from collections import defaultdict
import json
import re
import sys
from pathlib import Path
from route_trials import read


def require(ok,msg):
    if not ok:
        raise ValueError(msg)


def text(s):
    return isinstance(s,str) and s.strip()==s and 0<len(s)<=100 and s.isprintable()


def valid(*values):
    return all(type(x) is int for x in values)


def envelope(c):
    return (len(c['pins'])+1)//2-1


def pads(c):
    pins=list(c['pins'].items())
    mid=(len(pins)+1)//2
    for side,group in [(-1,pins[:mid]),(1,pins[mid:])]:
        d=side*(-1 if c.get('flip') else 1)
        for i,(name,n) in enumerate(group):
            yield name,n,c['x']+2*d,c['y']+2*i+1-len(group),d


def check_input(b):
    require(isinstance(b,dict) and valid(b['width'],b['height']) and
            8<=b['width']<=250 and 8<=b['height']<=250,'板宽高需 8–250 整数')
    require(isinstance(b['parts'],list) and 1<=len(b['parts'])<=150,'需要 1–150 个训练器件')
    seen=set()
    for c in b['parts']:
        r=c['ref']
        require(text(r) and '.' not in r and r.casefold() not in seen and text(c['value']),'位号重复或值缺失 '+str(r))
        seen.add(r.casefold())
        require(type(c['pins']) is dict and 1<=len(c['pins'])<=64 and
                all(text(p) and text(n) for p,n in c['pins'].items()),'引脚与网名必须为非空文本 '+r)
        require(valid(c['x'],c['y']) and all(type(c.get(k,False)) is bool for k in ('flip','locked')),
                '需整数坐标及布尔方向 '+r)
        require(c.get('edge') in (None,'left','right','top','bottom'),'edge 无效 '+r)
    require(isinstance(b.get('notes'),list) and all(isinstance(s,str) and s.strip() for s in b['notes']),'notes 需为文本列表')


def fixed(c):
    return c.get('locked',not c.get('edge') and bool(re.match(r'^(?:J|CN|P|USB|CON|MH)(?:[0-9_]|$)',c['ref'],re.I)))


def compare_intent(b,draft):
    check_input(draft)
    errors=[]
    if (b['width'],b['height'])!=(draft['width'],draft['height']):
        errors.append(dict(code='FRAME_CHANGED'))
    actual={c['ref']:c for c in b['parts']}
    if set(actual)!={c['ref'] for c in draft['parts']}:
        errors.append(dict(code='REF_SET'))
    for c in draft['parts']:
        r=c['ref']
        z=actual.get(r)
        if not z:
            continue
        if list(z['pins'].items())!=list(c['pins'].items()) or z['value']!=c['value']:
            errors.append(dict(code='PIN_ORDER_OR_BOM',ref=r))
        if z.get('edge')!=c.get('edge') or fixed(z)!=fixed(c):
            errors.append(dict(code='CONSTRAINT_CHANGED',ref=r))
        if fixed(c) and any(c.get(k,False)!=z.get(k,False) for k in ('x','y','flip')):
            errors.append(dict(code='FIXED_MOVED',ref=r))
    return errors


def package_check(ref,value,roles,physical=False):
    profiles=read(Path(__file__).resolve().parents[1]/'assets/package-profiles.json')
    tokens=set(re.findall(r'[A-Z0-9]+',value.upper()))
    matches=[p for p in profiles if p['mpn'] in tokens]
    if len(matches)!=1:
        return [],None
    p=matches[0]
    seen={}
    findings=[]
    aliases={'XTAL_IN':'OSC_IN','XTAL_OUT':'OSC_OUT','HSE_IN':'OSC_IN','HSE_OUT':'OSC_OUT'}
    for label,net in roles.items():
        key=aliases.get(label.upper(),label.upper())
        meta=dict(ref=ref,role=key,mpn=p['mpn'],source=p['source'],locator=p['locator'])
        if key in p['absent']:
            findings.append(dict(meta,code='UNAVAILABLE_FUNCTION'))
        elif key in p['pins']:
            number=p['pins'][key]
            if physical:
                if str(net)!=number:
                    findings.append(dict(meta,code='PACKAGE_PIN_NUMBER',actual=str(net),expected=number))
            elif seen.setdefault(number,net)!=net:
                findings.append(dict(meta,code='SHARED_PIN_SPLIT',pin=number,nets=[seen[number],net]))
    return findings,p


def evidence(parts):
    """型号线索与需补的证据分开列出，不能从型号名推导实测值。"""
    todo=[]
    for c in parts:
        value=c['value'].upper()
        ref=c['ref']
        def item(code,ask,source):
            todo.append(dict(ref=ref,code=code,verify=ask,source=source))
        if 'LM2596' in value:
            item('BUCK_COUT_ESR','复查固定或可调后缀、输出电容类型、有效容值、100 kHz ESR 上下限和纹波。只有陶瓷电容时不得默认稳定。',
                 'https://www.ti.com/lit/ds/symlink/lm2596.pdf')
        if 'IRLZ44N' in value:
            item('GATE_GUARANTEE','按最小门极驱动电压核对导通电阻与热损耗。不能把 4.5 V 条件的上限套用到 3.3 V。',
                 'https://www.infineon.com/part/IRLZ44N')
        if re.match(r'^(Y|X|XTAL)[_0-9]',ref,re.I) and len(c['pins'])==2:
            item('CRYSTAL_LOAD','按两只负载电容的串联等效和杂散电容复核 CL，核实起振裕量。不能把单只电容标称值视为 CL。',
                 'https://www.st.com/resource/en/application_note/an2867-guidelines-for-oscillator-design-on-stm8afals-and-stm32-mcusmpus-stmicroelectronics.pdf')
    return todo


def audit(b,draft=None):
    check_input(b)
    w,h=b['width'],b['height']
    inside=lambda x,y:0<x<w and 0<y<h
    faults=compare_intent(b,draft) if draft is not None else []
    def flag(code,**info):
        faults.append(dict(code=code,**info))
    bindings={}
    for c in b['parts']:
        findings,profile=package_check(c['ref'],c['value'],c['pins'])
        faults.extend(findings)
        if profile:
            bindings[c['ref']]=profile
    nets=defaultdict(list)
    links=defaultdict(lambda:defaultdict(set))
    owners={}
    solids={}
    lands={}
    wires=set()
    drilled=set()
    bad=set()
    def own(n,p):
        old=owners.setdefault(p,n)
        if old!=n:
            flag('SHORT',xy=p,nets=[old,n])
            bad.update([old,n])
        if p[2]==2 and (p[0],p[1],1) in lands:
            flag('PAD_PROJECTION',xy=p,net=n,pin=lands[p[0],p[1],1])
            bad.add(n)
        if p[:2] in solids:
            flag('BODY',xy=p,net=n,ref=solids[p[:2]])
            bad.add(n)
        links[n][p]
    for c in b['parts']:
        r=c['ref']
        x,y=c['x'],c['y']
        dy=envelope(c)
        if not (inside(x-3,y-dy) and inside(x+3,y+dy)):
            flag('OUTLINE',ref=r)
        if c.get('edge') and dict(left=x-4,right=w-4-x,top=y-dy-1,bottom=h-1-y-dy)[c['edge']]!=0:
            flag('EDGE',ref=r)
        for u in range(x-1,x+2):
            for v in range(y-dy,y+dy+1):
                if (u,v) in solids:
                    flag('OVERLAP',refs=[r,solids[u,v]])
                solids[u,v]=r
    for c in b['parts']:
        for name,n,x,y,d in pads(c):
            p=(x,y,1)
            if p in lands:
                flag('PAD_OVERLAP',xy=p)
                bad.add(n)
            lands[p]=c['ref']+'.'+name
            nets[n].append((p,(x+d,y,1)))
            own(n,p)
    def join(n,a,z):
        own(n,a)
        own(n,z)
        links[n][a].add(z)
        links[n][z].add(a)
    require(type(b['tracks']) is list and type(b['vias']) is list,'缺 tracks 或 vias')
    length=0
    for i,row in enumerate(b['tracks']):
        require(isinstance(row,list) and len(row)==6,'第 '+str(i)+' 段格式异常')
        n,l,x,y,u,v=row
        require(text(n) and valid(l,x,y,u,v),'线段需整数坐标')
        if n not in nets or l not in (1,2) or not inside(x,y) or not inside(u,v) or (x==u)==(y==v):
            flag('INVALID_TRACK',index=i,net=n)
            bad.add(n)
            continue
        dx=(u>x)-(u<x)
        dy=(v>y)-(v<y)
        while (x,y)!=(u,v):
            a=(x,y,l)
            x+=dx
            y+=dy
            z=(x,y,l)
            key=tuple(sorted((a,z)))
            if key in wires:
                flag('DUPLICATE',xy=a,net=n)
                bad.add(n)
            wires.add(key)
            join(n,a,z)
            length+=1
    for n,x,y in b['vias']:
        require(text(n) and valid(x,y),'过孔需整数坐标')
        if n not in nets or not inside(x,y) or (x,y) in drilled or (x,y,1) in lands:
            flag('VIA',net=n,xy=[x,y])
            bad.add(n)
            continue
        drilled.add((x,y))
        join(n,(x,y,1),(x,y,2))
    for n,pins in nets.items():
        if len(pins)<2:
            flag('SINGLE_PIN',net=n,pin=lands[pins[0][0]])
            bad.add(n)
            continue
        g=links[n]
        for p,z in pins:
            if g[p]!={z}:
                flag('EXIT' if g[p] else 'MISSING',net=n,pin=lands[p])
                bad.add(n)
        todo=[pins[0][0]]
        seen=set(todo)
        while todo:
            for k in g[todo.pop()]-seen:
                seen.add(k)
                todo.append(k)
        if len(seen)!=len(g):
            bad.add(n)
            flag('OPEN_OR_ISLAND',net=n)
        tips=[p for p,adj in g.items() if len(adj)<2 and p not in lands]
        if tips:
            bad.add(n)
            flag('STUB',net=n,xy=tips[0],count=len(tips))
    lengths=defaultdict(int)
    holes=defaultdict(int)
    for n,l,x,y,u,v in b['tracks']:
        lengths[n]+=abs(x-u)+abs(y-v)
    for n,x,y in b['vias']:
        holes[n]+=1
    per_net={n:dict(length_grid=lengths[n],vias=holes[n],pins=len(pp)) for n,pp in nets.items()}
    return dict(package_checks=bindings,evidence=evidence(b['parts']),status='BLOCK' if faults else 'REVIEW',ready_to_write=False,per_net=per_net,components=len(b['parts']),
                pins=len(lands),nets=len(nets),clean_nets=sorted(set(nets)-bad),length_grid=length,
                segments=len(b['tracks']),vias=len(b['vias']),issues=faults,
                not_checked=['actual_footprints','ratings','electrical_intent','clearance','impedance',
                             'reference_copper','native_ERC_DRC','manufacturing'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file',type=Path)
    parser.add_argument('--intent',type=Path)
    args=parser.parse_args()
    try:
        report=audit(read(args.file),read(args.intent) if args.intent else None)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        sys.exit(int(report['status']=='BLOCK'))
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,OSError) as exc:
        print('NEEDS_EVIDENCE',exc,file=sys.stderr)
        sys.exit(2)