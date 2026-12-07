# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Read DMN source with the schema for its declared model namespace."""

from functools import lru_cache
from pathlib import Path

from lxml import etree

from ...bpmn.parser.ValidationException import ValidationException


_SCHEMA_DIR = Path(__file__).with_name('schema')
SCHEMAS = {
    namespace: str(_SCHEMA_DIR / filename) for namespace, filename in (
        ('http://www.omg.org/spec/DMN/20151101/dmn.xsd', 'DMN.xsd'),
        ('http://www.omg.org/spec/DMN/20180521/MODEL/', 'DMN12.xsd'),
        ('https://www.omg.org/spec/DMN/20191111/MODEL/', 'DMN13.xsd'),
        ('https://www.omg.org/spec/DMN/20211108/MODEL/', 'DMN14.xsd'),
        ('https://www.omg.org/spec/DMN/20230324/MODEL/', 'DMN15.xsd'),
        ('https://www.omg.org/spec/DMN/20240513/MODEL/', 'DMN16.xsd'),
    )
}
_XINCLUDE = 'http://www.w3.org/2001/XInclude'
_XML_BASE = '{http://www.w3.org/XML/1998/namespace}base'


@lru_cache(maxsize=16)
def _schema(path):
    # Only a schema selected by the host can supply imports.
    return etree.XMLSchema(etree.parse(str(path), etree.XMLParser(no_network=True)))


def validate_dmn_tree(node, schemas, filename=None):
    """Validate an existing tree against a local schema. The caller owns its parse history."""
    tag = etree.QName(node)
    path = schemas.get(tag.namespace)
    if tag.localname != 'definitions' or path is None:
        raise ValidationException('Unsupported DMN model namespace or root element', file_name=filename)
    try:
        _schema(path).assertValid(node)
    except etree.DocumentInvalid as exc:
        line = exc.error_log.last_error.line
        raise ValidationException(f'DMN does not match its declared schema at line {line}',
                                  file_name=filename, line_number=line) from None


def read_dmn_xml(source, filename=None, *, schemas=None, import_namespaces=()):
    """Return a validated root. Pass original bytes to honor the XML encoding declaration."""
    node = parse_dmn_xml(source, filename, import_namespaces=import_namespaces)
    validate_dmn_tree(node, SCHEMAS if schemas is None else schemas, filename)
    return node


def parse_dmn_xml(source, filename=None, *, import_namespaces=()):
    """Parse a DMN document and reject DTDs and external resources."""
    encoding = 'utf-8' if isinstance(source, str) else None
    parser = etree.XMLParser(encoding=encoding, load_dtd=False, resolve_entities=False, no_network=True)
    try:
        node = etree.fromstring(source.encode('utf-8') if encoding else source, parser)
    except etree.XMLSyntaxError as exc:
        line = exc.position[0]
        raise ValidationException(f'Invalid DMN XML at line {line}', file_name=filename, line_number=line) from None
    tree = node.getroottree()
    if tree.docinfo.doctype:
        raise ValidationException('DMN must not contain a DTD', file_name=filename)
    if tree.xpath('//processing-instruction("xml-stylesheet")'):
        raise ValidationException('DMN must not request a stylesheet', file_name=filename)

    root = etree.QName(node)
    if root.localname != 'definitions' or root.namespace is None:
        raise ValidationException('Unsupported DMN model namespace or root element', file_name=filename)
    model_ns = root.namespace
    declared = node.findall('{%s}import' % model_ns)
    allowed = {e.get('namespace') for e in declared if e.get('namespace') in import_namespaces
               and e.get('importType') in SCHEMAS and e.get('name')}
    local_refs = {'', node.get('namespace'), str(filename) if filename is not None else None} | allowed
    for element in node.iter(etree.Element):
        tag = etree.QName(element)
        href = element.get('href')
        cross_model = (tag.namespace == model_ns and href is not None and
                       ('#' not in href or href.rsplit('#', 1)[0] not in local_refs))
        if (tag.namespace == _XINCLUDE or _XML_BASE in element.attrib or
                (tag.namespace == model_ns and tag.localname == 'import' and
                 (element.getparent() is not node or element.get('namespace') not in allowed
                  or element.get('importType') not in SCHEMAS)) or cross_model):
            raise ValidationException('DMN must not request an external resource', file_name=filename,
                                      line_number=element.sourceline)

    return node
