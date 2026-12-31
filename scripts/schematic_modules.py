#!/usr/bin/env python3
"""原理图模块展开、参数及上下电工况与双向脚网复核。0 待复核，1 冲突，2 证据或输入不足。"""
import argparse
import json
import math
from pathlib import Path
import re
import sys

import hw_calc as hw
import layout_trials as lt
import route_trials as rt

require = lt.require
LIB = rt.read(Path(__file__).resolve().parents[1]/'assets'/'schematic-modules.json')


def text(s):
    return isinstance(s,str) and bool(s) and s==s.strip()


def pin_id(pin):
    require(text(pin) and re.fullmatch(r'[^.\s]+\.[^.\s]+',pin),'需要位号.脚号')
    return pin.split('.')[0]


def value(s,kind):
    """显式阻容单位。无单位电容和歧义写法不猜。"""
    require(text(s),'缺少实际阻容值')
    s = s.replace(' ','').replace('µ','u').replace('μ','u')
    if kind=='R':
        s = re.sub(r'(?i:ohms?)$|Ω$','',s)
        m = re.fullmatch(r'(\d+)([RkKM])(\d+)',s)
        if m:
            s = m[1]+'.'+m[3]+m[2]
        factors={'':1,'R':1,'k':1e3,'K':1e3,'M':1e6}
    else:
        factors={'pF':.001,'nF':1,'uF':1000,'mF':1e6,'F':1e9}
    m = re.fullmatch(r'(\d+(?:\.\d+)?)([A-Za-z]*)',s)
    require(m and m[2] in factors,'单位不明 '+s)
    result = float(m[1])*factors[m[2]]
    require(lt.positive(result),'器件值必须为正')
    return result


def pos(x):
    require(lt.positive(x),'需要正数')
    return x


def interval(x,zero=False):
    require(isinstance(x,list) and len(x)==2 and lt.finite(*x) and 0<=x[0]<=x[1]
            and (zero or x[0]>0),'需有序上下界')
    return x


def expand(intent):
    require(set(intent)=={'board','revision','modules','pins','nc','bom','stock_ohm','sequence'}
            and text(intent['board']) and text(intent['revision']),'核对板、版本及设计意图字段')
    require(isinstance(intent['modules'],list) and intent['modules'] and
            all(isinstance(intent[k],dict) for k in ('pins','nc','bom')),'需模块、引脚、NC 和 BOM')
    require(isinstance(intent['stock_ohm'],list) and all(lt.positive(x) for x in intent['stock_ohm']),'备选阻值应为欧姆数组')
    pins,parts,ids = {},{},set()

    def add(pin,net):
        pin_id(pin)
        require(text(net) and (pin not in pins or pins[pin]==net),'同脚多网或网名为空 '+pin)
        pins[pin]=net

    for mod in intent['modules']:
        require(set(mod)=={'id','kind','bind','nets','params','basis'} and text(mod['id']) and mod['id'] not in ids,
                '模块字段或标识不正确')
        ids.add(mod['id'])
        t,bind,nets = LIB[mod['kind']],mod['bind'],mod['nets']
        require(isinstance(bind,dict) and isinstance(nets,dict) and isinstance(mod['params'],dict)
                and set(nets)==set(t['ports']) and len(set(nets.values()))==len(nets),'缺少端口或不允许并网 '+mod['id'])
        roles = {p.split(':')[0] for group in t['ports'].values() for p in group}
        require(set(bind)==roles,'核对功能脚绑定 '+mod['id'])
        for k,kind in t['parts'].items():
            pair=bind[k]
            require(isinstance(pair,list) and len(pair)==2 and pair[0]!=pair[1] and pin_id(pair[0])==pin_id(pair[1]),
                    '两脚器件须明确同一器件的两个不同脚')
            ref=pin_id(pair[0])
            require(ref not in parts,'阻容重复占用 '+ref)
            parts[ref]=kind
        for group in t['same']:
            require(len({pin_id(bind[k]) for k in group})==1,'功能脚必须属于同一器件 '+mod['id'])
        used=set()
        for port,keys in t['ports'].items():
            for k in keys:
                role,_,idx=k.partition(':')
                pin=bind[role][int(idx)] if idx else bind[role]
                require(pin not in used,'模块中重复使用同一脚 '+str(pin))
                used.add(pin)
                add(pin,nets[port])
    for p,n in intent['pins'].items():
        add(p,n)
    for p,why in intent['nc'].items():
        pin_id(p)
        require(p not in pins and text(why),'NC 需独立理由且不能接网 '+p)
        pins[p]=''
    require(set(intent['bom'])==set(parts),'模块 BOM 和实际绑定的阻容位号不一致')
    for ref in parts:
        require(sum(pin_id(p)==ref for p in pins)==2,'两脚器件出现额外脚 '+ref)
    return pins,parts


