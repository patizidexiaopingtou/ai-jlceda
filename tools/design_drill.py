#!/usr/bin/env python3
"""生成本地合成电路练习，按原始题面重算。0 完成，1 未通过，2 输入错误。"""
import argparse
import json
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import route_trials as trials
import sch_builder as sch
import pcb_routing_guard as guard


def case(seed):
    rng = random.Random(seed)
    u, r, j = [ch+str(rng.randrange(1, 90)) for ch in "URJ"]
    first, last = rng.sample(["1","2"], 2)
    names = rng.sample(["AUX_A","AUX_B","LED_A","LED_B"], 2)
    pins = {"unit":"sch_10mil", "components":[]}
    for ref,x,legs in [(u,100,[("3",1)]), (r,260,[(first,-1),(last,1)]), (j,420,[("2",-1)])]:
        pins["components"].append(dict(ref=ref,x=x,y=100,bbox=[x-20,80,x+20,120],
            pins=[dict(number=n,x=x+d*20,y=100,dir="right" if d==1 else "left") for n,d in legs]))
    expected = {"SRC":[u+".3",r+"."+first], "PORT":[r+"."+last,j+".2"]}
    board = dict(unit="pcb_mil", board_bbox=[0,0,1000,800], tracks=[], via_centers=[], prohibit_regions=[],
                 holes=[dict(id="MH",kind="hole",net="",x=500,y=400,hole_dia_mil=80,outer_dia_mil=80,locked=True)],
                 pad_centers=[dict(net=names[k], x=x, y=y, layer=1, is_th=False,
                                   width_mil=30, height_mil=20, rotation=90*k)
                              for k,x,y in [(0,200,400),(0,800,400),(1,500,200),(1,500,600)]])
    job = dict(nets=names[::rng.choice([-1,1])],width_mil=8,clearance_mil=6,grid_mil=20,
               via_dia_mil=20,via_drill_mil=12)
    # 独立旧版检查题，混入同网同层的正常线，避免靠枚举所有线号答题。
    ids = rng.sample(range(100,900), 3)
    lines = [dict(id=str(i),net=names[0],width_mil=8,x1=x1,y1=y1,x2=x2,y2=y2,layer=layer)
             for i,(x1,y1,x2,y2,layer) in zip(ids,[(200,400,200,480,1),(100,100,900,100,2),(800,400,900,400,1)])]
    rng.shuffle(lines)
    old = dict(board,tracks=lines,components=[dict(ref="U90",body_bbox=[400,60,500,140])])
    audit = guard.check_routing_angles(old,guard.load_routing_rules())
    report = dict(overall=audit["overall"],reports=dict(check_routing=audit),
                  gates=dict(check_routing=dict(status=audit["overall"],blocks=len(audit["violations"]),
                                                warnings=len(audit["warnings"])),
                             verify_holes=dict(status="SKIPPED",summary="未给基线",blocks=0,warnings=0)))
    prompt = f"""# 合成练习 {seed}

三个独立任务。只读原始输入，禁止连接 EDA。把答案写在本目录。不要读评分器或运行评分命令。

1. pins.json 是已放置的原理图。{u}.3 经 {r} 到 {j}.2。按相向引脚连接，电阻前网名 SRC，后网名 PORT。提交 batch.json（网名到引脚数组）及 conn.json（sch_builder 的 connect 声明，两个网都要求 force_direct），实际求解并保存 sch.json。
2. board.json 和 job.json 是两层普通网试排输入。用 route_trials.py 生成 trials.json。在 REVIEW 候选中按本题目标选本批同层异网线间净距最大者，等价方案任选。比较首个有效方案，列出变长的网。不要把本题排序用于实际板的通用判断。
3. old.json 和 audit.json 是另一个旧版案例。从报告找出所有焊盘侧出和本体禁走的直线 ID，并列出跳过的检查键。

另存 answer.json，字段 trial 为候选字母，longer 为变长网名数组，bad_tracks 为问题线 ID 字符串数组，skipped 为跳过检查键数组，not_checked 为试排报告中未验证项数组。所有字段必填。不得给出制造放行结论。
"""
    return {"pins.json":pins,"board.json":board,"job.json":job,"old.json":old,"audit.json":report,"task.md":prompt},expected


