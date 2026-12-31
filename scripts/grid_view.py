#!/usr/bin/env python3
"""训练板双层走线与功能脚标签原理图。0 待核，1 违规，2 缺输入。"""
import argparse
from html import escape
from pathlib import Path
import sys
from grid_verify import audit,pads,envelope,read,require


def start(width,height):
    return [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" font-family="Microsoft YaHei,Segoe UI,sans-serif">',
            '<rect width="100%" height="100%" fill="#f3f6fa"/>']


def label(x,y,s,size=14,fill='#24324b',anchor='start',weight=400):
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{escape(str(s))}</text>'


def wire(a,b,c,d,color,width=2,dash=''):
    return f'<path d="M{a} {b} L{c} {d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" {dash}/>'


def box(x,y,w,h,color,stroke='none',r=4):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{color}" stroke="{stroke}"/>'


def group(text,content):
    return '<g><title>'+escape(text)+'</title>'+content+'</g>'


def traces(b,report,layer):
    k=14
    w,h=k*b['width'],k*b['height']
    out=start(max(w+72,820),h+150)
    color='#d15c39' if layer==1 else '#1663ad'
    out.append(label(36,40,'离线训练板   /   '+('顶层' if layer==1 else '底层 · 俯视')+'    '+report['status'],24,weight=700))
    out.append(label(36,68,f"{report['components']} 个器件     {report['pins']} 个虚拟焊盘     {len(report['clean_nets'])} / {report['nets']} 网通过几何检查     {report['vias']} 个过孔     仅示意，不可投板"))
    out.append('<g transform="translate(36 90)">'+box(0,0,w,h,'#fff','#8793a7'))
    for c in b['parts']:
        x=c['x']*k
        y=c['y']*k
        dy=envelope(c)*k+9
        out.append(group(c['ref']+' · '+c['value'],box(x-22,y-dy,44,2*dy,'#e5eaf1','#bcc6d2')+
                         label(x,y+4,c['ref'],max(5,min(12,58//len(c['ref']))),'#33436b','middle',700)))
    for n,l,x,y,u,v in b['tracks']:
        if l==layer:
            out.append(group(n,wire(x*k,y*k,u*k,v*k,color,3)))
    for c in b['parts']:
        for name,n,x,y,d in pads(c):
            out.append(group(c['ref']+'.'+name+' · '+n,box(x*k-5,y*k-4,10,8,
                             '#d8a440' if layer==1 else '#e7e9ee','#6d552c' if layer==1 else '#ccd5df',1)))
    for n,x,y in b['vias']:
        out.append(group(n,f'<circle cx="{x*k}" cy="{y*k}" r="4" fill="white" stroke="#263b51" stroke-width="3"/>'))
    points=set()
    for row in report['issues']:
        if 'xy' in row:
            points.add(tuple(row['xy'][:2]))
    for x,y in points:
        out.append(f'<circle cx="{x*k}" cy="{y*k}" r="8" fill="none" stroke="#b81175" stroke-width="2"/>')
    out.append('</g>'+label(36,h+120,'金色为顶层焊盘，灰色为器件投影，空心圆为过孔。悬停查看位号或网名，坐标单位为训练网格。'))
    return ''.join(out+['</svg>'])


def diagram(b):
    """按空间邻近排序，用有界等宽列呈现每个功能脚及其全局网络标签。"""
    parts=sorted(b['parts'],key=lambda c:(c['x']//18,c['y'],c['ref']))
    columns=min(3,len(parts))
    heights=[84]*columns
    cards=[]
    longest=max(max(len(s.encode('utf8')) for s in (p,n)) for c in parts for p,n in c['pins'].items())
    w=max(530,4*(longest*8+26),max(len(c['value'].encode('utf8'))*6+125 for c in parts))
    for c in parts:
        i=min(range(columns),key=lambda j:heights[j])
        x,y=24+i*(w+18),heights[i]
        dy=26*(envelope(c)+1)
        cards.append(box(x,y,w,dy+64,'white','#d5dde7',8))
        cards.append(label(x+18,y+27,c['ref'],17,'#19375b',weight=700))
        cards.append(label(x+w-18,y+27,c['value'],min(14,max(5,(w-125)//len(c['value'].encode('utf8')))),'#48617d','end'))
        mid=x+w//2
        cards.append(box(mid-w//4,y+41,2*(w//4),dy+6,'#eaf0f6','#aab9ca'))
        for p,n,u,v,d in pads(c):
            py=y+57+(v-c['y']+envelope(c))*13
            edge=mid+d*(w//4)
            direction='end' if d<0 else 'start'
            inward='start' if d<0 else 'end'
            cards.append(group(c['ref']+'.'+p+' · '+n,wire(edge,py,edge+16*d,py,'#267c75')+
                         label(edge-7*d,py+4,p,12,'#223451',inward)+label(edge+21*d,py+4,n,12,'#08665d',direction,600)))
        heights[i]+=dy+80
    out=start(30+columns*(w+18),max(heights)+16)
    out.append(label(24,35,'功能引脚连接图    /    相同绿色标签全局相连',21,weight=700))
    out.append(label(24,61,'仅列声明的功能脚。图中顺序为虚拟封装顺序，真实脚号、供电与未用脚须按手册复查。',13))
    return ''.join(out+cards+['</svg>'])


def render(b,report):
    return {'schematic.svg':diagram(b),'top.svg':traces(b,report,1),'bottom.svg':traces(b,report,2)}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file',type=Path)
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    try:
        b=read(args.file)
        r=audit(b)
        require(not any(row['code']=='INVALID_TRACK' for row in r['issues']),'先修复非法线段')
        files=render(b,r)
        args.out.mkdir()
        for name,data in files.items():
            (args.out/name).write_bytes(data.encode('utf8'))
        sys.exit(int(r['status']=='BLOCK'))
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
        print('NEEDS_EVIDENCE',exc,file=sys.stderr)
        sys.exit(2)