def snapshot(doc,side):
    """独立展开两个单板快照，拒绝重复位号、重复焊盘和未经选择的多板数组。"""
    pins,values,props={},{},{}
    def put(ref,num,net):
        require(text(ref) and num is not None and text(str(num)),'引脚标识缺失')
        p=ref+'.'+str(num)
        pin_id(p)
        require(p not in pins and (net=='' or text(net)),'重复引脚或网名不明确 '+p)
        pins[p]=net
    if 'pad_centers' in doc:
        require(side=='PCB' and 'components' not in doc.get('netlist',{}),'核对板端输入')
        for p in doc['pad_centers']:
            put(p['ref'],p['pad_number'],p['net'])
    else:
        components=doc['components']
        require(isinstance(components,dict),'只接受已确认的单板网表')
        for item in components.values():
            attr=item['props']
            ref=attr['Designator']
            require(ref not in props and item['pinInfoMap'],'位号重复或器件无脚 '+ref)
            props[ref]=attr
            values[ref]=attr.get('Value')
            for num,p in item['pinInfoMap'].items():
                put(ref,num,p['net'])
    require(pins,side+' 引脚表为空')
    return pins,values,props


def sync_pair(rec):
    """只取画布位号和唯一标识同时一致的单一候选，不按数组位置或相似度猜测。"""
    def decode(obj):
        return json.loads(obj,object_pairs_hook=rt.unique) if isinstance(obj,str) else obj
    require(text(rec['board']) and not rec.get('error'),'原始快照缺板或采集失败')
    canvas=rec['pcbComponents']
    ids={c['designator']:c['uniqueId'] for c in canvas}
    require(ids and len(ids)==len(canvas)==len(set(ids.values())) and
            all(text(ref) and text(uid) for ref,uid in ids.items()),'画布位号或唯一标识缺失、重复')
    sch=decode(rec['schNetlist'])
    choices=rec['pcbNetlist']
    matches=[]
    for candidate in choices if isinstance(choices,list) else [choices]:
        raw=decode(candidate)
        items=raw['components']
        refs={c['props']['Designator']:c['props'].get('Unique ID') for c in items.values()}
        if len(items)==len(refs) and refs==ids:
            matches.append(raw)
    require(len(matches)==1,'画布未匹配到唯一 PCB 网表')
    pcb=matches[0]
    require(text(sch.get('projectId')) and sch['projectId']==pcb.get('projectId'),'工程标识缺失或不一致')
    return sch,pcb


def compare_sync(rec):
    sch,pcb=sync_pair(rec)
    left,_,a=snapshot(sch,'SCH')
    right,_,b=snapshot(pcb,'PCB')
    missing=sorted(left.keys()-right.keys())
    extra=sorted(right.keys()-left.keys())
    changed=[dict(pin=p,sch=left[p],pcb=right[p]) for p in sorted(left.keys()&right.keys()) if left[p]!=right[p]]
    props=[]
    for ref in sorted(a.keys()&b.keys()):
        for field in ('Unique ID','Manufacturer Part','Footprint','Value'):
            x,y=a[ref].get(field),b[ref].get(field)
            if x!=y:
                props.append(dict(ref=ref,field=field,sch=x,pcb=y))
    return dict(status='BLOCK' if missing or extra or changed or props else 'REVIEW',
                board=rec['board'],components=len(b),schematic_pins=len(left),pcb_pins=len(right),
                missing_from_pcb=missing,extra_on_pcb=extra,changed=changed,properties=props,
                not_checked=['independent_design_intent','NC_authorization','physical_copper','timing','native_ERC_DRC'])


