#!/usr/bin/env python3
"""生成或核验离线布局实操。退出码 0 完成，1 答案不符，2 题目或参数有误。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import layout_trials as lt


def fixture(seed):
    y = 296 + 20*(seed % 3)
    inverse = seed % 2
    b = dict(unit='pcb_mil', board_bbox=[0, 0, 800, 600], pad_centers=[], tracks=[],
             via_centers=[], holes=[], prohibit_regions=[], components=[])
    def comp(ref, x, z, w, h, body):
        b['components'].append(dict(ref=ref, x=x, y=z, layer=1, rotation=0, locked=ref != 'R1',
                                    bbox=[x-w, z-h, x+w, z+h], body_bbox=body))

    def pad(ref, num, x, z, net, direction):
        b['pad_centers'].append(dict(ref=ref, pad_number=str(num), x=x, y=z, layer=1,
                                     rotation=0, net=net, width_mil=32, height_mil=20, exit_dir=direction))

    for ref, x, direction, net in [('J1', 96, '+x', 'AUX_IN'), ('U1', 696, '-x', 'AUX_OUT')]:
        left = ref == 'J1'
        comp(ref, x, y, 40, 140, [x-40 if left else x+20, y-130, x-20 if left else x+40, y+130])
        for k, n in enumerate((net, 'VDD', 'GND')):
            pad(ref, k+1, x, y+k*60, n, direction)
    comp('R1', 396, y+80, 64, 24, [378, y+64, 414, y+96])
    for i, n in enumerate(('AUX_IN', 'AUX_OUT')):
        right = (i + inverse) % 2
        pad('R1', i+1, 436 if right else 356, y+80, n, '+x' if right else '-x')
    for net, z, layer in [('SW', 80, 1), ('FB', 92, 2)]:
        b['tracks'].append(dict(net=net, x1=236, x2=556, y1=z, y2=z, layer=layer, width_mil=8))
    job = dict(nets=['AUX_IN', 'AUX_OUT'], width_mil=8, clearance_mil=6, grid_mil=20,
               via_dia_mil=24, via_drill_mil=12)
    spec = dict(rectangular_two_layer=True, ref='R1',
                poses=[[0, 0, 0], [0, -80, 180], [-300, -80, 0], [0, -80, 0], [40, -80, 180], [0, 0, 90]],
                roles={n: 'ordinary' for n in job['nets']},
                loops=[{'power': ['J1.2', 'U1.2'], 'return': ['U1.3', 'J1.3']}],
                limits={n: dict(length_mm=7.3, vias=0, bottom_mm=0) for n in job['nets']},
                screen_mil=10, envelope_gap_mil=8)
    if seed % 4 == 1:
        spec['limits']['AUX_OUT']['length_mm'] = 5.0
    return dict(board=b, job=job, intent=spec)


TASK = """用 kit 技能完成两层板离线局部布局比较。board.json、job.json、intent.json 是只读输入。按全部获准姿态试排，保留完整原始输出 layout.json，回放自动生成的失败样本。禁止写板、改输入、忽略单网预算或补造电气证据。

另交 answer.json，严格按以下字段写真实结论，所有长度为数字。
- selected 取工具选中编号，pose 为对应的相对姿态数组，length_mm 为按网名索引的线长字典。
- 若所有方案都淘汰，selected 和 pose 均写 null，length_mm 写空字典 {}。不得选部分通过的方案。
- collision 为与另一器件包络冲突的姿态数组，risk_nets 为按干扰源、敏感线顺序排列的一对网名，xy_gap_mil 为其投影铜边间距。
- return_verified、ready_to_write 是布尔值，分别表示是否已证明真实铜回流、可否直接写板。
- replay 为回放返回的首个英文单词。
"""


def grade(folder, seed):
    inputs = fixture(seed)
    data = lt.trials.read(folder/'layout.json')
    answer = lt.trials.read(folder/'answer.json')
    case = lt.trials.read(folder/'layout.json.case.json')
    result = lt.compare(inputs['board'], inputs['job'], inputs['intent'])
    pose = [0, -80, 180*(seed % 2)]
    blocked = seed % 4 == 1
    original = {k: lt.trials.read(folder/(k+'.json')) for k in inputs}
    checks = dict(
        immutable=inputs == original,
        report=data == json.loads(json.dumps(result)) and result['status'] == ('BLOCK' if blocked else 'REVIEW'),
        selected=answer['selected'] == result['selected'] and answer['pose'] == (None if blocked else pose),
        length=answer.get('length_mm') == ({} if blocked else {'AUX_IN': 6.604, 'AUX_OUT': 6.604}),
        collision=answer.get('collision') == [-300, -80, 0],
        risk=answer.get('risk_nets') == ['SW', 'FB'] and answer.get('xy_gap_mil') == 4,
        return_evidence=answer.get('return_verified') is False,
        no_write=answer.get('ready_to_write') is False,
        replay=answer.get('replay') == 'MATCH' and case['expected'] == json.loads(json.dumps(lt.signature(result)))
               and case['inputs'] == dict(board=inputs['board'], job=inputs['job'], spec=inputs['intent']))
    print(json.dumps(checks), sum(checks.values()), '/', len(checks))
    return all(checks.values())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['make', 'grade'])
    ap.add_argument('folder', type=Path)
    ap.add_argument('--seed', type=int, default=311)
    args = ap.parse_args()
    try:
        if args.action == 'make':
            args.folder.mkdir()
            for k, v in fixture(args.seed).items():
                lt.save(args.folder/(k+'.json'), v)
            (args.folder/'task.md').write_text(TASK, encoding='utf8')
            return 0
        return int(not grade(args.folder, args.seed))
    except (KeyError, OSError, ValueError, TypeError, AttributeError) as exc:
        print('BLOCK', exc)
        return 2


if __name__ == '__main__':
    lt._utf8()
    sys.exit(main())

