#!/usr/bin/env python3
"""离线局部布局与试线。退出码 0 待复核或回放一致，1 无解或回放不符，2 输入不足。"""
import argparse
import copy
import json
import itertools
import math
from pathlib import Path
from functools import lru_cache
import re
import sys

import pcb_escape as geo
import route_trials as trials
from pcb_router import line_distance, positive, _utf8


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def finite(*values):
    return all(type(v) in (int, float) and math.isfinite(v) for v in values)


@lru_cache(maxsize=1)
def high_speed():
    patterns = trials.router.load_rules()['pcb']['routing']['high_speed_net_patterns']
    return re.compile('|'.join(patterns), re.I)


def hints(net):
    patterns = {
        'return': r'[ADPS]?GND\d*|VSS\d*|RETURN',
        'power': r'[AD]?V(CC|DD|IN|OUT|BUS|BAT)\w*|VBAT|BAT|V\d+|\d+V\d*|PWR|POWER',
        'noisy': r'SW\d*|LX\d*|GATE|PWM\d*|PHASE\d*|BOOT',
        'sensitive': r'FB\d*|ADC\d*|AIN\d*|SENSE\w*|VREF\w*|REF|NTC',
        'special': r'\w*CLK\w*|XTAL\d*|OSC\w*|USB\w*|D[PM]|CAN[HL]|RF\d*|ANT|ETH|[RT]X[PN]|SDA|SCL|P|N|DQ\d*'
    }
    tokens = re.findall('[A-Z0-9]+', net.upper())
    result = {role for role, pattern in patterns.items() if any(re.fullmatch(pattern, s) for s in tokens)}
    if net.endswith(('+', '-')) or high_speed().search(net):
        result.add('special')
    return result


def ends(t):
    return (t['x1'], t['y1']), (t['x2'], t['y2'])


def electrical(board, job, spec):
    pins = {}
    for p in board['pad_centers']:
        key = str(p['ref']) + '.' + str(p['pad_number'])
        require(p['ref'] and str(p['pad_number'] or '').strip() and key not in pins, '引脚不唯一或不完整 ' + key)
        pins[key] = p['net']
    names = set(pins.values()) | {t['net'] for t in board['tracks']}
    roles = {n: hints(n) for n in sorted(names) if n}
    for n, r in spec['roles'].items():
        require(n in roles and r in ('ordinary', 'power', 'return', 'sensitive', 'noisy', 'special'), '请核对网及角色 ' + n)
        require(not roles[n] or r in roles[n] or r == 'special', '网名和声明冲突 ' + n)
        roles[n].add(r)
    for n in job['nets']:
        require(roles[n] == {'ordinary'}, n + ' 缺少普通网声明或命中保护角色，转专项复核')
    loops = []
    for loop in spec['loops']:
        require(set(loop) == {'power', 'return'}, '回路需供电和返回两臂')
        refs = []
        for role in ('power', 'return'):
            pair = loop[role]
            require(isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1], '回路端点不完整')
            a, b = pair
            net = pins[a]
            require(net and net == pins[b] and role in roles[net], '回路脚网不符 ' + a + ' ' + b)
            refs.append([k.rsplit('.', 1)[0] for k in pair])
        require(refs[0] == refs[1][::-1] and refs[0][0] != refs[0][1]
                and pins[loop['power'][0]] != pins[loop['return'][0]], '回路未按源→负载→源配对')
        loops.append(loop)
    noisy = [t for t in board['tracks'] if 'noisy' in roles.get(t['net'], ())]
    sensitive = [t for t in board['tracks'] if 'sensitive' in roles.get(t['net'], ())]
    nearby = []
    for a in noisy:
        for b in sensitive:
            gap = line_distance(a, b) - (a['width_mil'] + b['width_mil']) / 2
            if gap <= spec['screen_mil']:
                nearby.append(dict(nets=[a['net'], b['net']], layers=[a['layer'], b['layer']],
                                   xy_gap_mil=round(gap, 4), segments=[ends(a), ends(b)]))
    return dict(roles={n: sorted(r) or ['unknown'] for n, r in roles.items()},
                paired_pins_only=loops, proximity=nearby, loop_status='PIN_PAIRS_ONLY' if loops else 'UNKNOWN')


def inside(box, inner, gap=0):
    return all(box[i]+gap <= inner[i] and box[i+2]-gap >= inner[i+2] for i in range(2))


def overlaps(box, other, gap):
    return all(box[i] < other[i+2]+gap and box[i+2]+gap > other[i] for i in range(2))