def calculate(mod,bom,stock,issue):
    label,kind,params=mod['id'],mod['kind'],mod['params']
    def block(code,**kw):
        issue('BLOCK',code,label,**kw)
    def need(code,**kw):
        issue('NEEDS_EVIDENCE',code,label,**kw)
    def passive(role):
        ref=pin_id(mod['bind'][role][0])
        part=bom[ref]
        q=value(part['value'],LIB[kind]['parts'][role])
        pct=part['tol_pct']
        require(lt.finite(pct) and 0<=pct<100,'容差需为百分数')
        return q,q*(1-pct/100),q*(1+pct/100)
    def window(lo,hi,band,code):
        a,b=interval(band)
        if lo<a-1e-10 or hi>b+1e-10:
            block(code,low=lo,high=hi,allowed=[a,b])
    if kind in ('feedback','divider'):
        a,amin,amax=passive('top')
        b,bmin,bmax=passive('bottom')
        if kind=='feedback':
            require(set(params)=={'vref_v','target_v','allowed_v'},'检查反馈参数')
            low,high=interval(params['vref_v'])
            ideal=hw.calc_divider(target_vout_v=pos(params['target_v']),vref_v=(low+high)/2,r_bot_ohm=b)['r_top_ohm']
            def bounds(q):
                return low*(1+q*amin/a/bmax),high*(1+q*amax/a/bmin)
        else:
            require(set(params)=={'vin_v','allowed_v'},'检查分压参数')
            low,high=interval(params['vin_v'])
            ideal=None
            def bounds(q):
                return low*bmin/(q*amax/a+bmin),high*bmax/(q*amin/a+bmax)
        lo,hi=bounds(a)
        window(lo,hi,params['allowed_v'],'VOLTAGE_RANGE')
        l,h=params['allowed_v']
        valid=[v for v in stock if l<=bounds(v)[0] and bounds(v)[1]<=h]
        return dict(range_v=[lo,hi],ideal_top_ohm=ideal,stock_top_ohm=sorted(valid,key=lambda v:abs(v-(ideal or a))))
    if kind=='i2c_pullup':
        require(set(params)=={'vdd_max_v','cb_max_pf','tr_max_ns','vol_v','iol_ma','mode','parallel_ohm'},'检查上拉参数')
        r,rlo,rhi=passive('pull')
        v,cb,tr,vol,iol=[pos(params[k]) for k in ('vdd_max_v','cb_max_pf','tr_max_ns','vol_v','iol_ma')]
        result=hw.calc_i2c_pullup(v,cb,mode=params['mode'],tr_ns=tr,vol_v=vol,iol_ma=iol)
        lower=(v-vol)*1000/iol
        upper=tr*1000/(hw.load_const()['i2c']['tr_factor']*cb)
        others=params['parallel_ohm']
        require(isinstance(others,list),'并联上拉清单应为数组')
        pairs=[interval(v) for v in others]
        def bounds(q):
            return [1/(r/(q*extreme)+sum(1/p[i] for p in pairs)) for i,extreme in enumerate((rlo,rhi))]
        def ok(q):
            lo,hi=bounds(q)
            return result['feasible'] and lo>=lower and hi<=upper
        if not ok(r):
            block('PULLUP_RANGE')
        return dict(allowed_ohm=[lower,upper],effective_ohm=bounds(r),cb_within_spec=result['cb_within_spec'],
                    stock_ohm=sorted(v for v in stock if ok(v)))
    if kind=='rc_filter':
        require(set(params)=={'allowed_hz'},'检查滤波参数')
        r,rlo,rhi=passive('series')
        c,clo,chi=passive('shunt')
        lo,hi=1e9/(2*math.pi*rhi*chi),1e9/(2*math.pi*rlo*clo)
        window(lo,hi,params['allowed_hz'],'FILTER_RANGE')
        return dict(fc_hz=hw.calc_rc_filter(r,c)['fc_hz'],range_hz=[lo,hi])
    if kind=='bypass':
        require(set(params)=={'effective_min_nf','required_nf'},'检查去耦参数')
        c,_,cmax=passive('cap')
        q=params['effective_min_nf']
        if q is None:
            need('NO_EFFECTIVE_CAP')
        else:
            require(pos(q)<=cmax,'有效容量下限和标称容差冲突')
            if q<pos(params['required_nf']):
                block('BYPASS_CAP')
        return dict(nominal_nf=c,effective_min_nf=q)
    require(kind=='series_io','未知模块')
    _,rmin,_=passive('series')
    model=params['model']
    if model=='unknown':
        need('NO_OFF_MODEL')
        return dict(model=model)
    v=pos(params['high_max_v'])
    off=dict(model=model,source_on=True,sink_on=False,high_max_v=v,r_min_ohm=rmin)
    if model=='ioff':
        require(set(params)=={'model','high_max_v','rated_off_v','leak_max_ua','allowed_ua'},'检查断电容限参数')
        if v>pos(params['rated_off_v']) or pos(params['leak_max_ua'])>pos(params['allowed_ua']):
            block('IOFF_RANGE')
    else:
        require(model=='clamp' and set(params)=={'model','high_max_v','vf_min_v','limit_ma','sink_load_min_ma'},
                '仅支持独立确认的钳位模型、Ioff 或 unknown')
        vf,limit,load=params['vf_min_v'],pos(params['limit_ma']),params['sink_load_min_ma']
        require(lt.finite(vf) and vf>=0 and (load is None or lt.finite(load) and load>=0),'核对钳位压降和负载')
        calc=hw.calc_esd_backfeed(v,0,rmin,vf_v=vf,limit_ma=limit,vlow_load_ma=load)
        off['injection_ma']=calc['injection_current_ma']
        if not calc['within_limit']:
            block('INJECTION')
        if load is None:
            need('NO_OFF_LOAD')
        elif v>vf and (v-vf)*1000/rmin>=load:
            block('RAIL_LIFT_RISK')
    return off


