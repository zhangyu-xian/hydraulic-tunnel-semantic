"""Small STEP reader for geometry previews and direct IFC attribute matching. No schema registration or model rewriting."""
from __future__ import annotations
import re
from dataclasses import dataclass

class Ref(int):
    """显式区分 STEP 引用 #123 和数值 123。"""

@dataclass(slots=True)
class Value:
    kind: str
    args: list

TOK = re.compile(r"\s+|/\*.*?\*/|'(?:[^']|'')*'|#[0-9]+|\.[A-Za-z_0-9]+\."
                 r"|[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?|[A-Za-z_]\w*|"
                 r'"[0-9A-Fa-f]*"|.', re.S)
ESC = re.compile(r"\\X([24])\\([a-fA-F0-9]+)\\X0\\")
def decode(s):
    def replace(m):
        try:
            return bytes.fromhex(m[2]).decode("utf-16-be" if m[1]=="2" else "utf-32-be")
        except ValueError:
            return m[0]
    return ESC.sub(replace, s[1:-1].replace("''", "'"))

def tokens(text):
    for m in TOK.finditer(text):
        token=m[0]
        if not token.isspace() and not token.startswith('/*'):
            yield token

def values(it, depth=0):
    if depth>36:
        raise ValueError("STEP nesting exceeds the preview limit.")
    args=[]
    for tok in it:
        if tok==')':
            return args
        if tok==',':
            continue
        if tok=='(':
            arg=values(it,depth+1)
        elif tok[0]=='#':
            arg=Ref(tok[1:])
        elif tok[0]=="'":
            arg=decode(tok)
        elif tok in ('$', '*'):
            arg=None
        elif tok[0].isalpha():
            if next(it)!='(':
                raise ValueError("Invalid typed value.")
            arg=Value(tok.upper(),values(it,depth+1))
        elif tok[0]=='"' or (tok.startswith('.') and tok.endswith('.')):
            arg=tok.upper()
        else:
            arg=float(tok)
        args.append(arg)
    raise ValueError("Unclosed STEP record.")

def parse(raw):
    # 逐个词法单元扫描；引号内的分号、逗号、括号不能当作 STEP 分隔符。
    text=raw.decode('utf-8-sig',errors='replace')
    schema=re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([\w.]+)'",text[:65536],re.I)
    start=re.search(r'\bDATA\s*;',text[:262144],re.I)
    if not schema or not start or not schema[1].upper().startswith("IFC"):
        raise ValueError("Missing IFC STEP header or DATA section.")
    it=tokens(text[start.end():])
    data={}
    try:
        for tok in it:
            if tok.upper()=='ENDSEC':
                if next(it)==';' and data:
                    return schema[1].upper(),data
                break
            if not tok.startswith('#') or next(it)!='=':
                raise ValueError("Unexpected STEP statement.")
            key=int(tok[1:])
            kind=next(it).upper()
            if next(it)!='(' or key in data:
                raise ValueError("Invalid or repeated STEP identifier.")
            data[key]=Value(kind,values(it))
            if next(it)!=';':
                raise ValueError("Missing STEP terminator.")
            if len(data)>650000:
                raise ValueError("This preview supports up to 650,000 STEP records.")
    except StopIteration:
        pass
    raise ValueError("Incomplete IFC file.")
