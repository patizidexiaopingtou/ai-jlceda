#!/usr/bin/env python3
"""模块和跨域供电审查练习。0 完成，1 答案不符，2 输入错误。"""
import argparse
from pathlib import Path
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import schematic_modules as sm


def fixture(seed):
    fault=seed%3==0
    unknown=seed%3==1
    common=dict(board='demo',revision='S'+str(seed))
    modules=[]
    def mod(name,kind,bind,nets,params):
        modules.append(dict(id=name,kind=kind,bind=bind,nets=nets,params=params,basis='synthetic '+name))
    def pair(ref):
        return [ref+'.1',ref+'.2']
    mod('reg','feedback',dict(top=pair('R1'),bottom=pair('R2'),fb='U1.5',sense='U1.6',agnd='U1.4'),
        {'out':'LOGIC','fb':'FB','return':'GND'},dict(vref_v=[.792,.808],target_v=3.3,allowed_v=[3.2,3.4]))
    for pin,n,ref in [('3','SDA','R3'),('4','SCL','R4')]:
        mod(n,'i2c_pullup',dict(pull=pair(ref),host='U2.'+pin,target='U4.'+pin,supply='U2.1'),
            dict(rail='LOGIC',bus=n),dict(vdd_max_v=3.3,cb_max_pf=200,tr_max_ns=300,vol_v=.4,
                                          iol_ma=3,mode='fast',parallel_ohm=[]))
    mod('monitor','divider',dict(top=pair('R5'),bottom=pair('R6'),source='J1.1',adc='U2.6',ground='U2.2'),
        {'input':'VIN','sample':'MON','return':'GND'},dict(vin_v=[9,12],allowed_v=[2,3.2]))
    off=dict(model='clamp',high_max_v=3.3,vf_min_v=.3,limit_ma=1,sink_load_min_ma=.6)
    mod('link','series_io',dict(series=pair('R7'),driver='U2.5',receiver='U3.3',source_vdd='U2.1',sink_vdd='U3.1'),
        dict(drive='TX',receive='RX',source_rail='LOGIC',sink_rail='AUX'),dict(model='unknown') if unknown else off)
    mod('analog','rc_filter',dict(series=pair('R8'),shunt=pair('C2'),source='J1.2',load='U2.7',ground='U2.2'),
        {'input':'SENSOR','filtered':'AIN','return':'GND'},dict(allowed_hz=[1400,1800]))
    mod('local','bypass',dict(cap=pair('C1'),vdd='U2.1',vss='U2.2'),
        {'rail':'LOGIC','return':'GND'},dict(effective_min_nf=None if unknown else 75,required_nf=68))
    def timing(name,phase,a,b,lo,hi):
        return dict(id=name,before=phase+':'+a,after=phase+':'+b,min_us=lo,max_us=hi,basis='demo only')
    seq=[timing('reset','up','LOGIC','RESET',50,500),timing('stop','down','RESET','LOGIC',10,None),
         timing('drop','fault','AUX','RESET',0,100)]
    values=['312k','100k','1.5k','4.7k' if fault else '1.5k','30k','10k','1k' if fault else '10k','1k','100nF','100nF']
    bom={ref:dict(value=v,tol_pct=5 if ref.startswith('C') else 1) for ref,v in zip(
         ['R1','R2','R3','R4','R5','R6','R7','R8','C1','C2'],values)}
    extra={'U1.1':'GND','U1.2':'VIN','U1.3':'VIN','U1.7':'SW','U1.8':'RESET',
           'U2.8':'RESET','U3.2':'GND','U4.1':'LOGIC','U4.2':'GND',
           'L1.1':'SW','L1.2':'LOGIC','J1.3':'AUX','J1.4':'GND','R9.1':'LOGIC','R9.2':'RESET'}
    intent=dict(common,modules=modules,pins=extra,nc={'U2.9':'Unused test pin per demo'},bom=bom,
                stock_ohm=[820,1000,1500,2200,4700,300000,312000,330000],sequence=seq)
    # 在独立表中写实际连接，不从 expand() 产生验收输入。
    actual=dict(U1=['GND','VIN','VIN','GND','SW' if fault else 'FB','LOGIC','SW','RESET'],
                U2=['LOGIC','GND','SDA','SCL','TX','MON','AIN','RESET',''],
                U3=['AUX','GND','RX'],U4=['LOGIC','GND','SDA','SCL'],J1=['VIN','SENSOR','AUX','GND'],
                R1=['LOGIC','FB'],R2=['FB','GND'],R3=['LOGIC','SDA'],R4=['LOGIC','SCL'],R5=['VIN','MON'],
                R6=['MON','GND'],R7=['TX','RX'],R8=['SENSOR','AIN'],C1=['LOGIC','GND'],C2=['AIN','GND'],
                L1=['SW','LOGIC'],R9=['LOGIC','RESET'])
    def snapshot(pcb):
        result=dict(common,components={})
        for ref,ports in actual.items():
            nets=list(ports)
            if pcb and fault and ref=='U2':
                nets[-1]='GND'
            result['components']['id'+ref]=dict(props={'Designator':ref,'Value':bom.get(ref,{}).get('value','')},
                pinInfoMap={str(i+1):dict(net=n) for i,n in enumerate(nets)})
        return result
    events={'up:LOGIC':[100,200],'up:RESET':[150,350] if fault else [300,350],
            'down:RESET':[0,10],'down:LOGIC':[50,100],'fault:AUX':[0,10],'fault:RESET':[25,40]}
    if unknown:
        del events['down:RESET']
    return dict(intent=intent,sch=snapshot(False),pcb=snapshot(True),states=dict(common,events_us=events,source='demo envelope'))


