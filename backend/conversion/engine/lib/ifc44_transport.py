# -*- coding: utf-8 -*-
"""JSON transport that cannot be mistaken for Revit IFC parameter expressions.

Python 2.7 / 3. Read legacy raw JSON; write a versioned ASCII Base64 envelope.
This is transport encoding, not encryption. Domain JSON format stays unchanged.
"""
from __future__ import unicode_literals
import base64
import json
import re
from ifc44_psets import dumps

PREFIX = 'IFC44B64v1:'
try:
    text_type = unicode
except NameError:
    text_type = str


def encode_json(value):
    return PREFIX + base64.b64encode(dumps(value).encode('utf-8')).decode('ascii')


def scalar_text(value):
    # Literal braces must not be treated as Revit IFC parameter expressions.
    return encode_json(value) if isinstance(value, text_type) and ('{' in value or '}' in value) else value


def decode_json(value):
    if not isinstance(value, text_type):
        raise ValueError('JSON transport requires text.')
    if value.startswith(PREFIX):
        encoded = value[len(PREFIX):]
        if not encoded or len(encoded) % 4 or not re.match(r'^[A-Za-z0-9+/]*={0,2}$', encoded):
            raise ValueError('Invalid or truncated IFC44 Base64 envelope.')
        raw = base64.b64decode(encoded.encode('ascii'))
        if base64.b64encode(raw).decode('ascii') != encoded:
            raise ValueError('Non-canonical IFC44 Base64 envelope.')
        value = raw.decode('utf-8')
    elif value.startswith('IFC44B64'):
        raise ValueError('Unknown IFC44 transport version.')
    return json.loads(value)
