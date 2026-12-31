#!/usr/bin/env python3
"""手册文字证据、引脚拓扑及 PCB 电气复核。退出 0 待复核，1 阻断，2 证据不足或输入错误。"""
import argparse
from collections import defaultdict
import heapq
import math
import re
import sys
import unicodedata

import layout_trials as lt
import reference_audit
import route_trials as rt

require = lt.require
TOPICS = {
    'buck': r'\b(?:VIN|PGND|SW|buck|input capacitor|switch node)\b|输入电容|开关节点|降压',
    'bypass': r'\b(?:VDD\w*|VCC\w*|bypass|decoupl\w*)\b|去耦|旁路',
    'crystal': r'oscillat|crystal|OSC_IN|OSC_OUT|XTAL|晶体|晶振',
    'quiet': r'feedback|sensitive|analog|digital|noise|布局|干扰|模拟|数字|噪声',
    'return': r'ground|return path|GND|回流|接地',
}
UNIT = re.compile(r'(?<![\w.+\-])(\d+(?:\.\d+)?)\s*(mm|mils?|[pnuμ]F|[kM]?Hz|mV|V|mA|A)(?![A-Za-z])')
PIN = re.compile(r'^\s*([A-Z][A-Z0-9_]{1,19})\s+(\d+)\s+(?:[—–-]|[IOP](?:/O)?\b)')
META = ('mpn','package','datasheet_rev')
KINDS = {'buck':('VIN','PGND','SW','FB'), 'bypass':('VDD','VSS'),
         'crystal':('OSC_IN','OSC_OUT','VSS')}


def textval(x):
    return isinstance(x,str) and bool(x.strip())


def extract(sources):
    require(isinstance(sources,dict) and sources,'需按位号提供原厂资料摘录')
    found = {}
    for ref,doc in sources.items():
        require(textval(ref) and all(textval(doc[k]) for k in META+('locator',)) and
                isinstance(doc['pages'],dict) and doc['pages'],'缺料号、封装、手册版本、出处或页')
        rows = {}
        for page,body in doc['pages'].items():
            require(re.fullmatch('[1-9][0-9]*',page) and textval(body),'页码应为正整数，正文不能为空')
            for i,line in enumerate(body.splitlines(),1):
                value = unicodedata.normalize('NFKC',line).strip()
                topics = [k for k,pattern in TOPICS.items() if re.search(pattern,value,re.I)]
                pin = PIN.match(value)
                numbers = [dict(value=float(v),unit=u) for v,u in UNIT.findall(value)]
                modal = 'UNCLASSIFIED'
                if re.search(r'\b(?:must|shall|required)\b|必须|不得|禁止',value,re.I):
                    modal = 'REQUIREMENT_CANDIDATE'
                elif re.search(r'recommend|\bshould\b|as close|建议|尽量|推荐',value,re.I):
                    modal = 'GUIDANCE_CANDIDATE'
                if not topics and not pin:
                    if not numbers or modal=='UNCLASSIFIED':
                        continue
                    # 独立保留数值线索，不猜测跨行主语，必须回查原页。
                    topics=['unbound']
                rows[page+':'+str(i)] = dict(topics=topics,modal=modal,numbers=numbers,
                                             pin=list(pin.groups()) if pin else None)
        found[ref] = dict(locator=doc['locator'],identity=[doc[k] for k in META],lines=rows)
    return found


def protected_nets(board, chips):
    refs = {c['ref']:c for c in chips['chips']}
    require(refs and len(refs)==len(chips['chips']),'特性卡为空或位号重复')
    pinmap = defaultdict(set)
    for ref,c in refs.items():
        for name,num in c['key_pins'].items():
            if re.fullmatch(r'(?:VIN|PGND|AGND|DGND|GND|VCC|VDD|VSS|VDDA|VSSA|FB|SW|VOS|BST|LX|VREF|OSC_IN|OSC_OUT|XTAL|ADC|AIN|AVDD|AVSS)\w*',name,re.I):
                pinmap[ref,str(num)].add(name)
    return sorted({p['net'] for p in board['pad_centers'] if p.get('net') and
                   (p['ref'],str(p['pad_number'])) in pinmap})


