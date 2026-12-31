"""Convert the MITRE FiGHT matrix into RDF using the accompanying ontology.

Install with python -m pip install PyYAML rdflib
Run with python fight_to_rdf.py fight.yaml fight-graph.ttl
Keep FiGHT-ontology.ttl next to this script. The output includes the schema.
For a recommendation query, use the prefixes declared in the output and run

SELECT ?tech ?guidance WHERE {
  ?tech fg:hasDetectionGuidance ?d .
  ?d fg:usesDataComponent data:FGDS0022.005 ; fg:detectionText ?guidance .
}

The source remains subject to MITRE's terms. This is an independent mapping.
Generated local IRIs use list positions within a snapshot. Keep separate graphs
for different releases. Cross-release identifiers are the source IDs.
"""
import argparse
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
import yaml
from rdflib import Graph, Namespace, Literal, RDF, RDFS, OWL, URIRef

F = Namespace("https://example.org/fight/ontology#")
D = Namespace("https://example.org/fight/data/")
CATEGORIES = {"tactics": F.Tactic, "techniques": F.Technique,
              "groups": F.ThreatGroup, "software": F.Software,
              "campaigns": F.Campaign, "data sources": F.DataSource,
              "mitigations": F.Mitigation}
GUIDANCE = [
    ("detections", F.hasDetectionGuidance, F.DetectionGuidance, "fgdsid",
     F.usesDataComponent, F.hasDetectionComponent, "detects", F.detectionText, "data sources"),
    ("mitigations", F.hasMitigationGuidance, F.MitigationGuidance, "fgmid",
     F.recommendsMitigation, F.hasRecommendedMitigation, "mitigates", F.mitigationText, "mitigations"),
] + [(k, F.hasUse, F.TechniqueUse, field, F.usedBy, F.hasTechniqueUser,
      "description", F.useText, k) for k, field in
     [("groups", "fggid"), ("software", "fgsid"), ("campaigns", "fgcid")]]

