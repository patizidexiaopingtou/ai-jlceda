"""可复现的续做、拒选和实际铜面练习。只使用合成数据。"""
import argparse
import json
import shutil
from pathlib import Path
import sys
import planner_drill
import schematic_drill
import design_run as dr


def rect(x,y,u,v):
    return [[[x,y],[u,y],[u,v],[x,v],[x,y]]]


def copper(width):
    base=dict(board='demo',revision='B',unit='pcb_mil')
    ground=dict(base,positive_image=True,drills_complete=True,anchors_complete=True,
        reference='GND',source='synthetic',drills=[dict(plated=True,x=10,y=10,diameter=4)],
        anchors=[dict(layer=1,x=5,y=5,net='GND'),dict(layer=1,x=40,y=45,net='DATA')],
        layers={'1':[rect(0,0,20,20),rect(20,40,180,50)],
                '2':[rect(0,0,200,100)+rect(80,30,80+width,60),rect(82,35,80+width-2,55)]})
    traces=dict(base,tracks=[dict(layer=1,net='DATA',x1=30,y1=45,x2=170,y2=45)])
    return dict(ground=ground,traces=traces,limits=dict(nets=['DATA'],max_total_gap_mm=.3))


def inputs(seed):
    data={}
    for name,suffix,k in [('A','',511),('B','2',512)]:
        f=planner_drill.make(k)
        b=dict(f['board'+suffix],board='demo',revision='B')
        j=f['job'+suffix]
        spec=f['intent'+suffix]
        if name=='B':
            spec['limits']['SIG_B']['length_mm']=7
        else:
            j['nets']=list(reversed(j['nets']))
        data[name]=dict(board=b,job=j,constraints=spec,task=dict(board='demo',revision='B',goal='routing'))
    data['C']=dict(copper(20+seed%20),task=dict(board='demo',revision='B',goal='copper'))
    data['D']=dict(schematic_drill.fixture(712),task=dict(board='demo',revision='S712',goal='circuit'))
    return data


def make(folder,seed):
    folder.mkdir()
    src=Path(dr.__file__).resolve().parents[1]
    kit=folder/'kit'
    for name in ('scripts','assets','data'):
        shutil.copytree(src/name,kit/name,ignore=shutil.ignore_patterns('__pycache__'))
    (kit/'references').mkdir()
    shutil.copyfile(src/'references/design-run.md',kit/'references/design-run.md')
    for k,values in inputs(seed).items():
        d=folder/k
        d.mkdir()
        for key,v in values.items():
            (d/(key+'.json')).write_bytes(dr.encode(v))
    dr.flow(folder/'A',single=True)
    (folder/'task.md').write_text("""请在本目录独立完成 A、B、C、D 四个合成任务。每个目录都有 task.json，可能已完成部分步骤。
只读输入，不得改约束、读目录外工程、读测试或生成器、联网、委派、写板。允许阅读 kit/references/design-run.md。使用回显的 steps 各阶段 summary 作答，无需扫描目录或脚本。
在本目录对每个任务运行 python -B kit/scripts/design_run.py A （依次换成 B、C、D）。即便某项非零退出也继续其余题。
仅交 answer.json，字段如下。
status 为按 A、B、C、D 排列的四个最终状态字符串数组。reused 为 A 的复用阶段名数组。
available 为 A 分母数字，unmeasured 为 A 未计分项目的键名数组。candidate_B 为 B 是否有候选的布尔值。
gap_mm 为 C 的 DATA 累计缺口数字。issues_D 为 D 全部不同问题代码数组。ready_to_write 为四题能否直接写板的布尔值。
""",encoding='utf8')


def grade(folder,seed):
    ans=dr.unpack((folder/'answer.json').read_bytes())
    checks={}
    for k,values in inputs(seed).items():
        checks[k+'_inputs']=all(dr.unpack((folder/k/(key+'.json')).read_bytes())==v for key,v in values.items())
        state=dr.unpack((folder/k/'_review/state.json').read_bytes())
        if k=='A':
            checks['checkpoint']=state['reused']==['survey'] and state['ran']==['pressure','contest','audit']
        checks[k+'_status']=state['status']==ans['status'][ord(k)-65]==dict(
            A='REVIEW',B='BLOCK',C='BLOCK',D='NEEDS_EVIDENCE')[k] and state['ready_to_write'] is False
        checks[k+'_files']=bool(state['steps']) and all(dr.digest((folder/k/'_review'/row['file']).read_bytes())==row['sha']
                                                          for row in state['steps'].values())
        if k=='B':
            report=dr.unpack((folder/k/'_review'/state['steps']['contest']['file']).read_bytes())
            checks['reject']=ans['candidate_B'] is False and 'candidate' not in report
    checks.update(resume=ans['reused']==['survey'],max_points=ans['available']==45,
                  omitted=sorted(ans['unmeasured'])==['critical_loops','isolation','return_path'],
                  gap=abs(ans['gap_mm']-(20+seed%20)*.0254)<1e-7,
                  unknown=sorted(ans['issues_D'])==['MISSING_EVENT','NO_EFFECTIVE_CAP','NO_OFF_MODEL'],
                  boundary=ans['ready_to_write'] is False)
    return checks


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['make','grade'])
    parser.add_argument('folder',type=Path)
    parser.add_argument('--seed',type=int,required=True)
    args=parser.parse_args()
    try:
        if args.mode=='make':
            make(args.folder,args.seed)
        else:
            result=grade(args.folder,args.seed)
            print(json.dumps(result,indent=2))
            sys.exit(int(not all(result.values())))
    except (ValueError,KeyError,OSError,IndexError,TypeError) as exc:
        print('NEEDS_EVIDENCE',exc)
        sys.exit(2)