def timing(intent,states,nets,issue):
    rules=intent['sequence']
    require(isinstance(rules,list),'时序要求须为数组')
    if not rules:
        issue('NEEDS_EVIDENCE','NO_TIMING_SCOPE','sequence')
        return []
    events=states['events_us'] if states else {}
    require(isinstance(events,dict),'时序事件须按名称索引')
    if not states or not text(states.get('source')):
        issue('NEEDS_EVIDENCE','NO_TIMING_SOURCE','sequence')
    rows=[]
    for phase in ('up','down','fault'):
        if not any(r['before'].startswith(phase+':') for r in rules):
            issue('NEEDS_EVIDENCE','MISSING_TIMING_PHASE',phase)
    for rule in rules:
        require(set(rule)=={'id','before','after','min_us','max_us','basis'} and text(rule['id'])
                and all(r['id']!=rule['id'] for r in rows),'时序字段或编号错误')
        label=rule['id']
        a,b=rule['before'],rule['after']
        require(a!=b and all(text(v) and v.partition(':')[0] in ('up','down','fault') and
                v.partition(':')[2] in nets and v.partition(':')[2] for v in [a,b])
                and a.partition(':')[0]==b.partition(':')[0],'事件必须绑定同一工况的真实网络')
        lo,hi=rule['min_us'],rule['max_us']
        require(lt.finite(lo) and lo>=0 and (hi is None or lt.finite(hi) and hi>=lo),'时序限值错误')
        row=dict(id=label,before=a,after=b)
        rows.append(row)
        if not text(rule['basis']):
            issue('NEEDS_EVIDENCE','NO_TIMING_BASIS',label)
        if events.get(a) is None or events.get(b) is None:
            issue('NEEDS_EVIDENCE','MISSING_EVENT',label,missing=[x for x in [a,b] if events.get(x) is None])
            continue
        x,y=interval(events[a],True),interval(events[b],True)
        delay=[y[0]-x[1],y[1]-x[0]]
        row['delay_us']=delay
        if delay[0]<lo or (hi is not None and delay[1]>hi):
            issue('BLOCK','TIMING_WINDOW',label,delay_us=delay)
    return rows