def padbox(p):
    w, h = geo.dimensions(p, .0254)
    return [p['x']-w/2, p['y']-h/2, p['x']+w/2, p['y']+h/2]


def validate(board, job, spec, *, automatic=False):
    trials.options(board, job)
    require(all(isinstance(board.get(k, []), list) for k in ('components', 'route_zones')), '核对器件与禁区数组')
    require(geo.valid_box(board.get('board_bbox')) and spec['rectangular_two_layer'] is True
            and not any(board.get(k) for k in ('board_circle', 'polylines', 'arc_endpoints', 'pours',
                                               'fill_centers', 'prohibit_regions', 'cutouts')),
            '仅支持已确认的两层矩形板和直线铜，复杂几何另审')
    grouped = 'groups' in spec
    keys = {'groups','cuts'} if grouped else {'ref','poses'}
    if automatic:
        keys = {'windows','cuts'}
    require(set(spec) == keys | {'rectangular_two_layer', 'roles', 'loops', 'limits',
                          'screen_mil', 'envelope_gap_mil'} and isinstance(spec['loops'], list), '核对布局任务字段')
    require(positive(spec['screen_mil']) and positive(spec['envelope_gap_mil'])
            and job['via_dia_mil'] > job['via_drill_mil'], '检查间距、筛查距离及孔径')
    require(set(job['nets']) == set(spec['limits']), '每网都要有预算')
    for v in spec['limits'].values():
        require(set(v) == {'length_mm', 'vias', 'bottom_mm'} and positive(v['length_mm'])
                and type(v['vias']) is int and v['vias'] >= 0 and finite(v['bottom_mm']) and v['bottom_mm'] >= 0,
                '核对逐网长度、过孔数和底层预算')
    if automatic:
        require(isinstance(spec['windows'],dict) and len(spec['windows']) <= 8, '最多八个可动件')
        refs = sorted(spec['windows'])
        validate_cuts(board, spec['cuts'])
    elif grouped:
        refs, poses = module_poses(board, spec)
    else:
        refs = [spec['ref']]
        poses = spec['poses']
        require(isinstance(poses, list) and 2 <= len(poses) <= 12 and poses[0] == [0, 0, 0], '先列原位，共 2–12 组姿态')
        for pose in poses:
            require(isinstance(pose, list) and len(pose) == 3 and finite(*pose)
                    and pose[2] in (0, 90, 180, 270) and poses.count(pose) == 1, '姿态须唯一，角度为正交增量')
    frame = board['board_bbox']
    cells = [(frame[i+2]-frame[i])/job['grid_mil'] for i in (0, 1)]
    require((cells[0]+1)*(cells[1]+1) <= 500000, '离线局部试排网格超过五十万格，转专项求解')
    comps = {c['ref']: c for c in board['components']}
    require(len(comps) == len(board['components']), '器件位号重复')
    for c in comps.values():
        require(c['ref'] and type(c['layer']) is int and c['layer'] in (1, 2) and geo.valid_box(c['bbox']) and geo.valid_box(c.get('body_bbox'))
                and inside(c['bbox'], c['body_bbox']), '缺少可靠器件包络或本体')
    for ref in refs:
        c = comps[ref]
        require(c.get('locked') is False and finite(c['x'], c['y'], c['rotation']) and c['rotation'] % 90 == 0
            and geo.contains(c['bbox'], c['x'], c['y']), '核实可移动性、旋转中心和初始角度')
    moving = []
    for p in geo.pad_rules(board):
        comp = comps[p['ref']]
        require(type(p['layer']) is int and finite(p['x'], p['y'], p['rotation']) and p['rotation'] % 90 == 0
                and inside(comp['bbox'], padbox(p)), '核对焊盘角度、坐标与完整包络 ' + p['ref'])
        if p['ref'] in refs:
            require(p['layer'] == comp['layer'] and p['net'] in job['nets'] and not p.get('locked'), '移动件所有脚必须纳入任务')
            moving.append(p['net'])
        if p['net'] in job['nets']:
            require(len(p['_dirs']) == 1, '需要唯一的端头朝向 ' + p['ref'])
    if automatic:
        require(all(any(p['ref']==r for p in board['pad_centers']) for r in refs), '每个移动件都要有脚')
    elif grouped:
        require(set(moving)==set(job['nets']) and all(any(p['ref']==r for p in board['pad_centers']) for r in refs),
                '全部移动件须有脚，每网至少一个移动端')
    else:
        require(sorted(moving) == sorted(job['nets']), '只支持每网一个移动端、一个固定端')
    for t in board['tracks']:
        require(t['net'] and type(t['layer']) is int and finite(*ends(t)[0], *ends(t)[1]) and positive(t['width_mil']) and t['layer'] in (1, 2), '固定铜数据不完整')
    for h in board['holes'] + board['via_centers']:
        require(finite(h['x'], h['y']) and positive(diameter(h)), '孔尺寸不完整')
    require(all(positive(v.get('outer_dia_mil')) for v in board['via_centers']), '缺过孔外径')
    geo.zones(board)
    return poses if grouped and not automatic else None


