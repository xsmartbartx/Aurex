"""XML from providers. Responses are untrusted: a document that declares entities is refused before parsing."""

import xml.etree.ElementTree as ET  # noqa: S405 - parsed with entity declarations rejected below

from core.errors import ValidationFailure


def parse_xml(raw: bytes, what: str) -> ET.Element:
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValidationFailure(f"{what} contains a document type declaration")
    try:
        return ET.fromstring(raw)  # noqa: S314 - declarations rejected above; expat does not fetch externals
    except ET.ParseError as exc:
        raise ValidationFailure(f"{what} is not well-formed XML") from exc