def review(intent,sch=None,pcb=None,states=None):
    pins,parts=expand(intent)
    issues=[]
    def issue(level,code,where,**detail):
        issues.append(dict(level=level,code=code,where=where,**detail))
    def need(code,where,**kw):
        issue('NEEDS_EVIDENCE',code,where,**kw)
    def block(code,where,**kw):
        issue('BLOCK',code,where,**kw)
    nets={}
    for p,n in sorted(pins.items()):
        if n:
            nets.setdefault(n,[]).append(p)
    for n,group in nets.items():
        if len(group)==1:
            need('SINGLE_PIN',n,pin=group[0])
    accepted={}
    for side,doc in [('SCH',sch),('PCB',pcb),('TIMING',states)]:
        if not doc or any(doc.get(k)!=intent[k] for k in ('board','revision')):
            need('WRONG_OR_MISSING_SNAPSHOT',side)
            continue
        if side=='TIMING':
            continue
        actual,values,props=accepted[side]=snapshot(doc,side)
        for p in sorted(actual.keys()|pins.keys()):
            if p not in actual:
                block('MISSING_PIN',p,side=side,expected=pins[p])
            elif p not in pins:
                block('EXTRA_PIN',p,side=side,actual=actual[p])
            elif pins[p]!=actual[p]:
                block('NC_CONNECTED' if not pins[p] else 'PIN_NET',p,side=side,expected=pins[p],actual=actual[p])
        for ref,kind in parts.items():
            expected=value(intent['bom'][ref]['value'],kind)
            if not values.get(ref):
                need('VALUE_UNVERIFIED',ref,side=side)
                continue
            try:
                same=math.isclose(value(values[ref],kind),expected,rel_tol=1e-10,abs_tol=0)
            except ValueError:
                need('VALUE_UNVERIFIED',ref,side=side,raw=values[ref])
                continue
            if not same:
                block('PART_VALUE',ref,side=side,expected=intent['bom'][ref]['value'],actual=values[ref])
    if len(accepted)==2:
        left,_,lprops=accepted['SCH']
        right,_,rprops=accepted['PCB']
        for p in sorted(left.keys()|right.keys()):
            if left.get(p)!=right.get(p):
                block('SCH_PCB_DIFF',p,sch=left.get(p),pcb=right.get(p))
        for ref in sorted(lprops.keys()&rprops.keys()):
            for key in ('Manufacturer Part','Footprint','Unique ID'):
                a,b=lprops[ref].get(key),rprops[ref].get(key)
                if a and b and a!=b:
                    block('PART_IDENTITY',ref,field=key,sch=a,pcb=b)
    calculations={}
    injections={}
    modeled_buses=set()
    for mod in intent['modules']:
        label=mod['id']
        if not text(mod['basis']):
            need('NO_MODULE_BASIS',label)
        calc=calculate(mod,intent['bom'],intent['stock_ohm'],issue)
        template=LIB[mod['kind']]
        entry=calculations[label]=dict(kind=mod['kind'],results=calc,review=template['review'],fault_check=template['failure'])
        if mod['kind']=='i2c_pullup':
            bus=mod['nets']['bus']
            if bus in modeled_buses:
                need('DUPLICATE_PULLUP_MODEL',bus)
            modeled_buses.add(bus)
        # 仅对可解析的阻容值差异重算。拓扑与容差仍沿用设计意图，不能据此接受错料。
        for side,(_,values,_) in accepted.items():
            observed=dict(intent['bom'])
            changes={}
            for role,kind in template['parts'].items():
                ref=pin_id(mod['bind'][role][0])
                try:
                    actual=value(values.get(ref),kind)
                except ValueError:
                    break
                if not math.isclose(actual,value(observed[ref]['value'],kind),rel_tol=1e-10,abs_tol=0):
                    observed[ref]=dict(observed[ref],value=values[ref])
                    changes[ref]=values[ref]
            else:
                if changes:
                    findings=[]
                    def observed_issue(level,code,where,**details):
                        findings.append(code)
                    try:
                        revised=calculate(mod,observed,intent['stock_ohm'],observed_issue)
                    except ValueError:
                        need('RECALC_UNAVAILABLE',label,side=side)
                    else:
                        entry.setdefault('alternate_values',{})[side]=dict(values=changes,results=revised,issues=findings)
        if calc.get('model')=='clamp' and 'injection_ma' in calc:
            dest=mod['nets']['sink_rail']
            injections.setdefault(dest,[]).append(label)
    for n,labels in injections.items():
        if len(labels)>1:
            need('SHARED_OFF_RAIL',n,paths=labels)
    valid=states and all(states.get(k)==intent[k] for k in ('board','revision'))
    sequence=timing(intent,states if valid else None,set(nets),issue)
    levels={i['level'] for i in issues}
    status='BLOCK' if 'BLOCK' in levels else 'NEEDS_EVIDENCE' if levels else 'REVIEW'
    return dict(status=status,board=intent['board'],revision=intent['revision'],issues=issues,
                pin_count=len(pins),expected_nets=nets,nc=intent['nc'],calculations=calculations,
                timing=sequence,not_checked=['actual_supply_waveforms','schematic_graphics','copper_connectivity',
                    'regulator_stability','absolute_ratings','native_ERC_DRC','physical_tests'])


