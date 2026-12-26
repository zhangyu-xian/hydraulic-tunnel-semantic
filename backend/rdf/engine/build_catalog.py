"""Build bundled catalog from EXPRESS declarations and actual OWL domains/ranges.
Build only: IfcOpenShell, RDFLib. Runtime: Java only.
"""
from pathlib import Path
import hashlib, sys, json
import ifcopenshell, ifcopenshell.express
from ifcopenshell import ifcopenshell_wrapper as W
from rdflib import Graph, Namespace, OWL, RDFS, RDF
D=Path(__file__).resolve().parent/'schema'
exp=D/'IFC4X4.exp'; owl=D/'IFC4X4.owl'
parsed=ifcopenshell.express.parse(str(exp))
ifcopenshell.register_schema(parsed)
s=W.schema_by_name('IFC4X4')
g=Graph().parse(owl,format='xml')
iri,=g.subjects(RDF.type,OWL.Ontology)
n=Namespace(str(iri)+'#')
def desc(t):
 if isinstance(t,W.aggregation_type):return t.type_of_aggregation_string().upper()+'|'+desc(t.type_of_element())
 if isinstance(t,W.named_type):return t.declared_type().name()
 if isinstance(t,W.simple_type):return t.declared_type().upper()
 raise ValueError(t)
o=[]; out=lambda *parts:o.append('\t'.join(parts))
out('N',str(iri))
for d in s.declarations():
 k=d.name()
 if (n[k],RDF.type,OWL.Class) not in g:raise ValueError(k)
 if isinstance(d,W.entity):
  out('E',k,d.supertype().name() if d.supertype() else '-')
  for a in d.all_attributes():
   parent=d
   while a.name() not in [z.name() for z in parent.attributes()]:parent=parent.supertype()
   role=a.name()[0].lower()+a.name()[1:]+'_'+parent.name()
   assert (n[role],RDFS.domain,n[parent.name()]) in g
   rr,=g.objects(n[role],RDFS.range)
   out('P',k,role,desc(a.type_of_attribute()),str(rr))
 elif isinstance(d,W.enumeration_type):
  vals=d.enumeration_items()
  assert all((n[v],RDF.type,n[k]) in g for v in vals)
  out('V',k,*vals)
 elif isinstance(d,W.type_declaration):out('T',k,desc(d.declared_type()))
 elif isinstance(d,W.select_type):out('S',k,*(x.name() for x in d.select_list()))
 else:raise ValueError(k)
(D/'ifc44.tsv').write_bytes(('\n'.join(o)+'\n').encode())
for p in (exp,owl,D/'ifc44.tsv'):print(p.name,hashlib.sha256(p.read_bytes()).hexdigest())
