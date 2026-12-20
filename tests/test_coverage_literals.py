"""_curie shortens the four core namespaces and leaves any other IRI whole."""

from __future__ import annotations

import pytest
from rdflib import URIRef

from ontolint.rules import literals as literals_module


@pytest.mark.parametrize(
    ("iri", "expected"),
    [
        ("http://www.w3.org/2001/XMLSchema#integer", "xsd:integer"),
        ("http://www.w3.org/2000/01/rdf-schema#Literal", "rdfs:Literal"),
        ("http://www.w3.org/1999/02/22-rdf-syntax-ns#first", "rdf:first"),
        ("http://www.w3.org/2002/07/owl#onDatatype", "owl:onDatatype"),
        ("https://example.test/onto#custom", "https://example.test/onto#custom"),
    ],
)
def test_curie(iri: str, expected: str) -> None:
    assert literals_module._curie(URIRef(iri)) == expected