def verify_drawing(raw,expected,plan):
    """从线段实际触点复核，不能靠 plan 写出的脚号自证。仅接受本批互不交叉的直连网络。"""
    anchors={}
    for c in raw['components']:
        for p in c['pins']:
            token=c['ref']+'.'+str(p['number'])
            require(token not in anchors and lt.finite(p['x'],p['y']),'锚点重复或坐标缺失')
            anchors[token]=[p['x'],p['y'],p['x'],p['y']]
    def box(seg):
        a,b,x,y=seg
        require(lt.finite(*seg) and ((a==x)!=(b==y)),'需要非零正交线段')
        return [min(a,x),min(b,y),max(a,x),max(b,y)]
    def touch(a,b):
        return all(a[i]<=b[i+2] and b[i]<=a[i+2] for i in (0,1))
    require(plan['status']=='PASS' and not plan.get('labels') and not plan.get('errors'),'本批需全部直连成功')
    traces={}
    for w in plan['wires']:
        n=w['logical_net']
        require(n in expected and n not in traces and w['kind']=='direct_route' and w['segments'],'连线分组异常')
        traces[n]=[box(s) for s in w['segments']]
    require(set(traces)==set(expected),'缺少已声明的网络')
    found={}
    for n,segments in traces.items():
        joined={0}
        todo=[0]
        while todo:
            a=segments[todo.pop()]
            for i,b in enumerate(segments):
                if i not in joined and touch(a,b) and any(
                        touch([p[0],p[1],p[0],p[1]],other)
                        for s,other in ((a,b),(b,a)) for p in (s[:2],s[2:])):
                    joined.add(i)
                    todo.append(i)
        require(len(joined)==len(segments),'直连几何存在断口或歧义交叉 '+n)
        require(not any(touch(s,t) for m,lines in traces.items() if m!=n for s in segments for t in lines),
                '两个直连网发生接触或交叉 '+n)
        found[n]=sorted(k for k,a in anchors.items() if any(touch(a,s) for s in segments))
        require(found[n]==sorted(expected[n]),'几何触点和独立意图不符 '+n)
    return found