def path(board,a,b):
    """只认可同网、同坐标的线段端点和实际过孔。忽略孔筒垂直长度。"""
    net = a['net']
    graph = defaultdict(list)
    def edge(p,q,length,via):
        graph[p].append((q,length,via))
        graph[q].append((p,length,via))
    for t in board['tracks']:
        if t['net']==net:
            x,y = lt.ends(t)
            edge(x+(t['layer'],),y+(t['layer'],),math.dist(x,y),0)
    for v in board['via_centers']:
        if v.get('net')==net:
            edge((v['x'],v['y'],1),(v['x'],v['y'],2),0.,1)
    start,goal = [(p['x'],p['y'],p['layer']) for p in (a,b)]
    if start==goal or not net or net!=b['net']:
        return None
    queue,seen = [(0.,0,start)],set()
    while queue:
        length,vias,u = heapq.heappop(queue)
        if u in seen:
            continue
        if u==goal:
            return length*.0254,vias
        seen.add(u)
        for v,d,k in graph[u]:
            if v not in seen:
                heapq.heappush(queue,(length+d,vias+k,v))
    return None


def validate_board(board):
    require(board['unit']=='pcb_mil' and textval(board['revision']),'需 pcb_mil 及快照版本')
    for k in ('tracks','via_centers','pad_centers'):
        require(isinstance(board[k],list),'需线、过孔和焊盘清单')
    for t in board['tracks']:
        require(textval(t['net']) and type(t['layer']) is int and t['layer'] in (1,2) and
                lt.finite(*lt.ends(t)[0],*lt.ends(t)[1]) and lt.positive(t['width_mil']),'直线数据不足')
    for v in board['via_centers']:
        require(lt.finite(v['x'],v['y']) and lt.positive(v['outer_dia_mil']),'过孔数据不足')
    pads = defaultdict(dict)
    for p in board['pad_centers']:
        ref,num = p['ref'],str(p['pad_number'])
        require(textval(ref) and p['pad_number'] is not None and num.strip() and num not in pads[ref]
                and lt.finite(p['x'],p['y']) and type(p['layer']) is int and p['layer'] in (1,2,12),
                '脚位重复或缺少坐标与层')
        pads[ref][num] = p
    require(pads,'无焊盘')
    return pads


def discover(board,chips):
    """按功能脚所接网络寻找外围件，保留同网的全部候选。"""
    pads = validate_board(board)
    protected = protected_nets(board,chips)
    candidates = []
    for card in chips['chips']:
        ref,keys = card['ref'],card['key_pins']
        for kind,roles in KINDS.items():
            if not all(role in keys for role in roles):
                continue
            ports = {k:pads[ref].get(str(keys[k])) for k in roles}
            found = dict(ref=ref,kind=kind,pins={k:str(keys[k]) for k in roles},parts={})
            candidates.append(found)
            if not all(p and p.get('net') for p in ports.values()):
                found['state']='MISSING_PIN'
                continue
            nets = found['nets'] = {role:p['net'] for role,p in ports.items()}
            if len(set(nets.values())) != len(roles):
                found['state']='SHORTED_ROLES'
                continue

            def search(key,pattern,*names):
                matches=[]
                for label,group in pads.items():
                    if not re.fullmatch(pattern,label,re.I):
                        continue
                    length=0.
                    for name in names:
                        hits=[p for p in group.values() if p.get('net')==nets[name]]
                        if len(hits)!=1:
                            break
                        a,b=ports[name],hits[0]
                        length+=math.hypot(a['x']-b['x'],a['y']-b['y'])*.0254
                    else:
                        matches.append(dict(ref=label,sum_pad_distance_mm=round(length,6)))
                found['parts'][key]=sorted(matches,key=lambda item:(item['sum_pad_distance_mm'],item['ref']))
            if kind=='buck':
                search('cap',r'C\d+','VIN','PGND')
                search('inductor',r'L\d+','SW')
            elif kind=='bypass':
                search('cap',r'C\d+','VDD','VSS')
            else:
                search('crystal',r'(?:Y|X|XTAL)\d+','OSC_IN','OSC_OUT')
                search('load_in',r'C\d+','OSC_IN','VSS')
                search('load_out',r'C\d+','OSC_OUT','VSS')
            found['state']='AMBIGUOUS_OR_MISSING' if any(len(v)!=1 for v in found['parts'].values()) else 'CANDIDATE'
    return dict(status='REVIEW' if len(set(c['ref'] for c in candidates))==len(chips['chips']) and all(c['state']=='CANDIDATE' for c in candidates)
                else 'NEEDS_EVIDENCE',candidates=candidates,protected=protected,
                unclassified=sorted({c['ref'] for c in chips['chips']}-{c['ref'] for c in candidates}),
                not_checked=['component_values','schematic_intent','actual_return_copper'])


