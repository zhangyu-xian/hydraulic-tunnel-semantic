"""Narrow, auditable correction for IfcOpenShell CASE TRUE code generation.

In the pinned EXPRESS IfcAlignmentRepresentation:
    CASE TRUE OF 'IFC4X4.IFCPOLYLINE' IN TYPEOF(item): ...
means TRUE = (name IN types). Some compilers emit Python `True == name in types`,
a chained comparison with different semantics. Only this exact AST shape inside
this function is corrected. The EXPRESS file and all rule checks remain intact.
"""
import ast
import hashlib
import json
from pathlib import Path


def repair_case_true(module):
    module=Path(module);text=module.read_text(encoding='utf-8');tree=ast.parse(text)
    function=next((n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='IfcAlignmentRepresentation'),None)
    if function is None:raise ValueError('生成规则缺少 IfcAlignmentRepresentation。')
    count=0;literal_count=0
    class Repair(ast.NodeTransformer):
        def visit_Compare(self,node):
            nonlocal count,literal_count
            self.generic_visit(node)
            if (len(node.ops)==1 and isinstance(node.ops[0],ast.Eq) and
                isinstance(node.left,ast.Call) and isinstance(node.left.func,ast.Name) and
                node.left.func.id=='express_getattr' and len(node.left.args)>=2 and
                isinstance(node.left.args[1],ast.Constant) and node.left.args[1].value=='RepresentationType' and
                isinstance(node.comparators[0],ast.Constant) and node.comparators[0].value in ('curve2d','curve3d')):
                node.comparators[0].value={'curve2d':'Curve2D','curve3d':'Curve3D'}[node.comparators[0].value]
                literal_count+=1
            if (isinstance(node.left,ast.Constant) and node.left.value is True and
                len(node.ops)==2 and isinstance(node.ops[0],ast.Eq) and isinstance(node.ops[1],ast.In) and
                isinstance(node.comparators[0],ast.Constant) and isinstance(node.comparators[0].value,str) and
                node.comparators[0].value.startswith('ifc4x4.ifc') and
                isinstance(node.comparators[1],ast.Call) and isinstance(node.comparators[1].func,ast.Name) and
                node.comparators[1].func.id=='typeof'):
                count+=1
                return ast.copy_location(ast.Compare(left=node.left,ops=[ast.Eq()],comparators=[ast.Compare(
                    left=node.comparators[0],ops=[ast.In()],comparators=[node.comparators[1]])]),node)
            return node
    Repair().visit(function)
    note=module.with_suffix('.compat.json')
    if count or literal_count:
        if count not in (0,7) or literal_count not in (0,4):raise ValueError('规则编译器输出与已核验 CASE TRUE 模式不同，停止而不猜测修补。')
        raw=module.with_suffix('.compiler_original.py');raw.write_text(text,encoding='utf-8')
        lines=text.splitlines(keepends=True)
        corrected=''.join(lines[:function.lineno-1])+ast.unparse(ast.fix_missing_locations(function))+'\n'+''.join(lines[function.end_lineno:])
        compile(corrected,str(module),'exec')
        module.write_text(corrected,encoding='utf-8')
        data=dict(function='IfcAlignmentRepresentation',corrected_comparisons=count,restored_string_literals=literal_count,
            reason='Restore CASE TRUE parentheses and original Curve2D/Curve3D literal capitalization from the pinned EXPRESS function',
            compiler_original_sha256=hashlib.sha256(text.encode()).hexdigest(),corrected_sha256=hashlib.sha256(corrected.encode()).hexdigest(),
            express_modified=False,rules_skipped=False)
        note.write_text(json.dumps(data,indent=2),encoding='utf-8')
    if note.exists():return json.loads(note.read_text(encoding='utf-8'))
    return dict(function='IfcAlignmentRepresentation',corrected_comparisons=0,express_modified=False,rules_skipped=False)
