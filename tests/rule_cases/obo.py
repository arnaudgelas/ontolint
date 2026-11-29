"""Cases for OBO001-OBO014 (opt-in OBO Foundry convention rules)."""

from __future__ import annotations

from rule_harness import Case, rule_cases, ttl

HEAD = """\
@prefix obo: <http://purl.obolibrary.org/obo/> .
@prefix oio: <http://www.geneontology.org/formats/oboInOwl#> .
"""
DEF = 'obo:IAO_0000115 "A thing."'
AXIOM = (
    "[] a owl:Axiom ; owl:annotatedSource ex:A ; owl:annotatedProperty {prop} ;"
    ' owl:annotatedTarget "{target}" ; {annotation} .'
)
VERSION = "<http://purl.obolibrary.org/obo/{id}/releases/{date}/{file}>"


def _ttl(name: str, body: str) -> Case:
    return ttl(name, HEAD + body)


def _axiom(annotation: str, *, prop: str = "obo:IAO_0000115", target: str = "A thing.") -> str:
    return AXIOM.format(prop=prop, target=target, annotation=annotation)


def _header(version: str) -> str:
    return f"<http://purl.obolibrary.org/obo/xyz.owl> a owl:Ontology ; owl:versionIRI {version} ."


CASES = {
    "OBO001": rule_cases(
        [
            _ttl("letters in the number", "obo:XYZ_12a a owl:Class ."),
            _ttl("no prefix separator", "obo:xyz a owl:Class ."),
            _ttl("no number", "obo:XYZ_ a owl:Class ."),
            _ttl("hash local name", "<http://purl.obolibrary.org/obo/uberon#part_of> a owl:ObjectProperty ."),
            _ttl("letters without digits", "obo:FOO_abc a owl:Class ."),
            _ttl("hash class", "<http://purl.obolibrary.org/obo/foo#bar> a owl:Class ."),
        ],
        [
            _ttl("canonical identifier", "obo:XYZ_0000001 a owl:Class ."),
            _ttl("short number", "obo:XYZ_1 a owl:Class ."),
            _ttl("alphanumeric prefix", "obo:NCBITaxon_9606 a owl:Class ."),
            _ttl("sub-prefix", "obo:NCBITaxon_Union_0000001 a owl:Class ."),
            _ttl("foreign namespace is out of scope", "ex:Thing a owl:Class ."),
            _ttl("ontology IRI is not a term", "obo:xyz.owl a owl:Ontology ."),
            _ttl("individuals are out of scope", "obo:thing a owl:NamedIndividual ."),
            _ttl(
                "annotation property with hash",
                "<http://purl.obolibrary.org/obo/envo#envoAstro> a owl:AnnotationProperty .",
            ),
            _ttl("sub-ID space with letters", "obo:RO_HOM0000001 a owl:ObjectProperty ."),
            _ttl(
                "obsolete term with odd IRI",
                "<http://purl.obolibrary.org/obo/pato#x> a owl:ObjectProperty ; owl:deprecated true .",
            ),
        ],
    ),
    "OBO002": rule_cases(
        [
            _ttl("no title", 'ex:o a owl:Ontology ; dcterms:description "d" ; dcterms:license ex:L .'),
            _ttl("no description", 'ex:o a owl:Ontology ; dcterms:title "t" ; dcterms:license ex:L .'),
            _ttl("no license", 'ex:o a owl:Ontology ; dcterms:title "t" ; dcterms:description "d" .'),
            _ttl(
                "blank title",
                'ex:o a owl:Ontology ; dcterms:title " " ; dcterms:description "d" ; dcterms:license ex:L .',
            ),
            _ttl("bare header", "ex:o a owl:Ontology ."),
        ],
        [
            _ttl(
                "complete header",
                'ex:o a owl:Ontology ; dcterms:title "t" ; dcterms:description "d" ; dcterms:license ex:L .',
            ),
            _ttl(
                "Dublin Core elements",
                'ex:o a owl:Ontology ; <http://purl.org/dc/elements/1.1/title> "t" ;'
                ' <http://purl.org/dc/elements/1.1/description> "d" ; dcterms:license ex:L .',
            ),
            _ttl("no ontology header at all", "ex:A a owl:Class ."),
            _ttl(
                "dc title and description with dcterms license",
                'ex:o a owl:Ontology ; <http://purl.org/dc/elements/1.1/title> "t" ;'
                ' <http://purl.org/dc/elements/1.1/description> "d" ; dcterms:license ex:L .',
            ),
        ],
    ),
    "OBO003": rule_cases(
        [
            _ttl("class without definition", "ex:A a owl:Class ."),
            _ttl("blank definition", 'ex:A a owl:Class ; obo:IAO_0000115 "  " .'),
            _ttl("rdfs:comment is not a definition", 'ex:A a owl:Class ; rdfs:comment "A thing." .'),
            _ttl("object property without definition", "ex:p a owl:ObjectProperty ."),
            _ttl("comment only class", 'ex:A a owl:Class ; rdfs:comment "x" .'),
            _ttl("false deprecated flag", 'ex:A a owl:Class ; owl:deprecated "false"^^xsd:boolean .'),
        ],
        [
            _ttl("defined class", f"ex:A a owl:Class ; {DEF} ."),
            _ttl("defined property", 'ex:p a owl:DatatypeProperty ; obo:IAO_0000115 "A relation." .'),
            _ttl("obsolete class needs no definition", 'ex:A a owl:Class ; owl:deprecated "true"^^xsd:boolean .'),
            _ttl("annotation properties are out of scope", "ex:a a owl:AnnotationProperty ."),
            _ttl("elucidation only", 'obo:BFO_0000001 a owl:Class ; obo:IAO_0000600 "An elucidation." .'),
        ],
    ),
    "OBO004": rule_cases(
        [
            _ttl("class without label", "ex:A a owl:Class ."),
            _ttl("blank label", 'ex:A a owl:Class ; rdfs:label " " .'),
            _ttl("property without label", "ex:p a owl:ObjectProperty ."),
            _ttl("shared label", 'ex:A a owl:Class ; rdfs:label "cell" . ex:B a owl:Class ; rdfs:label "cell" .'),
            _ttl(
                "class and property share a label",
                'ex:A a owl:Class ; rdfs:label "cell" . ex:p a owl:ObjectProperty ; rdfs:label "cell" .',
            ),
        ],
        [
            _ttl("unique labels", 'ex:A a owl:Class ; rdfs:label "a" . ex:B a owl:Class ; rdfs:label "b" .'),
            _ttl(
                "same text in different languages",
                'ex:A a owl:Class ; rdfs:label "cell"@en . ex:B a owl:Class ; rdfs:label "cell"@fr .',
            ),
            _ttl("one term with two labels", 'ex:A a owl:Class ; rdfs:label "a", "b" .'),
            _ttl("annotation property needs no label", "ex:a a owl:AnnotationProperty ."),
            _ttl("obsolete unlabeled class", "ex:A a owl:Class ; owl:deprecated true ."),
            _ttl(
                "obsolete terms share a label",
                'ex:A a owl:Class ; owl:deprecated true ; rdfs:label "obsolete x" .'
                ' ex:B a owl:Class ; owl:deprecated true ; rdfs:label "obsolete x" .',
            ),
        ],
    ),
    "OBO005": rule_cases(
        [
            _ttl("ad hoc part of", 'ex:partOf a owl:ObjectProperty ; rdfs:label "part of" .'),
            _ttl("case and spacing are ignored", 'ex:p a owl:ObjectProperty ; rdfs:label "Develops  FROM" .'),
            _ttl(
                "unrelated sub-property does not count",
                'ex:p a owl:ObjectProperty ; rdfs:label "has part" ; rdfs:subPropertyOf ex:q .',
            ),
            _ttl(
                "sub-property of the wrong relation",
                'ex:p a owl:ObjectProperty ; rdfs:label "has part" ; rdfs:subPropertyOf obo:BFO_0000050 .',
            ),
        ],
        [
            _ttl(
                "sub-property of the RO relation",
                'ex:p a owl:ObjectProperty ; rdfs:label "part of" ; rdfs:subPropertyOf obo:BFO_0000050 .',
            ),
            _ttl(
                "equivalent to the RO relation",
                'ex:p a owl:ObjectProperty ; rdfs:label "part of" ; owl:equivalentProperty obo:BFO_0000050 .',
            ),
            _ttl(
                "RO relation declares the equivalence",
                'ex:p a owl:ObjectProperty ; rdfs:label "part of" . obo:BFO_0000050 owl:equivalentProperty ex:p .',
            ),
            _ttl("the RO relation itself", 'obo:BFO_0000050 a owl:ObjectProperty ; rdfs:label "part of" .'),
            _ttl("datatype property is out of scope", 'ex:p a owl:DatatypeProperty ; rdfs:label "part of" .'),
            _ttl("different label", 'ex:p a owl:ObjectProperty ; rdfs:label "is component of" .'),
            _ttl(
                "equivalent to the current RO term",
                'ex:p a owl:ObjectProperty ; rdfs:label "regulates" ; owl:equivalentProperty obo:RO_0002211 .',
            ),
            _ttl("retired relation label", 'ex:p a owl:ObjectProperty ; rdfs:label "inheres in" .'),
            _ttl(
                "obsolete property",
                'ex:p a owl:ObjectProperty ; rdfs:label "part of" ; owl:deprecated "true"^^xsd:boolean .',
            ),
        ],
    ),
    "OBO006": rule_cases(
        [
            _ttl("definition without source", f"ex:A a owl:Class ; {DEF} ."),
            _ttl(
                "axiom annotation about another definition",
                f"ex:A a owl:Class ; {DEF} . " + _axiom('oio:hasDbXref "PMID:1"', target="Another."),
            ),
            _ttl(
                "axiom without provenance",
                f"ex:A a owl:Class ; {DEF} . " + _axiom('rdfs:comment "x"'),
            ),
            _ttl(
                "BFO-style axiom with only IAO_0010000",
                f"ex:A a owl:Class ; {DEF} . " + _axiom('obo:IAO_0010000 "x"'),
            ),
            _ttl(
                "xref on an axiom about another property",
                f"ex:A a owl:Class ; {DEF} . " + _axiom('oio:hasDbXref "PMID:1"', prop="rdfs:comment"),
            ),
            _ttl(
                "second definition lacks a source",
                'ex:A a owl:Class ; obo:IAO_0000115 "One.", "Two." . '
                + _axiom('oio:hasDbXref "PMID:1"', target="One."),
            ),
        ],
        [
            _ttl(
                "definition axiom with xref",
                f"ex:A a owl:Class ; {DEF} . " + _axiom('oio:hasDbXref "PMID:1"'),
            ),
            _ttl(
                "definition axiom with dcterms:source",
                f"ex:A a owl:Class ; {DEF} . " + _axiom('dcterms:source "x"'),
            ),
            _ttl(
                "definition axiom with <http://purl.org/dc/elements/1.1/source>",
                f"ex:A a owl:Class ; {DEF} . " + _axiom('<http://purl.org/dc/elements/1.1/source> "x"'),
            ),
            _ttl("term-level dcterms:source", f'ex:A a owl:Class ; {DEF} ; dcterms:source "x" .'),
            _ttl(
                "term-level <http://purl.org/dc/elements/1.1/source>",
                f'ex:A a owl:Class ; {DEF} ; <http://purl.org/dc/elements/1.1/source> "x" .',
            ),
            _ttl("term-level definition source", f'ex:A a owl:Class ; {DEF} ; obo:IAO_0000119 "x" .'),
            _ttl("no definition is OBO003's business", "ex:A a owl:Class ."),
            _ttl("obsolete term", f'ex:A a owl:Class ; {DEF} ; owl:deprecated "true"^^xsd:boolean .'),
        ],
    ),
    "OBO007": rule_cases(
        [
            _ttl("obsolete class bare", 'ex:A a owl:Class ; owl:deprecated "true"^^xsd:boolean .'),
            _ttl("plain true literal", 'ex:A a owl:Class ; owl:deprecated "true" .'),
            _ttl("lexical 1", 'ex:A a owl:Class ; owl:deprecated "1"^^xsd:boolean .'),
            _ttl("blank reason", 'ex:A a owl:Class ; owl:deprecated true ; obo:IAO_0000231 " " .'),
            _ttl("obsolete property", "ex:p a owl:ObjectProperty ; owl:deprecated true ."),
            _ttl("deprecated datatype property", "ex:p a owl:DatatypeProperty ; owl:deprecated true ."),
        ],
        [
            _ttl("with reason", "ex:A a owl:Class ; owl:deprecated true ; obo:IAO_0000231 obo:OMO_0000001 ."),
            _ttl("with replacement", "ex:A a owl:Class ; owl:deprecated true ; obo:IAO_0100001 ex:B ."),
            _ttl("with consider", 'ex:A a owl:Class ; owl:deprecated true ; oio:consider "ex:B" .'),
            _ttl("not obsolete", "ex:A a owl:Class ."),
            _ttl("deprecated false", 'ex:A a owl:Class ; owl:deprecated "false"^^xsd:boolean .'),
            _ttl("plain 1 is not a boolean", 'ex:A a owl:Class ; owl:deprecated "1" .'),
            _ttl("deprecated individual", "ex:A a owl:NamedIndividual ; owl:deprecated true ."),
            _ttl("deprecated annotation property", "ex:a a owl:AnnotationProperty ; owl:deprecated true ."),
            _ttl("undeclared deprecated term", "ex:A owl:deprecated true ."),
            _ttl(
                "with term tracker item", "ex:A a owl:Class ; owl:deprecated true ; obo:IAO_0000233 <https://x.org/1> ."
            ),
        ],
    ),
    "OBO008": rule_cases(
        [
            _ttl("class with no parent", "ex:A a owl:Class ."),
            _ttl(
                "parent chain ends at a declared root", "ex:A a owl:Class ; rdfs:subClassOf ex:B . ex:B a owl:Class ."
            ),
            _ttl("under owl:Thing only", "ex:A a owl:Class ; rdfs:subClassOf owl:Thing ."),
            _ttl("only restriction parents", "ex:A a owl:Class ; rdfs:subClassOf [ a owl:Restriction ] ."),
            _ttl(
                "BFO-like IRI in another namespace",
                "ex:A a owl:Class ; rdfs:subClassOf obo:BFX_0000001 . obo:BFX_0000001 a owl:Class .",
            ),
        ],
        [
            _ttl(
                "subclass cycle is covered by no root",
                "ex:A a owl:Class ; rdfs:subClassOf ex:B . ex:B a owl:Class ; rdfs:subClassOf ex:A .",
            ),
            _ttl("direct BFO parent", "ex:A a owl:Class ; rdfs:subClassOf obo:BFO_0000002 ."),
            _ttl(
                "transitive BFO parent",
                "ex:A a owl:Class ; rdfs:subClassOf ex:B . ex:B a owl:Class ; rdfs:subClassOf ex:C ."
                " ex:C a owl:Class ; rdfs:subClassOf obo:BFO_0000001 .",
            ),
            _ttl(
                "BFO genus of a defined class",
                "ex:A a owl:Class ; owl:equivalentClass"
                " [ owl:intersectionOf ( obo:BFO_0000004 [ a owl:Restriction ] ) ] .",
            ),
            _ttl("equivalent to a BFO class", "ex:A a owl:Class ; owl:equivalentClass obo:BFO_0000002 ."),
            _ttl("BFO class equivalent to the class", "obo:BFO_0000002 owl:equivalentClass ex:A . ex:A a owl:Class ."),
            _ttl("parent declared elsewhere (imported)", "ex:A a owl:Class ; rdfs:subClassOf obo:CL_0000000 ."),
            _ttl(
                "chain leaves the graph",
                "ex:A a owl:Class ; rdfs:subClassOf ex:B . ex:B a owl:Class ; rdfs:subClassOf obo:CL_0000000 .",
            ),
            _ttl("obsolete class", "ex:A a owl:Class ; owl:deprecated true ."),
            _ttl("the BFO class itself", "obo:BFO_0000001 a owl:Class ."),
            _ttl("properties are out of scope", "ex:p a owl:ObjectProperty ."),
        ],
    ),
    "OBO009": rule_cases(
        [
            _ttl("oboInOwl:hasSynonym", 'ex:A oio:hasSynonym "alias" .'),
            _ttl("skos:altLabel", 'ex:A skos:altLabel "alias" .'),
        ],
        [
            _ttl("exact", 'ex:A oio:hasExactSynonym "alias" .'),
            _ttl("alternative term", 'ex:A obo:IAO_0000118 "alias" .'),
            _ttl("broad", 'ex:A oio:hasBroadSynonym "alias" .'),
            _ttl("narrow", 'ex:A oio:hasNarrowSynonym "alias" .'),
            _ttl("related", 'ex:A oio:hasRelatedSynonym "alias" .'),
            _ttl("blank synonym", 'ex:A oio:hasSynonym " " .'),
            _ttl("non-literal synonym", "ex:A skos:altLabel ex:B ."),
        ],
    ),
    "OBO010": rule_cases(
        [
            _ttl("whole ontology", "ex:o a owl:Ontology ; owl:imports obo:uberon.owl ."),
            _ttl("whole chebi", "ex:o a owl:Ontology ; owl:imports obo:chebi.owl ."),
            _ttl(
                "released whole ontology",
                "ex:o a owl:Ontology ;"
                " owl:imports " + VERSION.format(id="uberon", date="2020-01-01", file="uberon.owl") + " .",
            ),
        ],
        [
            _ttl(
                "ODK module",
                "ex:o a owl:Ontology ; owl:imports <http://purl.obolibrary.org/obo/uberon/imports/ro_import.owl> .",
            ),
            _ttl(
                "released other file",
                "ex:o a owl:Ontology ;"
                " owl:imports " + VERSION.format(id="uberon", date="2020-01-01", file="uberon-base.owl") + " .",
            ),
            _ttl("non-OBO import", "ex:o a owl:Ontology ; owl:imports <https://example.org/other.owl> ."),
            _ttl("no imports", "ex:o a owl:Ontology ."),
            _ttl("foundational bfo", "ex:o a owl:Ontology ; owl:imports obo:bfo.owl ."),
            _ttl("foundational omo and ro", "ex:o a owl:Ontology ; owl:imports obo:omo.owl, obo:ro.owl ."),
            _ttl("literal import", 'ex:o a owl:Ontology ; owl:imports "http://purl.obolibrary.org/obo/uberon.owl" .'),
        ],
    ),
    "OBO011": rule_cases(
        [
            _ttl("non-OBO ontology IRI", "ex:o a owl:Ontology ."),
            _ttl("missing .owl", "obo:xyz a owl:Ontology ."),
            _ttl("upper-case id", "obo:XYZ.owl a owl:Ontology ."),
            _ttl("empty id", "<http://purl.obolibrary.org/obo/.owl> a owl:Ontology ."),
            _ttl(
                "version IRI naming another ontology",
                "<http://purl.obolibrary.org/obo/foo.owl> a owl:Ontology ; owl:versionIRI"
                " <http://purl.obolibrary.org/obo/bar/releases/2020-01-01/bar.owl> .",
            ),
            _ttl("example.org ontology", "<http://example.org/x.owl> a owl:Ontology ."),
            _ttl("version IRI with a bad date", _header(VERSION.format(id="xyz", date="2020-1-1", file="xyz.owl"))),
            _ttl(
                "version IRI of another ontology",
                _header(VERSION.format(id="abc", date="2020-01-01", file="abc.owl")),
            ),
            _ttl("version IRI that is not an OBO PURL", _header("<http://example.org/v/1>")),
            _ttl(
                "version IRI for a non-OBO ontology",
                "ex:o a owl:Ontology ; owl:versionIRI <http://example.org/v/1> .",
            ),
            _ttl("blank version IRI", _header("[ ex:p 1 ]")),
        ],
        [
            _ttl("plain ontology", "obo:xyz.owl a owl:Ontology ."),
            _ttl("version without releases", _header("<http://purl.obolibrary.org/obo/xyz/2019-08-26/xyz.owl>")),
            _ttl("numeric release", _header("<http://purl.obolibrary.org/obo/xyz/257/xyz.owl>")),
            _ttl("dotted release", _header("<http://purl.obolibrary.org/obo/xyz/1.2.3/xyz.owl>")),
            _ttl("release of core file", _header("<http://purl.obolibrary.org/obo/xyz/releases/2026-09-04/core.owl>")),
            _ttl("id with digits and underscore", "obo:xyz_2.owl a owl:Ontology ."),
            _ttl("sub-ontology", "<http://purl.obolibrary.org/obo/xyz/imports/ro_import.owl> a owl:Ontology ."),
            _ttl("released version", _header(VERSION.format(id="xyz", date="2020-01-01", file="xyz.owl"))),
            _ttl(
                "released version of a sub-ontology",
                "<http://purl.obolibrary.org/obo/xyz/extensions/xyz-plus.owl> a owl:Ontology ; owl:versionIRI "
                + VERSION.format(id="xyz", date="2020-01-01", file="extensions/xyz-plus.owl")
                + " .",
            ),
            _ttl("no ontology", "ex:A a owl:Class ."),
        ],
    ),
    "OBO012": rule_cases(
        [
            _ttl("leading whitespace", 'ex:A a owl:Class ; rdfs:label " cell" .'),
            _ttl("trailing whitespace", 'ex:A a owl:Class ; rdfs:label "cell " .'),
            _ttl("repeated whitespace", 'ex:A a owl:Class ; rdfs:label "cell  membrane" .'),
            _ttl("underscore", 'ex:A a owl:Class ; rdfs:label "cell_membrane" .'),
            _ttl("two spaces", 'ex:A a owl:Class ; rdfs:label "two  spaces" .'),
            _ttl("underscore in a short label", 'ex:A a owl:Class ; rdfs:label "a_b" .'),
            _ttl("property label", 'ex:p a owl:ObjectProperty ; rdfs:label "part_of" .'),
        ],
        [
            _ttl("lowercase", 'ex:A a owl:Class ; rdfs:label "cell membrane" .'),
            _ttl("proper noun", 'ex:A a owl:Class ; rdfs:label "Kupffer cell" .'),
            _ttl("capital with English tag", 'ex:A a owl:Class ; rdfs:label "Cell"@en-GB .'),
            _ttl("obsolete label", 'ex:A a owl:Class ; owl:deprecated true ; rdfs:label "obsolete_x" .'),
            _ttl("acronym first", 'ex:A a owl:Class ; rdfs:label "DNA binding" .'),
            _ttl("single letter", 'ex:A a owl:Class ; rdfs:label "T cell" .'),
            _ttl("capital in another language", 'ex:A a owl:Class ; rdfs:label "Cellule"@fr .'),
            _ttl("English-looking tag prefix only", 'ex:A a owl:Class ; rdfs:label "Cell"@enx .'),
            _ttl("hyphen is fine", 'ex:A a owl:Class ; rdfs:label "t-cell receptor" .'),
            _ttl("blank labels are OBO004's business", 'ex:A a owl:Class ; rdfs:label " " .'),
            _ttl("annotation properties are out of scope", 'ex:a a owl:AnnotationProperty ; rdfs:label "A_b" .'),
        ],
    ),
    "OBO013": rule_cases(
        [
            _ttl("lowercase definition", 'ex:A a owl:Class ; obo:IAO_0000115 "a thing." .'),
            _ttl("leading whitespace", 'ex:A a owl:Class ; obo:IAO_0000115 "  a thing." .'),
            _ttl("tagged lowercase", 'ex:A a owl:Class ; obo:IAO_0000115 "une chose."@fr .'),
            _ttl("non-ASCII lowercase", 'ex:A a owl:Class ; obo:IAO_0000115 "\u00e9l\u00e9ment." .'),
            _ttl("one of two definitions", 'ex:A a owl:Class ; obo:IAO_0000115 "A thing.", "a thing." .'),
            _ttl("property", 'ex:p a owl:ObjectProperty ; obo:IAO_0000115 "relates things." .'),
        ],
        [
            _ttl("capital", 'ex:A a owl:Class ; obo:IAO_0000115 "A thing." .'),
            _ttl("digit", 'ex:A a owl:Class ; obo:IAO_0000115 "3-methyl thing." .'),
            _ttl("quote", "ex:A a owl:Class ; obo:IAO_0000115 '\"a\" thing.' ."),
            _ttl("symbol", 'ex:A a owl:Class ; obo:IAO_0000115 "(a) thing." .'),
            _ttl("CJK is uncased", 'ex:A a owl:Class ; obo:IAO_0000115 "\u4e00\u4e2a\u4e1c\u897f" .'),
            _ttl("Arabic is uncased", 'ex:A a owl:Class ; obo:IAO_0000115 "\u0634\u064a\u0621" .'),
            _ttl("non-ASCII capital", 'ex:A a owl:Class ; obo:IAO_0000115 "\u00c9l\u00e9ment." .'),
            _ttl("blank definition", 'ex:A a owl:Class ; obo:IAO_0000115 "  " .'),
            _ttl("obsolete term", 'ex:A a owl:Class ; owl:deprecated true ; obo:IAO_0000115 "a thing." .'),
            _ttl("elucidation is not judged", 'ex:A a owl:Class ; obo:IAO_0000600 "a thing." .'),
            _ttl("titlecase letter is not lowercase", 'ex:A a owl:Class ; obo:IAO_0000115 "\u01c5 thing." .'),
            _ttl("Hebrew is uncased", 'ex:A a owl:Class ; obo:IAO_0000115 "\u05d3\u05d1\u05e8" .'),
        ],
    ),
    "OBO014": rule_cases(
        [
            _ttl("two untagged definitions", 'ex:A a owl:Class ; obo:IAO_0000115 "One.", "Two." .'),
            _ttl(
                "three definitions in one language",
                'ex:A a owl:Class ; obo:IAO_0000115 "One."@en, "Two."@en, "Three."@en .',
            ),
            _ttl("two datatypes, two texts", 'ex:A a owl:Class ; obo:IAO_0000115 "One."^^xsd:string, "Two." .'),
            _ttl("two definitions in one language", 'ex:A a owl:Class ; obo:IAO_0000115 "One."@en, "Two."@EN .'),
            _ttl(
                "obsolete term with two definitions",
                'ex:A a owl:Class ; owl:deprecated true ; obo:IAO_0000115 "One.", "Two." .',
            ),
        ],
        [
            _ttl("one definition", f"ex:A a owl:Class ; {DEF} ."),
            _ttl("translation", 'ex:A a owl:Class ; obo:IAO_0000115 "One."@en, "Un."@fr .'),
            _ttl("tagged and untagged", 'ex:A a owl:Class ; obo:IAO_0000115 "One."@en, "One." .'),
            _ttl("spacing only", 'ex:A a owl:Class ; obo:IAO_0000115 "One thing.", " One  thing. " .'),
            _ttl("plain and xsd:string", 'ex:A a owl:Class ; obo:IAO_0000115 "One.", "One."^^xsd:string .'),
            _ttl("one definition and a blank one", 'ex:A a owl:Class ; obo:IAO_0000115 "One.", "  " .'),
            _ttl(
                "language and region are two languages", 'ex:A a owl:Class ; obo:IAO_0000115 "One."@en, "Two."@en-US .'
            ),
            _ttl("definition and elucidation", 'ex:A a owl:Class ; obo:IAO_0000115 "One." ; obo:IAO_0000600 "Two." .'),
        ],
    ),
    "OBO015": rule_cases(
        [
            _ttl("not a curie", 'ex:A a owl:Class ; oio:hasDbXref "not a curie" .'),
            _ttl("no colon", 'ex:A a owl:Class ; oio:hasDbXref "PMID12345" .'),
            _ttl("empty", 'ex:A a owl:Class ; oio:hasDbXref "" .'),
            _ttl("empty local part", 'ex:A a owl:Class ; oio:hasDbXref "PMID:" .'),
            _ttl("leading whitespace", 'ex:A a owl:Class ; oio:hasDbXref " PMID:12345" .'),
            _ttl("trailing whitespace", 'ex:A a owl:Class ; oio:hasDbXref "PMID:12345 " .'),
            _ttl("space in local part", 'ex:A a owl:Class ; oio:hasDbXref "PMID:12 345" .'),
            _ttl("prefix starting with a digit", 'ex:A a owl:Class ; oio:hasDbXref "1AB:123" .'),
            _ttl(
                "axiom with several sources",
                "ex:A a owl:Class . ex:B a owl:Class . "
                + _axiom('oio:hasDbXref "bad xref"').replace(
                    "owl:annotatedSource ex:A", "owl:annotatedSource ex:A, ex:B"
                ),
            ),
            _ttl("typed literal", 'ex:A a owl:Class ; oio:hasDbXref "x y"^^xsd:string .'),
            _ttl("on a property", 'ex:p a owl:ObjectProperty ; oio:hasDbXref "bad" .'),
            _ttl("trailing newline is not a CURIE", 'ex:A a owl:Class ; oio:hasDbXref "PMID:1\\n" .'),
            _ttl("no-break space", 'ex:A a owl:Class ; oio:hasDbXref "PMID:1\\u00a0" .'),
            _ttl("one-letter prefix", 'ex:A a owl:Class ; oio:hasDbXref "X:1" .'),
            _ttl("non-ASCII prefix", 'ex:A a owl:Class ; oio:hasDbXref "\\u00e9t:1" .'),
            _ttl("language-tagged value", 'ex:A a owl:Class ; oio:hasDbXref "bad lang value"@en .'),
            _ttl("one good and one bad value", 'ex:A a owl:Class ; oio:hasDbXref "PMID:1", "bad one" .'),
            _ttl("on a datatype property", 'ex:p a owl:DatatypeProperty ; oio:hasDbXref "bad" .'),
            _ttl(
                "axiom annotation",
                "ex:A a owl:Class . " + _axiom('oio:hasDbXref "bad xref"'),
            ),
        ],
        [
            _ttl("curie", 'ex:A a owl:Class ; oio:hasDbXref "PMID:12345" .'),
            _ttl("dotted prefix", 'ex:A a owl:Class ; oio:hasDbXref "Wikipedia.en:Cell_(biology)" .'),
            _ttl("underscore prefix", 'ex:A a owl:Class ; oio:hasDbXref "_x:1" .'),
            _ttl("colon in local part", 'ex:A a owl:Class ; oio:hasDbXref "DOI:10.1000/a:b" .'),
            _ttl("language-tagged curie", 'ex:A a owl:Class ; oio:hasDbXref "PMID:1"@en .'),
            _ttl("trailing dot is allowed", 'ex:A a owl:Class ; oio:hasDbXref "PMID:1." .'),
            _ttl(
                "url-shaped literal is accepted as in ROBOT",
                'ex:A a owl:Class ; oio:hasDbXref "http://example.org/x" .',
            ),
            _ttl("iri value is not read", "ex:A a owl:Class ; oio:hasDbXref <http://example.org/x> ."),
            _ttl("axiom with a curie", "ex:A a owl:Class . " + _axiom('oio:hasDbXref "PMID:1"')),
            _ttl("imported term", 'obo:XYZ_1 a owl:Class ; oio:hasDbXref "PMID:12345" .'),
            _ttl("ontology header is not a term", 'ex:onto a owl:Ontology ; oio:hasDbXref "not a curie" .'),
            _ttl("untyped resource is not a term", 'ex:x oio:hasDbXref "not a curie" .'),
            _ttl("annotation property is not a term", 'ex:a a owl:AnnotationProperty ; oio:hasDbXref "not a curie" .'),
            _ttl("individual is not a term", 'ex:i a owl:NamedIndividual ; oio:hasDbXref "not a curie" .'),
            _ttl(
                "axiom on an ontology header",
                "ex:onto a owl:Ontology . " + _axiom('oio:hasDbXref "bad xref"').replace("ex:A", "ex:onto"),
            ),
        ],
    ),
    "OBO016": rule_cases(
        [
            _ttl("http url", 'ex:A a owl:Class ; oio:hasDbXref "http://example.org/x" .'),
            _ttl("https url", 'ex:A a owl:Class ; oio:hasDbXref "https://example.org/x" .'),
            _ttl("ftp url", 'ex:A a owl:Class ; oio:hasDbXref "ftp://example.org/x" .'),
            _ttl("upper-case scheme", 'ex:A a owl:Class ; oio:hasDbXref "HTTP://example.org/x" .'),
            _ttl("iri value", "ex:A a owl:Class ; oio:hasDbXref <http://example.org/x> ."),
            _ttl("on a property", 'ex:p a owl:ObjectProperty ; oio:hasDbXref "http://example.org/x" .'),
            _ttl("language-tagged url", 'ex:A a owl:Class ; oio:hasDbXref "http://example.org/x"@en .'),
            _ttl("one good and one url", 'ex:A a owl:Class ; oio:hasDbXref "PMID:1", "https://example.org/1" .'),
            _ttl("axiom annotation", "ex:A a owl:Class . " + _axiom('oio:hasDbXref "https://example.org/x"')),
            _ttl(
                "axiom with several sources",
                "ex:A a owl:Class . ex:B a owl:Class . "
                + _axiom('oio:hasDbXref "http://example.org/x"').replace(
                    "owl:annotatedSource ex:A", "owl:annotatedSource ex:A, ex:B"
                ),
            ),
        ],
        [
            _ttl("curie", 'ex:A a owl:Class ; oio:hasDbXref "PMID:12345" .'),
            _ttl("not a curie is OBO015's", 'ex:A a owl:Class ; oio:hasDbXref "not a curie" .'),
            _ttl("urn has no authority", 'ex:A a owl:Class ; oio:hasDbXref "urn:isbn:0451450523" .'),
            _ttl("mailto has no authority", 'ex:A a owl:Class ; oio:hasDbXref "mailto:x@example.org" .'),
            _ttl("scheme and slashes only", 'ex:A a owl:Class ; oio:hasDbXref "http://" .'),
            _ttl("url inside a longer text", 'ex:A a owl:Class ; oio:hasDbXref "see http://example.org/x" .'),
            _ttl("blank node value", "ex:A a owl:Class ; oio:hasDbXref [ a owl:Thing ] ."),
            _ttl("another property", 'ex:A a owl:Class ; rdfs:seeAlso "http://example.org/x" .'),
            _ttl("ontology header is not a term", 'ex:onto a owl:Ontology ; oio:hasDbXref "http://example.org/x" .'),
            _ttl("untyped resource is not a term", 'ex:x oio:hasDbXref "http://example.org/x" .'),
            _ttl("individual is not a term", 'ex:i a owl:NamedIndividual ; oio:hasDbXref "http://example.org/x" .'),
        ],
    ),
    "OBO017": rule_cases(
        [
            _ttl("unknown prefix", 'ex:A a owl:Class ; oio:hasDbXref "NOSUCHDB:123" .'),
            _ttl("misspelt prefix", 'ex:A a owl:Class ; oio:hasDbXref "PMDI:12345" .'),
            _ttl("on a property", 'ex:p a owl:ObjectProperty ; oio:hasDbXref "NOSUCHDB:1" .'),
            _ttl("language-tagged", 'ex:A a owl:Class ; oio:hasDbXref "NOSUCHDB:1"@en .'),
            _ttl("one good and one unknown", 'ex:A a owl:Class ; oio:hasDbXref "PMID:1", "NOSUCHDB:2" .'),
            _ttl("axiom annotation", "ex:A a owl:Class . " + _axiom('oio:hasDbXref "NOSUCHDB:1"')),
            _ttl(
                "axiom with several sources",
                "ex:A a owl:Class . ex:B a owl:Class . "
                + _axiom('oio:hasDbXref "NOSUCHDB:1"').replace(
                    "owl:annotatedSource ex:A", "owl:annotatedSource ex:A, ex:B"
                ),
            ),
        ],
        [
            _ttl("pubmed", 'ex:A a owl:Class ; oio:hasDbXref "PMID:12345" .'),
            _ttl("doi", 'ex:A a owl:Class ; oio:hasDbXref "DOI:10.1000/182" .'),
            _ttl("case is not compared", 'ex:A a owl:Class ; oio:hasDbXref "pmid:12345", "Doi:10.1/x" .'),
            _ttl("a synonym of the registry", 'ex:A a owl:Class ; oio:hasDbXref "MESH:D000001" .'),
            _ttl("a url is OBO016's", 'ex:A a owl:Class ; oio:hasDbXref "http://example.org/x" .'),
            _ttl("not a curie is OBO015's", 'ex:A a owl:Class ; oio:hasDbXref "no colon here" .'),
            _ttl("an iri value is not read", "ex:A a owl:Class ; oio:hasDbXref <http://example.org/x> ."),
            _ttl("ontology header is not a term", 'ex:onto a owl:Ontology ; oio:hasDbXref "NOSUCHDB:1" .'),
            _ttl("untyped resource is not a term", 'ex:x oio:hasDbXref "NOSUCHDB:1" .'),
            _ttl("individual is not a term", 'ex:i a owl:NamedIndividual ; oio:hasDbXref "NOSUCHDB:1" .'),
        ],
    ),
}
