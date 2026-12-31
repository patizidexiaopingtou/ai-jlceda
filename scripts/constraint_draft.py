#!/usr/bin/env python3
"""根据真实脚网、芯片卡与手册摘录生成专项复核草案。退出码 0 待复核，1 存在冲突，2 证据不足。"""
import argparse
import re
import sys
import electrical_review as er
from grid_verify import package_check
from route_trials import read


def generate(board,chips,sources):
    discovery=er.discover(board,chips)
    docs=er.extract(sources)
    cards={c['ref']:c for c in chips['chips']}
    issues=[]
    protected=set(discovery['protected'])
    pads=er.validate_board(board)
    valid=set()
    for ref,c in cards.items():
        package_issues,profile=package_check(ref,c.get('mpn',''),c['key_pins'],physical=True)
        if package_issues:
            issues.extend(package_issues)
            continue
        doc=docs.get(ref)
        if not doc or doc['identity']!=[c.get(k) for k in er.META]:
            issues.append(dict(ref=ref,code='SOURCE_IDENTITY'))
            continue
        conflicts=[]
        for location,line in doc['lines'].items():
            if line['pin']:
                name,num=line['pin']
                if name in c['key_pins'] and str(c['key_pins'][name])!=num:
                    conflicts.append(location)
        if conflicts:
            issues.append(dict(ref=ref,code='PIN_TABLE_CONFLICT',locations=conflicts))
            continue
        valid.add(ref)
    # 从已识别的敏感脚向两脚串件另一侧传播复核提示，不把供电和地扩散到所有支路。
    sensitive=set()
    boundaries=set()
    for ref,c in cards.items():
        for name,num in c['key_pins'].items():
            net=pads.get(ref,{}).get(str(num),{}).get('net')
            if not net:
                issues.append(dict(code='PIN_UNRESOLVED',ref=ref,pin=name))
            elif re.match(r'^(VCC|VDD|VSS|VIN|GND|AGND|DGND|PGND|AVDD|VSSA)',name,re.I):
                boundaries.add(net)
            elif re.match(r'^(SW|LX|FB|OSC_|XTAL|VREF|ADC|AIN|SENSE|CANH|CANL|USB|RS485)',name,re.I):
                sensitive.add(net)
    links={}
    for ref,part in pads.items():
        if len(part)==2 and re.fullmatch(r'(R|FB|F|L)\d+',ref,re.I):
            a,b=[p.get('net') for p in part.values()]
            if a and b and a!=b:
                links.setdefault(a,set()).add(b)
                links.setdefault(b,set()).add(a)
    propagated={}
    todo=sorted(sensitive-boundaries)
    while todo:
        net=todo.pop()
        for name in sorted(links.get(net,set())-sensitive-boundaries):
            if re.fullmatch(r'(?:GND|AGND|PGND|VCC|VDD|VSS|\+?\d+V\d*)',name,re.I):
                continue
            propagated[name]=net
            sensitive.add(name)
            todo.append(name)
    checks=[]
    candidates=[]
    for row in discovery['candidates']:
        ref,kind=row['ref'],row['kind']
        matches={k:line for k,line in docs.get(ref,{}).get('lines',{}).items()
                 if not line['pin'] and kind in line['topics']} if ref in valid else {}
        candidates.append(dict(row,citation_candidates=matches))
        if row['state']!='CANDIDATE' or ref not in valid or not matches:
            issues.append(dict(code=row['state'] if row['state']!='CANDIDATE' else 'MISSING_SOURCE_LINE',ref=ref,kind=kind))
            continue
        part={k:v[0]['ref'] for k,v in row['parts'].items()}
        if kind=='crystal':
            part['loads']=[part.pop('load_in'),part.pop('load_out')]
        checks.append(dict(id=ref+'_'+kind,kind=kind,ref=ref,nets=row['nets'],
                           pins={k:k for k in er.KINDS[kind]},
                           citation=next(iter(matches)) if len(matches)==1 else '',
                           source_checked=False,max_leg_mm=None,**part))
    for ref in discovery['unclassified']:
        issues.append(dict(code='NO_SUPPORTED_ROLE_SET',ref=ref))
    return dict(status='BLOCK' if any(i['code'] in ('SHORTED_ROLES','UNAVAILABLE_FUNCTION','PACKAGE_PIN_NUMBER') for i in issues) else 'NEEDS_EVIDENCE',
                ready_to_write=False,protected=sorted(protected|sensitive),via_series=propagated,
                candidates=candidates,issues=issues,
                draft=dict(revision=board['revision'],project_source='',checks=checks,quiet=[],reference=None),
                required=['independent_net_intent','datasheet_line_review','project_source','length_limits',
                          'quiet_zones','reference_plane','unclassified_devices'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for option in ('board','chips','sources','json-out'):
        parser.add_argument('--'+option,required=True)
    args=parser.parse_args()
    try:
        result=generate(read(args.board),read(args.chips),read(args.sources))
        er.lt.save(args.json_out,result)
        print(result['status'],len(result['draft']['checks']),'drafts',result['issues'])
        sys.exit(1 if result['status']=='BLOCK' else 2)
    except (OSError,KeyError,ValueError,TypeError,AttributeError,IndexError) as exc:
        print('NEEDS_EVIDENCE',exc,file=sys.stderr)
        sys.exit(2)