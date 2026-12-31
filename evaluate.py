"""Reproduce the quantitative tables. Run from this directory with a local FiGHT 3.1.0 file."""
import sys,hashlib,yaml,itertools,collections,re
from pathlib import Path
from rdflib import Graph,Namespace,RDF,OWL
from pyshacl import validate
from fight_to_rdf import convert, F, D
raw=Path(sys.argv[1]).read_bytes()
assert hashlib.sha256(raw).hexdigest()=='59a9addbd75d8680091797d66d5b237d9d026512990c61a6f51692ca94d2a7a8'
ts=yaml.safe_load(raw)['techniques']
g=convert(raw)
sh=Graph().parse('shapes.ttl')
def check():
 ok,rep,txt=validate(g,shacl_graph=sh,inference='none')
 print('conforms',ok,'violations',len(list(rep.subjects(RDF.type,Namespace('http://www.w3.org/ns/shacl#').ValidationResult))))
 return ok
assert check()
missing=[next(g.triples((None,p,None))) for p in (F.hasStatus,F.componentOf,F.mitigationText)]
for t in missing:g.remove(t)
assert not check()
for t in missing:g.add(t)
print('triples',len(g))
for cls in (OWL.Class,OWL.ObjectProperty,OWL.DatatypeProperty):
 print(cls,len(set(g.subjects(RDF.type,cls))))
for cls in sorted(g.subjects(RDF.type,OWL.Class)):
 print(cls.split('#')[-1],len(set(g.subjects(RDF.type,cls))))
multi={t['id'] for t in ts if len(t.get('addendums',[]))>1}
print('addenda per record',collections.Counter(len(t.get('addendums',[])) for t in ts))
print('status',collections.Counter(t['status'] for t in ts))
print('tactic links',len(list(g.triples((None,F.hasTactic,None)))))
print('segments',collections.Counter(str(g.value(s,F.name))for t in g.subjects(RDF.type,F.Technique)for s in g.objects(t,F.inSegment)))
fields=[('criticalassets','name','hasCriticalAsset','name'),('preconditions','name','hasPrecondition','name'),('postconditions','name','hasPostcondition','name'),('procedureexamples','name','hasProcedureExample','name'),('detections','fgdsid','hasDetectionComponent','identifier'),('mitigations','fgmid','hasRecommendedMitigation','identifier')]
def query(body,cols):
 return {tuple(map(str,row))for row in g.query('SELECT DISTINCT '+cols+' WHERE { '+body+' }',initNs={'fg':F,'data':D})}
print('field / nonempty / rows / addendum rows / local / flat / added / summary / omitted / extra / affected IDs')
for k,f,p,v in fields:
 local,flat,summary=set(),set(),set()
 for t in ts:
  if 'addendums' not in t:continue
  tid=t['id']
  segs,values=set(),set()
  for a in t['addendums']:
   rawseg=re.search(r'^### Architecture Segments: (.+)$',a['name'],re.M)[1]
   seg={z.strip() for z in rawseg.split(',') if z.strip()}
   val={x[f] for x in a.get(k,[])}
   segs.update(seg);values.update(val)
   local.update((tid,s,m) for s in seg for m in val)
  flat.update((tid,s,m) for s in segs for m in values)
  summary.update((tid,s.strip(),m[f]) for s in t.get('architecture-segment','').split(',') if s.strip() for m in t[k])
 cols='?id ?s ?m'
 head='?t fg:identifier ?id . ?t fg:hasAddendum ?a . '
 def get(scope,src):
  return query(head+scope+' fg:inSegment/fg:name ?s . '+src+' fg:'+p+'/fg:'+v+' ?m .',cols)
 assert get('?a','?a')==local
 assert get('?a','?t fg:hasAddendum ?b . ?b')==flat
 assert get('?t','?t')==summary
 print('multiple addenda',k,'local and pooled',*[sum(i[0] in multi for i in rows) for rows in [local,flat]])
 print(k,sum(bool(t[k]) for t in ts),sum(len(t[k])for t in ts),sum(len(a.get(k,[]))for t in ts for a in t.get('addendums',[])),len(local),len(flat),len(flat-local),len(summary),len(local-summary),len(summary-local),collections.Counter(x[0]for x in flat-local))
for k in ['references','groups','software','campaigns']:
 print(k,sum(bool(t[k])for t in ts),sum(len(t[k])for t in ts),sum(len(a.get(k,[]))for t in ts for a in t.get('addendums',[])))
complete=query('?t a fg:Technique . ?t fg:identifier ?id . '+' '.join('?t fg:'+p+' ?v'+str(i)+' .'for i,(_,_,p,_) in enumerate(fields)),'?id')
assert complete=={(t['id'],)for t in ts if all(t[k] for k,_,_,_ in fields)}
print('all six',len(complete))
print('both forms of guidance',collections.Counter((bool(t['detections']),bool(t['mitigations'])) for t in ts))
print('postconditions at technique level for records with addenda',sum(bool(t.get('addendums'))and bool(t['postconditions']) for t in ts))
for path,p,q in [(F.hasDetectionComponent,F.hasDetectionGuidance,F.usesDataComponent),(F.hasRecommendedMitigation,F.hasMitigationGuidance,F.recommendsMitigation),(F.hasTechniqueUser,F.hasUse,F.usedBy)]:
 edges=set(g.subject_objects(path))
 assert edges=={(a,c) for a,b in g.subject_objects(p) for c in g.objects(b,q)}
 print(path,len(edges))
for file in sorted(Path('rq').glob('*.rq')):
 rows=list(g.query(file.read_text()))
 print(file.name,len(rows))
 for row in rows:print(' ',*[str(x)[:95]for x in row])