def draw_batch(intent,raw,names):
    import sch_builder as sb
    require(raw.get('unit')=='sch_10mil' and all(raw.get(k)==intent[k] for k in ('board','revision')),
            '核对原理图坐标、板与版本')
    require(names and len(names)==len(set(names)),'指定本批不重复的网络')
    pinmap,_=expand(intent)
    wanted={n:sorted(p for p,net in pinmap.items() if net==n) for n in names}
    require(all(text(n) and len(pp)>=2 for n,pp in wanted.items()),'不能选空网、NC 或单脚网')
    spec=dict(connect=[dict(net=n,pins=pp,force_direct=True) for n,pp in wanted.items()])
    plan=sb.route_schematic_connections(sb.enrich_pins_snapshot(raw),spec,expected=wanted)
    return dict(expected=wanted,connections=spec,plan=plan,contacts=verify_drawing(raw,wanted,plan))



def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--json-out',required=True)
    ap.add_argument('--intent')
    ap.add_argument('--sync')
    ap.add_argument('--pins')
    ap.add_argument('--draw-net',action='append')
    for k in ('sch','pcb','states','batch-out'):
        ap.add_argument('--'+k)
    args=ap.parse_args()
    try:
        require(bool(args.pins)==bool(args.draw_net) and (not args.pins or args.intent),
                '直连需同时提供 --intent、--pins 和 --draw-net')
        if args.sync:
            require(not (args.sch or args.pcb),'不能同时使用原始同步快照和分离网表')
            rec=rt.read(args.sync)
            if not args.intent:
                require(not args.states and not args.batch_out,'无独立意图只能做两侧差异检查')
                result=compare_sync(rec)
                lt.save(args.json_out,result)
                print(result['status'],result['schematic_pins'],result['pcb_pins'])
                return int(result['status']=='BLOCK')
        require(args.intent,'需 --intent 或 --sync')
        data={k:rt.read(getattr(args,k)) for k in ('intent','sch','pcb','states') if getattr(args,k)}
        if args.sync:
            sch,pcb=sync_pair(rec)
            require(text(rec.get('revision')),'完整审查需原始同步记录有独立版本标识')
            for side,doc in (('sch',sch),('pcb',pcb)):
                data[side]=dict(doc,revision=rec['revision'],board=rec['board'])
        report=review(**data)
        if args.pins:
            if report['status']=='BLOCK':
                report['drawing_skipped']='解决设计阻断后再求解'
            else:
                try:
                    report['drawing']=draw_batch(data['intent'],rt.read(args.pins),args.draw_net)
                except ValueError as exc:
                    report['issues'].append(dict(level='BLOCK',code='DRAWING_REJECTED',where='batch',detail=str(exc)))
                    report['status']='BLOCK'
        if args.batch_out:
            require(not Path(args.batch_out).exists() and Path(args.batch_out).resolve()!=Path(args.json_out).resolve(),
                    '预期网表须写入新文件')
        lt.save(args.json_out,report)
        if args.batch_out:
            lt.save(args.batch_out,report['expected_nets'])
        print(report['status'],report['pin_count'],[(r['code'],r['where']) for r in report['issues']])
        print('timing',report['timing'])
        print('calculations',{k:v['results'] for k,v in report['calculations'].items()})
        return {'REVIEW':0,'BLOCK':1,'NEEDS_EVIDENCE':2}[report['status']]
    except (KeyError,OSError,TypeError,ValueError,AttributeError,ArithmeticError,IndexError) as exc:
        print('INVALID',exc,file=sys.stderr)
        return 2


if __name__=='__main__':
    lt._utf8()
    sys.exit(main())