def convert(raw):
    obj = yaml.safe_load(raw)
    if obj.get("case-studies"):
        raise ValueError("This version supports the empty case-studies collection only.")
    g = Graph().parse(Path(__file__).with_name("FiGHT-ontology.ttl"), format="turtle")
    g.bind("fg", F)
    g.bind("data", D)
    def literal(node, prop, value):
        if value is not None and value != "":
            g.add((node, prop, Literal(str(value))))
            if prop == F.name:
                g.add((node, RDFS.label, Literal(str(value))))
    def describe(node, typ, path=None, row=None):
        g.add((node, RDF.type, typ))
        literal(node, F.sourcePath, path)
        for key, prop in [("id", F.identifier), ("name", F.name), ("description", F.description),
                          ("object-type", F.objectType), ("first_seen", F.firstSeen),
                          ("last_seen", F.lastSeen), ("version", F.version)]:
            literal(node, prop, (row or {}).get(key))
    def term(node, prop, cls, label):
        label = label.strip()
        if label:
            target = D[str(cls).split("#")[-1] + "/" + quote(label, safe="")]
            describe(target, cls)
            literal(target, F.name, label)
            g.add((node, prop, target))
    matrix = D[obj["id"]]
    describe(matrix, F.Matrix, "", obj)
    literal(matrix, F.sourceSHA256, sha256(raw).hexdigest())
    entries = {}
    for category, cls in CATEGORIES.items():
        for i, row in enumerate(obj[category]):
            key = row["id"]
            if key in entries:
                raise ValueError("Duplicate ID " + key)
            entries[key] = category
            for k in ("associated", "x_mitre_contributors", "x_mitre_platforms"):
                v = row.get(k)
                if (any(v.values()) if isinstance(v, dict) else v):
                    raise ValueError(f"New populated field {category}/{i}/{k} needs a mapping")
            if category == "campaigns" and (row.get("groups") or row.get("software")):
                raise ValueError("New campaign associations need a mapping")
            node = D[key]
            typ = F.DataComponent if row.get("component-of") else cls
            describe(node, typ, f"/{category}/{i}", row)
            g.add((node, RDF.type, F.CatalogEntry))
            g.add((matrix, F.hasEntry, node))
            if cls in (F.Software, F.ThreatGroup, F.Campaign):
                g.add((node, RDF.type, F.TechniqueUser))
    def link(node, prop, key, category):
        if entries.get(key) != category:
            raise ValueError(f"Unresolved {category} reference {key}")
        g.add((node, prop, D[key]))
    for row in obj["data sources"]:
        if row["component-of"]:
            link(D[row["id"]], F.componentOf, row["component-of"], "data sources")
            if (D[row["component-of"]], RDF.type, F.DataSource) not in g:
                raise ValueError("Component must have a root source")
    def context(node, row, path, segment):
        g.add((node, RDF.type, F.TechniqueContext))
        literal(node, F.accessRequired, row.get("access-required"))
        literal(node, F.segmentText, segment)
        for label in segment.split(","):
            term(node, F.inSegment, F.ArchitectureSegment, label)
        platforms = row.get("platforms", [])
        if isinstance(platforms, str):
            literal(node, F.platformText, platforms)
            platforms = platforms.split(",")
        for label in platforms:
            term(node, F.appliesToPlatform, F.Platform, label)
        def local(key, i, prop, typ, item=None):
            leaf = URIRef(f"{node}/{key}/{i}")
            describe(leaf, typ, f"{path}/{key}/{i}", item)
            g.add((node, prop, leaf))
            return leaf
        for key, prop, typ in [("criticalassets", F.hasCriticalAsset, F.CriticalAsset),
                               ("preconditions", F.hasPrecondition, F.Condition),
                               ("postconditions", F.hasPostcondition, F.Condition),
                               ("procedureexamples", F.hasProcedureExample, F.ProcedureExample)]:
            for i, item in enumerate(row.get(key, [])):
                local(key, i, prop, typ, item)
        for i, ref in enumerate(row.get("references", [])):
            literal(local("references", i, F.cites, F.Reference), F.citationText, ref)
        for key, prop, typ, field, role, shortcut, text, attr, category in GUIDANCE:
            for i, item in enumerate(row.get(key, [])):
                leaf = local(key, i, prop, typ)
                target = item[field]
                link(leaf, role, target, category)
                literal(leaf, attr, item[text])
                g.add((node, shortcut, D[target]))
                if typ == F.TechniqueUse:
                    g.add((D[target], F.usesTechniqueContext, node))
                if typ == F.DetectionGuidance and (D[target], RDF.type, F.DataComponent) not in g:
                    raise ValueError("Expected data component " + target)
    for i, row in enumerate(obj["techniques"]):
        node = D[row["id"]]
        path = f"/techniques/{i}"
        if row.get("subtechnique-of"):
            g.add((node, RDF.type, F.SubTechnique))
            link(node, F.subTechniqueOf, row["subtechnique-of"], "techniques")
        for key in row["tactics"]:
            link(node, F.hasTactic, key, "tactics")
        literal(node, F.summary, row.get("bluf"))
        literal(node, F.typeCode, row["typecode"])
        literal(node, F.statusText, row["status"])
        status = {"POC": "Proof Of Concept"}.get(row["status"], row["status"])
        term(node, F.hasStatus, F.EvidenceStatus, status)
        context(node, row, path, row.get("architecture-segment", ""))
        for j, add in enumerate(row.get("addendums", [])):
            sub = URIRef(f"{node}/addendums/{j}")
            subpath = f"{path}/addendums/{j}"
            describe(sub, F.Addendum, subpath)
            g.add((node, F.hasAddendum, sub))
            g.add((sub, F.addendumOf, node))
            literal(sub, F.rawAddendum, add["name"])
            lines = add["name"].splitlines()
            if not (lines[0].startswith("## Addendum Name:") and lines[1].startswith("### Architecture Segments:")):
                raise ValueError("Unexpected heading at " + subpath)
            literal(sub, F.name, lines[0].partition(":")[2].strip())
            literal(sub, F.description, "\n".join(lines[2:]).strip())
            context(sub, add, subpath, lines[1].partition(":")[2].strip())
    # Reverse indexes are duplicate views. Check consistency without adding duplicate uses.
    for field, _, _, key, _, _, txt, _, category in GUIDANCE:
        forward = {(t["id"], item[key], item[txt] if txt == "description" else None)
                   for t in obj["techniques"] for item in t[field]}
        reverse = {(item["id"], x["id"], item["use"]) if isinstance(item, dict)
                   else (item, x["id"], None) for x in obj[category] for item in x["techniques"]}
        if forward != reverse:
            raise ValueError(f"Conflicting reverse references in {category}")
    return g

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Convert a local FiGHT YAML file to RDF/Turtle.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file.")
    graph = convert(args.source.read_bytes())
    graph.serialize(destination=args.output, format="turtle")
    print(f"Wrote {len(graph)} triples to {args.output}")