def diameter(h):
    return h.get('outer_dia_mil') or h.get('hole_dia_mil')


def reposition(board, ref, pose):
    b = copy.deepcopy(board)
    c = next(o for o in b['components'] if o['ref'] == ref)
    x, y = c['x'], c['y']
    dx, dy, angle = pose
    turns = int(angle // 90)

    def point(u, v):
        a, z = u-x, v-y
        for _ in range(turns):
            a, z = -z, a
        return x+dx+a, y+dy+z

    for key in ('bbox', 'pad_bbox', 'body_bbox'):
        if c.get(key) is not None:
            a, z = point(*c[key][:2]), point(*c[key][2:])
            c[key] = [min(a[i], z[i]) for i in (0, 1)] + [max(a[i], z[i]) for i in (0, 1)]
    for p in [c] + [p for p in b['pad_centers'] if p['ref'] == ref]:
        p['x'], p['y'] = point(p['x'], p['y'])
        p['rotation'] = (p['rotation']+angle) % 360
        if 'exit_dir' in p:
            p['exit_dir'] = list(geo.DIRECTIONS)[(geo.DIRECTIONS[p['exit_dir']]//2+turns) % 4]
    return b, c


def placement_error(b, c, gap):
    box = c['bbox']
    if not inside(b['board_bbox'], box, gap):
        return 'EDGE'
    for other in b['components']:
        if other is not c and overlaps(box, other['bbox'], gap):
            return 'ENVELOPE ' + other['ref']
    for z in b.get('route_zones', []):
        if overlaps(box, z['bbox'], gap):
            return 'ZONE ' + z['name']
    for h in b['holes'] + b['via_centers']:
        p = h['x'], h['y']
        if geo.touches(p, p, box, diameter(h)/2 + gap):
            return 'HOLE_OR_VIA'
    for t in b['tracks']:
        if geo.touches(*ends(t), box, t['width_mil']/2 + gap):
            return 'FIXED_TRACE ' + t['net']


def copper_error(b, plan, gap):
    for via, objects in ((False, plan['tracks']), (True, plan['vias'])):
        for t in objects:
            if via:
                a = z = (t['x'], t['y'])
                r = t['dia_mil']/2
            else:
                a, z = ends(t)
                r = t['width_mil']/2
            d = r + gap
            if not all(inside(b['board_bbox'], p+p, d) for p in (a, z)):
                return 'COPPER_EDGE'
            for p in b['pad_centers']:
                if not via and (p['layer'] not in (12, t['layer']) or t['net'] == p['net']):
                    continue
                if geo.touches(a, z, padbox(p), d-1e-5):
                    return 'PAD_GAP ' + p['ref']
            for h in b['holes']:
                if trials.router._point_to_seg_dist(h['x'], h['y'], *a, *z) < diameter(h)/2 + d:
                    return 'HOLE_GAP'


def module_poses(board, spec):
    """穷举已批准的刚体姿态组合，全部相对初始快照。"""
    groups, cuts = spec['groups'], spec['cuts']
    require(isinstance(groups, list) and 1 <= len(groups) <= 4, '需要 1–4 个模块')
    refs = []
    count = 1
    for g in groups:
        require(set(g) == {'refs','pivot','poses'} and isinstance(g['refs'], list) and g['refs']
                and all(isinstance(r,str) and r.strip() for r in g['refs'])
                and isinstance(g['pivot'], list) and len(g['pivot']) == 2 and finite(*g['pivot']), '核对刚体位号与旋转中心')
        refs.extend(g['refs'])
        choices = g['poses']
        require(isinstance(choices,list) and 1 <= len(choices) <= 24 and choices[0] == [0,0,0], '每组原位放在首项')
        for p in choices:
            require(isinstance(p,list) and len(p)==3 and finite(*p) and p[2] in (0,90,180,270)
                    and choices.count(p)==1, '非法或重复的姿态')
        count *= len(choices)
    require(2 <= count <= 24 and 2 <= len(refs) <= 8 and len(set(refs))==len(refs), '限 2–8 个不同器件、2–24 种组合')
    validate_cuts(board,cuts)
    return refs, list(itertools.product(*(g['poses'] for g in groups)))


def validate_cuts(board,cuts):
    require(isinstance(cuts,list) and 1 <= len(cuts) <= 16, '指定 1–16 个需保留通道的截面')
    frame = board['board_bbox']
    for cut in cuts:
        require(set(cut)=={'name','axis','at','span','layer','reserve'} and cut['axis'] in ('x','y')
                and isinstance(cut['name'],str) and cut['name'].strip() and type(cut['reserve']) is int and cut['reserve']>=0
                and type(cut['layer']) is int and cut['layer'] in (1,2) and isinstance(cut['span'],list)
                and len(cut['span'])==2 and finite(cut['at'],*cut['span']), '核对截面、层和保留线数')
        i = int(cut['axis']=='y')
        require(frame[i]<cut['at']<frame[i+2] and frame[1-i]<=cut['span'][0]<cut['span'][1]<=frame[3-i], '截面超出板框')
    require(len(set(c['name'] for c in cuts))==len(cuts), '截面重名')



def move_groups(board, groups, poses):
    b = board
    comps = {c['ref']:c for c in board['components']}
    moved = []
    for g, (dx,dy,angle) in zip(groups,poses):
        u,v = g['pivot']
        for ref in g['refs']:
            c = comps[ref]
            a,z = c['x']-u,c['y']-v
            for _ in range(int(angle//90)):
                a,z = -z,a
            b,_ = reposition(b,ref,[u+a+dx-c['x'],v+z+dy-c['y'],angle])
            moved.append(ref)
    # 只在全体变换完成后测碰撞，移动过程中的临时重叠不参与判定。
    return b, [c for c in b['components'] if c['ref'] in moved]


def capacity(board, plan, cut, job):
    """用截面上可容纳的平行线数估计剩余空间。斜线用局部外包络保守计算。"""
    i = int(cut['axis']=='y')
    j = 1-i
    layer, at = cut['layer'], cut['at']
    gap, width = job['clearance_mil'], job['width_mil']
    start, end = cut['span']
    blocked = []

    def rect(box):
        if box[i]-gap-width/2 <= at <= box[i+2]+gap+width/2:
            blocked.append((box[j],box[j+2]))

    for p in board['pad_centers']:
        if p['layer'] in (layer,12):
            rect(padbox(p))
    for _,box,layers,_ in geo.zones(board):
        if layers is None or layer in layers:
            rect(box)
    for h in board['holes']+board['via_centers']+plan['vias']:
        r = (diameter(h) or h['dia_mil'])/2
        rect((h['x']-r,h['y']-r,h['x']+r,h['y']+r))
    for t in board['tracks'] + plan['tracks']:
        if t['layer'] != layer:
            continue
        a,b = ends(t)
        r = t['width_mil']/2
        pad = r+gap+width/2
        if min(a[i],b[i])-pad > at or max(a[i],b[i])+pad < at:
            continue
        if b[i] == a[i]:
            vals = [a[j], b[j]]
        else:
            vals = [a[j]+(b[j]-a[j])*min(1,max(0,(at+d-a[i])/(b[i]-a[i]))) for d in (-pad,pad)]
        blocked.append((min(vals)-r,max(vals)+r))
    free = []
    pos = start
    for lo,hi in sorted(blocked+[(end,end)]):
        if hi < start:
            continue
        if pos < min(lo,end):
            free.append(min(lo,end)-pos)
        pos = max(hi,pos)
        if pos>=end:
            break
    slots = sum(max(0,math.floor((w-gap+1e-8)/(width+gap))) for w in free)
    return dict(slots=slots, reserve=cut['reserve'], spare=slots-cut['reserve'])


def compare(board, job, spec):
    poses = validate(board, job, spec) or spec['poses']
    grouped = 'groups' in spec
    result = dict(status='BLOCK', electrical=electrical(board, job, spec), selected=None, trials=[],
                  not_checked=['actual_return_copper', 'coupling', 'timing', 'native_DRC', 'assembly', 'current_capacity'])
    best = None
    for i, pose in enumerate(poses):
        if grouped:
            b, moved = move_groups(board, spec['groups'], pose)
        else:
            b, c = reposition(board, spec['ref'], pose)
            moved = [c]
        reject = None
        for item in moved:
            reject = placement_error(b, item, max(job['clearance_mil'], spec['envelope_gap_mil']))
            if reject:
                if grouped:
                    reject = item['ref']+' '+reject
                break
        if reject:
            result['trials'].append(dict(id=str(i), pose=pose, state='BLOCK', reason=reject))
            continue
        for trial in trials.compare(b, job)['trials']:
            row = dict(id=str(i)+trial['id'], pose=pose, state='BLOCK', reason=trial['reason'])
            result['trials'].append(row)
            if trial['state'] != 'REVIEW':
                continue
            m = row['metrics'] = trial['metrics']
            excess = [n+'.'+k for n, limits in spec['limits'].items() for k, cap in limits.items() if m[n][k] > cap]
            row['warnings'] = trial['warnings']
            blocking = [w for w in trial['warnings'] if w.get('code') != 'PCB.ROUTE.TEARDROP_RECOMMENDED']
            row['reason'] = copper_error(b, trial['plan'], job['clearance_mil']) or excess or blocking
            if row['reason']:
                continue
            if grouped:
                cuts = row['cuts'] = {cut['name']:capacity(b,trial['plan'],cut,job) for cut in spec['cuts']}
                row['reason'] = ['CAPACITY '+name for name,r in cuts.items() if r['spare'] < 0]
                if row['reason']:
                    continue
            row['state'] = 'REVIEW'
            row['batch_track_gap_mil'] = trial['batch_track_gap_mil']
            rank = [round(sum(v[k] for v in m.values()), 4) for k in ('vias', 'bottom_mm', 'segments', 'length_mm')]
            if grouped:
                rank.insert(2, -min(r['spare'] for r in cuts.values()))
                rank += [sum(math.hypot(*p[:2]) for p in pose), sum(min(p[2],360-p[2]) for p in pose)]
            else:
                rank += [math.hypot(*pose[:2]), min(pose[2], 360-pose[2])]
            row['rank'] = rank
            if best is None or rank < best:
                best = rank
                result.update(status='REVIEW', selected=row['id'], plan=trial['plan'], metrics=m)
                if grouped:
                    result.update(components=moved, cuts=cuts, poses=pose)
                else:
                    result['component'] = c
    original = [r for r in result['trials'] if r['state'] == 'REVIEW' and r['pose'] == poses[0]]
    if original:
        base = min(original, key=lambda r: r['rank'])
        result['baseline'] = base['id']
        result['delta'] = {n: {k: round(v-base['metrics'][n][k], 4) for k, v in m.items()}
                           for n, m in result['metrics'].items()}
    else:
        result['baseline'] = None
    return result


def signature(result):
    return {k: result.get(k) for k in ('status', 'selected', 'baseline', 'trials', 'electrical', 'plan')}


def save(path, data):
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    with Path(path).open('x', encoding='utf8') as out:
        out.write(payload + '\n')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    for k in ('board', 'job', 'intent', 'json-out', 'replay'):
        ap.add_argument('--'+k)
    args = ap.parse_args(argv)
    try:
        paths = [args.board, args.job, args.intent, args.json_out]
        if args.replay:
            require(not any(paths), '回放只用 --replay')
            case = trials.read(args.replay)
            current = signature(compare(**case['inputs']))
            match = json.loads(json.dumps(current, allow_nan=False)) == case['expected']
            print('MATCH' if match else 'CHANGED', '仅比对历史行为，原结论仍为', current['status'])
            return int(not match)
        require(all(paths), '指定 --board --job --intent --json-out 或单独 --replay')
        inputs = dict(zip(('board', 'job', 'spec'), map(trials.read, paths[:3])))
        result = compare(**inputs)
        failures = [r['id'] for r in result['trials'] if r['state'] == 'BLOCK']
        if failures:
            path = args.json_out+'.case.json'
            require(not Path(args.json_out).exists(), '输出已存在')
            save(path, dict(inputs=inputs, expected=signature(result)))
            print('本地回放文件，含输入数据', path)
        save(args.json_out, result)
        print(result['status'], 'selected', result['selected'], 'baseline', result['baseline'], 'blocked', failures)
        for row in result['trials']:
            if row['id'] == result['selected'] or 'metrics' not in row and row['id'].isdigit():
                print(row['id'], row['pose'], row['state'], row['reason'], [w['code'] for w in row.get('warnings', [])])
        if 'cuts' in inputs['spec']:
            print('cuts',result.get('cuts'), 'poses',result.get('poses'))
        print('metrics', result.get('metrics'), 'delta', result.get('delta'))
        e = result['electrical']
        print(e['loop_status'], 'proximity', e['proximity'][:5], 'not_checked', result['not_checked'])
        return 0 if result['status'] == 'REVIEW' else 1
    except (ValueError, TypeError, KeyError, OSError, IndexError, AttributeError, ArithmeticError) as exc:
        print('BLOCKED:', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    _utf8()
    sys.exit(main())

