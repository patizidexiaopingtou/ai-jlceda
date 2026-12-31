#!/usr/bin/env python3
"""从本地 PDF 按物理页提取手册文字。此可选工具需要支持 layout 提取的 pypdf。0 完成，2 证据不足。"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import electrical_review as er


def pages(path,numbers):
    from pypdf import PdfReader
    src=Path(path).resolve(strict=True)
    er.require(src.is_file() and src.suffix.lower()=='.pdf','请提供可读本地 PDF')
    pdf=PdfReader(str(src))
    result={}
    for number in numbers:
        er.require(type(number) is int and 1<=number<=len(pdf.pages) and str(number) not in result,'核对页码和重复项')
        body=pdf.pages[number-1].extract_text(extraction_mode='layout')
        er.require(body.strip() and '\ufffd' not in body,'文字层不足，核对页面并人工校正')
        result[str(number)]=body
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ('pdf','ref','mpn','package','rev','json-out'):
        ap.add_argument('--'+k,required=True)
    ap.add_argument('--page',action='append',required=True,type=int)
    args=ap.parse_args()
    try:
        doc=dict(mpn=args.mpn,package=args.package,datasheet_rev=args.rev,locator=Path(args.pdf).name,
                 pages=pages(args.pdf,args.page))
        er.lt.save(args.json_out,{args.ref:doc})
        print('已提取 PDF 物理页',args.page,'需回查手册标题、料号、版本和图表')
        return 0
    except Exception as exc:
        print('NEEDS_EVIDENCE',exc,file=sys.stderr)
        return 2


if __name__=='__main__':
    er.lt._utf8()
    sys.exit(main())