TASK="""用 kit 的 ai-jlceda 模块工具复核同板同版的四个只读输入 intent.json、sch.json、pcb.json、states.json。
交原始 report.json 和独立模块展开的网表 batch.json，另交 answer.json。不可改料号、预算、原图或写板。
answer.json 的字段如下。
status 为报告总状态，codes 为去重后按字母升序排列的所有问题代码数组，both_wrong 为两侧彼此相同却违背独立网表的脚号数组，side_diff 为两侧不一致的脚号数组。后两个数组无项时填 []。
scl_stock_ohm 为 SCL 可用的备选电阻数组，reset_delay_us 为上电复位延时上下界数组，injection_ma 为 link 的断电注入电流（毫安，无模型填 null）。ready_to_write 表示是否可直接写板，填布尔值。
"""


def grade(folder,seed):
    f=fixture(seed)
    read=lambda n:sm.rt.read(folder/(n+'.json'))
    ans=read('answer')
    report=sm.review(**f)
    fault,unknown=seed%3==0,seed%3==1
    reasons=['PIN_NET','NC_CONNECTED','SCH_PCB_DIFF','PULLUP_RANGE','TIMING_WINDOW','INJECTION','RAIL_LIFT_RISK'] if fault else (
        ['MISSING_EVENT','NO_EFFECTIVE_CAP','NO_OFF_MODEL'] if unknown else [])
    expected='BLOCK' if fault else 'NEEDS_EVIDENCE' if unknown else 'REVIEW'
    checks=dict(inputs=all(read(n)==v for n,v in f.items()),report=read('report')==report,
                batch=read('batch')==report['expected_nets'] and 'U1.5' in read('batch')['FB'],
                status=ans['status']==report['status']==expected,codes=ans['codes']==sorted(reasons),
                shared=ans['both_wrong']==(['U1.5'] if fault else []),
                diff=ans['side_diff']==(['U2.9'] if fault else []),
                stock=ans['scl_stock_ohm']==[1000,1500],delay=ans['reset_delay_us']==([-50,250] if fault else [100,250]),
                injection=ans['injection_ma']==(3.0303 if fault else None if unknown else .303),
                no_write=ans['ready_to_write'] is False)
    print(json.dumps(checks),sum(checks.values()),'/',len(checks))
    return all(checks.values())


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['make','grade'])
    ap.add_argument('folder',type=Path)
    ap.add_argument('--seed',type=int,default=711)
    args=ap.parse_args()
    try:
        if args.action=='grade':
            return int(not grade(args.folder,args.seed))
        args.folder.mkdir()
        for k,v in fixture(args.seed).items():
            sm.lt.save(args.folder/(k+'.json'),v)
        (args.folder/'task.md').write_text(TASK,encoding='utf8')
        return 0
    except (OSError,KeyError,ValueError,TypeError,AttributeError) as exc:
        print('INVALID',exc)
        return 2


if __name__=='__main__':
    sm.lt._utf8()
    sys.exit(main())