def review(board,chips,sources,rules,ground=None):
    pads = validate_board(board)
    require(board['revision']==rules['revision'] and textval(rules['project_source']),'快照版本或项目预算出处不符')
    require(set(rules)=={'revision','project_source','checks','quiet','reference'} and
            isinstance(rules['checks'],list) and rules['checks'] and isinstance(rules['quiet'],list),'缺专项任务或字段异常')
    cards = {c['ref']:c for c in chips['chips']}
    protected = set(protected_nets(board,chips))
    docs = extract(sources)
    issues,measurements,used = [],{},set()
    def issue(level,code,where,**details):
        issues.append(dict(level=level,code=code,where=where,**details))
    def need(code,where,**kv):
        issue('NEEDS_EVIDENCE',code,where,**kv)
    def block(code,where,**kv):
        issue('BLOCK',code,where,**kv)
    for ref,card in cards.items():
        if not pads.get(ref):
            need('MISSING_DEVICE',ref)
        doc = docs.get(ref)
        if not doc or any(not textval(card.get(k)) for k in META) or doc['identity']!=[card[k] for k in META]:
            need('SOURCE_IDENTITY',ref)
            continue
        for key,row in doc['lines'].items():
            if row['pin']:
                role,num = row['pin']
                expected = card['key_pins'].get(role)
                if expected is not None and str(expected)!=num:
                    need('PIN_TABLE_CONFLICT',ref,line=key,pin=role)
    if any(board.get(k) for k in ('polylines','arc_endpoints','cutouts')):
        need('UNSUPPORTED_GEOMETRY','board')
    for task in rules['checks']:
        kind,ref = task['kind'],task['ref']
        require(kind in KINDS and ref in cards,'专项类型或芯片位号无效')
        card = cards[ref]
        if kind=='buck' and card.get('category')!='power_buck':
            need('BUCK_TYPE',ref)
        tag = task['id']
        require(textval(tag) and tag not in measurements,'专项任务 ID 为空或重复')
        need_keys = {'id','kind','ref','pins','nets','citation','source_checked','max_leg_mm'}
        need_keys.update({'crystal','loads'} if kind=='crystal' else {'cap'})
        if kind=='buck':
            need_keys.add('inductor')
        require(set(task)==need_keys and set(task['pins'])==set(task['nets'])==set(KINDS[kind]),
                '请逐项核对任务字段和功能脚 '+tag)
        limit = task['max_leg_mm']
        require(limit is None or lt.positive(limit),'项目单臂预算须为正数或 null')
        if limit is None:
            need('NO_PROJECT_LIMIT',tag)
        metrics = measurements[tag] = dict(kind=kind,ref=ref,citation=task['citation'],max_leg_mm=limit,legs=[])
        doc = docs.get(ref,{})
        line = doc.get('lines',{}).get(task['citation'])
        if not line or line['pin'] or kind not in line['topics'] or task['source_checked'] is not True:
            need('SOURCE_BINDING',tag)
        pins = {}
        require(len(set(task['pins'].values()))==len(KINDS[kind]),'同一个功能脚不能绑定两种角色')
        for role,key in task['pins'].items():
            if key!=role and not re.fullmatch(re.escape(role)+r'\d+',key):
                need('ROLE_BINDING',tag,role=role,key=key)
            require(textval(key) and textval(task['nets'][role]),'需独立确认的功能脚与网名')
            num = str(card['key_pins'].get(key,''))
            used.add((ref,kind,key))
            p = pads[ref].get(num)
            if not p:
                need('MISSING_PIN',tag,pin=key)
                continue
            if p.get('net')!=task['nets'][role]:
                block('PIN_NET',tag,pin=key,actual=p.get('net'),expected=task['nets'][role])
                continue
            pins[role]=p
            protected.add(p['net'])
        if kind in ('buck','bypass') and not re.fullmatch(r'C\d+',task['cap'],re.I):
            need('CHECK_CAP_ROLE',tag)
        if kind=='buck' and not re.fullmatch(r'L\d+',task['inductor'],re.I):
            need('CHECK_INDUCTOR_ROLE',tag)
        if len(set(task['nets'].values()))!=len(KINDS[kind]):
            block('SHORTED_ROLES',tag)
            continue
        if len(pins)!=len(KINDS[kind]):
            continue

        def matched(part,nets):
            if not textval(part) or not pads.get(part):
                need('MISSING_PART',tag,part=part)
                return None
            if part==ref:
                block('PART_IS_IC',tag,part=part)
                return None
            pair = {}
            for net in nets:
                hits=[p for p in pads[part].values() if p.get('net')==net]
                if len(hits)!=1:
                    block('PART_NET',tag,part=part,net=net,count=len(hits))
                    return None
                pair[net]=hits[0]
            return pair

        def leg(role,part,partner):
            a = pins[role]
            b = partner[a['net']]
            item = dict(role=role,to=part,net=a['net'],pad_distance_mm=round(math.dist(
                (a['x'],a['y']),(b['x'],b['y']))*.0254,6))
            metrics['legs'].append(item)
            found = path(board,a,b)
            if found is None:
                need('PATH_UNRESOLVED',tag,role=role,part=part)
                return
            dist,vias = found
            item.update(length_mm=round(dist,6),vias=vias)
            if limit is not None and dist>limit+1e-9:
                block('LEG_BUDGET',tag,role=role,part=part,actual_mm=round(dist,6),limit_mm=limit)
        if kind=='crystal':
            if not re.fullmatch(r'(Y|X|XTAL)\d+',task['crystal'],re.I) or any(
                    not re.fullmatch(r'C\d+',c,re.I) for c in task['loads']):
                need('CHECK_OSC_ROLES',tag)
            x,y = 'OSC_IN','OSC_OUT'
            pair = matched(task['crystal'],[pins[x]['net'],pins[y]['net']])
            require(isinstance(task['loads'],list) and len(task['loads'])==2 and
                    len(set(task['loads']+[task['crystal']]))==3,'仅支持已确认的分立晶体和两只独立负载电容')
            for role,cap in zip((x,y),task['loads']):
                if pair:
                    leg(role,task['crystal'],pair)
                load = matched(cap,[pins[role]['net'],pins['VSS']['net']])
                if load:
                    leg(role,cap,load)
                    leg('VSS',cap,load)
        else:
            pos,neg = ('VIN','PGND') if kind=='buck' else ('VDD','VSS')
            pair = matched(task['cap'],[pins[pos]['net'],pins[neg]['net']])
            if pair:
                for role in (pos,neg):
                    leg(role,task['cap'],pair)
                if all('length_mm' in x for x in metrics['legs']):
                    metrics['two_legs_mm'] = round(sum(x['length_mm'] for x in metrics['legs']),6)
            if kind=='buck':
                require(task['inductor']!=task['cap'],'电感与输入电容不能同位号')
                coil = matched(task['inductor'],[pins['SW']['net']])
                if coil:
                    leg('SW',task['inductor'],coil)
                metrics['feedback_net'] = pins['FB']['net']

    for ref,card in cards.items():
        keypins = card['key_pins']
        for key in keypins:
            kind = None
            if key=='VIN' and (card.get('category')=='power_buck' or {'PGND','SW'}<=set(keypins)):
                kind='buck'
            elif re.fullmatch(r'(?:[AD]?VDD|VCC)\w*',key):
                kind='bypass'
            elif key.startswith(('OSC_IN','XTAL_IN')):
                kind='crystal'
            if kind and (ref,kind,key) not in used:
                need('UNCHECKED_PIN',ref,pin=key,kind=kind)

    if not rules['quiet']:
        need('NO_ZONE_SCOPE','board')
    zones = []
    for zone in rules['quiet']:
        require(set(zone)=={'name','bbox','layers','allow'} and isinstance(zone['allow'],list)
                and all(textval(n) for n in zone['allow']),'静区需要明确允许网')
        z = {k:zone[k] for k in ('name','bbox','layers')}
        lt.geo.zones({'route_zones':[z]})
        require(z['layers']=='all' or all(l in (1,2) for l in z['layers']),'两层板静区层号不符')
        zones.append(z)
        for via,items in ((False,board['tracks']),(True,board['via_centers'])):
            for i,t in enumerate(items):
                if t.get('net') in zone['allow']:
                    continue
                if via:
                    a = b = (t['x'],t['y'])
                    radius = t['outer_dia_mil']/2
                else:
                    if z['layers']!='all' and t['layer'] not in z['layers']:
                        continue
                    a,b = lt.ends(t)
                    radius = t['width_mil']/2
                if lt.geo.touches(a,b,z['bbox'],radius):
                    block('QUIET_VIA' if via else 'QUIET_TRACK',z['name'],net=t.get('net'),index=i)
    return_report = None
    refspec = rules['reference']
    if refspec is None or ground is None:
        need('NO_REFERENCE','board')
    else:
        require(set(refspec)=={'net','signals','max_total_gap_mm'} and textval(refspec['net'])
                and isinstance(refspec['signals'],list),'需参考网、信号清单和缺口预算')
        if refspec['net']!=ground['reference'] or ground['revision']!=board['revision']:
            need('STALE_REFERENCE','board')
        elif ground['connectivity_verified'] is not True:
            need('UNVERIFIED_REFERENCE','board')
        elif set(refspec['signals'])-{t['net'] for t in board['tracks']}:
            need('MISSING_REFERENCE_TRACE','board',nets=sorted(set(refspec['signals'])-{t['net'] for t in board['tracks']}))
        else:
            return_report=reference_audit.audit(board,ground,refspec['signals'],refspec['max_total_gap_mm'])
            if refspec['max_total_gap_mm'] is None:
                need('NO_GAP_LIMIT','board')
            for name in return_report['over_budget']:
                block('REFERENCE_GAP',name,gap_mm=return_report['nets'][name]['gap_mm'])
    levels={f['level'] for f in issues}
    status='BLOCK' if 'BLOCK' in levels else 'NEEDS_EVIDENCE' if levels else 'REVIEW'
    return dict(status=status,revision=board['revision'],project_source=rules['project_source'],
                sources=docs,measurements=measurements,issues=issues,reference=return_report,
                protected=sorted(protected),route_zones=zones,
                not_checked=['source_authenticity','capacitor_effective_value','actual_current_path',
                             'loop_inductance','oscillator_startup','EMC','native_ERC_DRC'])


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--sources')
    ap.add_argument('--discover',action='store_true')
    ap.add_argument('--json-out',required=True)
    ap.add_argument('--extract',action='store_true')
    for name in ('board','chips','rules','ground'):
        ap.add_argument('--'+name)
    args=ap.parse_args()
    try:
        if args.discover:
            require(args.board and args.chips and not any((args.sources,args.rules,args.ground,args.extract)),
                    '发现模式仅使用 board 和 chips')
            report=discover(rt.read(args.board),rt.read(args.chips))
            lt.save(args.json_out,report)
            print(report['status'],[(c['ref'],c['kind'],c['state']) for c in report['candidates']])
            return 0 if report['status']=='REVIEW' else 2
        require(args.sources,'需 --sources')
        docs=rt.read(args.sources)
        if args.extract:
            require(not any((args.board,args.chips,args.rules,args.ground)),'提取模式仅使用资料和输出路径')
            sources=extract(docs)
            report=dict(status='REVIEW' if all(d['lines'] for d in sources.values()) else 'NEEDS_EVIDENCE',
                        sources=sources,binding='CANDIDATES_ONLY')
        else:
            require(args.board and args.chips and args.rules,'复核需 board、chips 和 rules')
            report=review(rt.read(args.board),rt.read(args.chips),docs,rt.read(args.rules),
                          rt.read(args.ground) if args.ground else None)
        lt.save(args.json_out,report)
        print(report['status'],[i['code'] for i in report.get('issues',[])])
        for name,row in report.get('measurements',{}).items():
            print(name,row)
        return {'REVIEW':0,'BLOCK':1,'NEEDS_EVIDENCE':2}[report['status']]
    except (OSError,TypeError,ValueError,ArithmeticError,KeyError,IndexError,AttributeError) as exc:
        print('INVALID',exc,file=sys.stderr)
        return 2


if __name__=='__main__':
    lt._utf8()
    sys.exit(main())