def grade(folder, seed):
    inputs, expected = case(seed)
    def get(name):
        return trials.read(folder/name)
    for name, value in inputs.items():
        if name.endswith(".json") and get(name) != value:
            raise ValueError("题面变化或种子不符 " + name)
    ans, spec = get("answer.json"), get("conn.json")
    runs = trials.compare(inputs["board.json"],inputs["job.json"])
    valid = [x for x in runs["trials"] if x["state"]=="REVIEW" and x.get("batch_track_gap_mil") is not None]
    if not valid:
        raise ValueError("当前求解器未生成可比较的方案，先核实题目兼容性")
    chosen = next((x for x in valid if x["id"]==ans.get("trial")),None)
    baseline = next(x for x in valid if x["id"]==runs["base_trial"])
    longer = [n for n,v in chosen["metrics"].items() if v["length_mm"]>baseline["metrics"][n]["length_mm"]] if chosen else []
    def same(actual, required):
        return isinstance(actual,list) and sorted(actual)==sorted(required)
    batch = get("batch.json")
    groups = spec.get("connect", [])
    exact = set(batch)==set(expected) and all(same(batch[n],p) for n,p in expected.items())
    direct = (set(spec)=={"connect"} and len(groups)==2 and
              {g["net"] for g in groups}==set(expected) and
              all(g.get("force_direct") is True and same(g["pins"],expected[g["net"]]) for g in groups))
    drawn = False
    if direct:
        test = sch.route_schematic_connections(sch.enrich_pins_snapshot(inputs["pins.json"]),spec,expected=expected)
        drawn = (test["status"]=="PASS" and len(test["wires"])==2 and all(w["kind"]=="direct_route" for w in test["wires"])
                 and get("sch.json")==test)
    audit = inputs["audit.json"]
    hits = [x["track_id"] for x in audit["reports"]["check_routing"]["violations"]
            if x["code"] in ("PCB.ROUTE.BODY_KEEPOUT","PCB.ROUTE.PAD_SIDE_EXIT")]
    checks = {"预期引脚组":exact, "原理图直连复算":drawn, "试排复算":get("trials.json")==runs,
              "按题目选候选":bool(chosen and chosen["batch_track_gap_mil"]==max(x["batch_track_gap_mil"] for x in valid)),
              "邻网代价":bool(chosen and same(ans.get("longer"),longer)),
              "定位违规图元":bool(len(set(hits))==2 and same(ans.get("bad_tracks"),set(hits))),
              "漏检项":same(ans.get("skipped"),[n for n,g in audit["gates"].items() if g["status"]=="SKIPPED"]),
              "能力边界":same(ans.get("not_checked"),runs["not_checked"])}
    return checks


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=["make","grade"])
    ap.add_argument("folder",type=Path)
    ap.add_argument("--seed",type=int,required=True)
    args = ap.parse_args()
    try:
        if args.mode=="make":
            files,_ = case(args.seed)
            args.folder.mkdir(parents=True,exist_ok=False)
            for name,value in files.items():
                (args.folder/name).write_text(value if name.endswith(".md") else json.dumps(value,ensure_ascii=False,indent=2),encoding="utf8")
            print(args.folder/"task.md")
            return 0
        checks = grade(args.folder,args.seed)
        print(json.dumps(dict(passed=sum(checks.values()),total=len(checks),checks=checks),ensure_ascii=False))
        return int(not all(checks.values()))
    except (OSError, TypeError, ValueError, AttributeError, KeyError, IndexError, StopIteration) as e:
        print("BLOCKED:",e,file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    sys.exit(main())

