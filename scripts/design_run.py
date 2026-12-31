#!/usr/bin/env python3
"""可恢复的离线设计任务。只接受内置步骤和固定文件名。退出码 0 范围内完成，1 阻断，2 证据不足。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

import board_planner as bp
import schematic_modules as sm
import design_evidence as evidence

require = bp.require
STEPS = {
    'sync': ('sync',),
    'circuit': ('intent','sch','pcb','states'),
    'drawing': ('intent','pins','layout'),
    'survey': ('board','constraints'),
    'pressure': ('board','job','constraints'),
    'contest': ('board','job','constraints'),
    'audit': ('board','job','constraints'),
    'copper': ('traces','ground','limits'),
}
GOALS = {'sync':['sync'], 'circuit':['circuit'], 'drawing':['circuit','drawing'],
         'survey':['survey'], 'routing':['survey','pressure','contest','audit'], 'copper':['copper']}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False,allow_nan=False,sort_keys=True,indent=2).encode('utf8')


def unpack(data):
    value=json.loads(data.decode('utf-8-sig'),object_pairs_hook=bp.rt.unique)
    encode(value)
    return value


def write(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
        tmp=Path(f.name)
    try:
        os.replace(tmp,path)
    finally:
        if tmp.exists():
            tmp.unlink()


def execute(stage,task,data,previous):
    if stage=='sync':
        return sm.compare_sync(data['sync'])
    if stage=='circuit':
        return sm.review(**data)
    if stage=='drawing':
        import drawing_trials
        return drawing_trials.compare(**data)
    if stage=='survey':
        return bp.survey(data['board'],data['constraints']['roles'])
    if stage=='copper':
        import copper_graph
        return copper_graph.check(**data)
    import design_contest as dc
    board=data['board']
    if 'electrical' in data:
        board,_=bp.prepare_electrical(board,data['job'],data['electrical'])
    args=(board,data['job'],data['constraints'])
    if stage=='pressure':
        return dc.pressure(*args)
    if stage=='contest':
        return dc.contest(*args)
    if stage=='audit':
        return dc.audit(*args,previous['contest'])
    raise ValueError(stage)


def flow(folder, single=False, fresh=False):
    folder=Path(folder).resolve(strict=True)
    def read(key):
        path=folder/(key+'.json')
        require(path.resolve().parent==folder,'输入不能引用目录外文件')
        return path.read_bytes()
    task=unpack(read('task'))
    require(set(task)=={'board','revision','goal'} and all(sm.text(v) for v in task.values())
            and task['goal'] in GOALS,'task 仅填 board、revision 和受支持的 goal')
    stages=GOALS[task['goal']]
    out=folder/'_review'
    out.mkdir(exist_ok=True)
    require(out.resolve()==out,'输出目录不能重定向')
    state=out/'state.json'
    def safe(path):
        require(path.resolve().parent==out and not path.is_symlink(),'检查缓存文件位置')
        return path
    safe(state)
    ident=digest(encode(task))
    # 保留成功检查点。失败尝试不替换最近一次完整方案。
    cache={}
    if state.exists() and not fresh:
        try:
            old=unpack(state.read_bytes())
            if isinstance(old,dict) and old.get('task_id')==ident and isinstance(old.get('steps'),dict):
                cache={k:v for k,v in old['steps'].items() if isinstance(v,dict)}
        except ValueError:
            pass
    root=Path(__file__).resolve().parents[1]
    sources=[*root.glob('scripts/*.py'),*root.glob('assets/*.json'),*root.glob('data/**/*.json')]
    version=digest(encode({f.relative_to(root).as_posix():digest(f.read_bytes()) for f in sources}))
    result=dict(task_id=ident,task=task,steps={},status='IN_PROGRESS',ready_to_write=False,
                next=stages[0],remaining=stages,reused=[])
    def checkpoint():
        write(state,encode(result))
    checkpoint()
    previous={}
    seen={}
    for i,stage in enumerate(stages):
        result.update(next=stage,remaining=stages[i:])
        try:
            dependencies={'pressure':['design-rules'],'contest':['design-rules'],'audit':['design-rules'],
                          'drawing':['design-rules'],'circuit':['hw-calc-constants']}
            for stem in dependencies.get(stage,[]):
                require((root/'data'/(stem+'.json')).is_file(),'技能包缺 data/'+stem+'.json')
            data={}
            keys=STEPS[stage]
            if stage in ('pressure','contest','audit') and (folder/'electrical.json').exists():
                keys+=('electrical',)
            for key in keys:
                raw=read(key)
                require(seen.setdefault(key,digest(raw))==digest(raw),'执行中输入变化，请重跑')
                obj=data[key]=unpack(raw)
                require(isinstance(obj,dict),key+' 需要对象')
                for field in ('board','revision'):
                    if field in obj:
                        require(obj[field]==task[field],key+' '+field+' 不匹配')
                if key in ('board','traces','ground'):
                    require(all(obj.get(k)==task[k] for k in ('board','revision')),key+' 需同板同版')
            signature=digest(encode([ident,version,seen,result['steps']]))
            record=cache.get(stage,{})
            hit=False
            if record.get('input')==signature and isinstance(record.get('sha'),str) and len(record['sha'])==64 and all(c in '0123456789abcdef' for c in record['sha']):
                path=safe(out/(stage+'-'+record['sha']+'.json'))
                if path.is_file() and digest(path.read_bytes())==record['sha']:
                    report=unpack(path.read_bytes())
                    hit=report.get('status')=='REVIEW'
            if not hit:
                if single and result.get('ran'):
                    checkpoint()
                    return result
                report=execute(stage,task,data,previous)
                report["cases"]=evidence.cases(stage,report)
                result.setdefault('ran',[]).append(stage)
            else:
                result['reused'].append(stage)
            require(report['status'] in ('REVIEW','BLOCK','NEEDS_EVIDENCE'),'阶段返回异常')
            content=encode(report)
            sha=digest(content)
            filename=stage+'-'+sha+'.json'
            if not hit:
                write(safe(out/filename),content)
            previous[stage]=report
            result['steps'][stage]=dict(input=signature,sha=sha,file=filename,status=report['status'])
            row=result['steps'][stage]
            row['summary']={k:report[k] for k in ('score','unique','selected','overloaded','pin_count','over_budget',
                                                  'components','pcb_pins','rank','not_checked') if k in report}
            if stage=='circuit':
                row['summary']['issues']=sorted(set(z['code'] for z in report['issues']))
            if stage=='contest':
                row['summary']['has_candidate']='candidate' in report
            if stage=='copper':
                row['summary']['gap_mm']={n:q['gap_mm'] for n,q in report.get('nets',{}).items()}
            svg=evidence.picture(stage,data,report)
            if svg:
                name=stage+'-'+sha+'.svg'
                write(safe(out/name),svg)
                result['steps'][stage]['view']=name
            require(all(digest(read(k))==v for k,v in seen.items()) and unpack(read('task'))==task,
                    '执行中输入变化，请重跑')
            if report['status']!='REVIEW':
                result.update(status=report['status'],action='查看本步报告，补证或纠正输入后原命令续跑')
                checkpoint()
                return result
            result.update(next=stages[i+1] if i+1<len(stages) else None,remaining=stages[i+1:])
            checkpoint()
        except (OSError,ValueError,KeyError,TypeError,AttributeError,IndexError,ArithmeticError,StopIteration) as exc:
            result.update(status='NEEDS_EVIDENCE',action=str(exc) or type(exc).__name__)
            checkpoint()
            return result
    result.update(status='REVIEW',action='离线范围完成，按报告核查未测项')
    checkpoint()
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--step',action='store_true')
    parser.add_argument('--fresh',action='store_true')
    args=parser.parse_args()
    try:
        require(not (args.step and args.fresh),'重算和单步不能同时使用')
        r=flow(args.folder,args.step,args.fresh)
        print(json.dumps(r,ensure_ascii=False,indent=2))
        return {'BLOCK':1,'NEEDS_EVIDENCE':2}.get(r['status'],0)
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        print('NEEDS_EVIDENCE',exc,file=sys.stderr)
        return 2


if __name__=='__main__':
    bp.lt._utf8()
    sys.exit(main())