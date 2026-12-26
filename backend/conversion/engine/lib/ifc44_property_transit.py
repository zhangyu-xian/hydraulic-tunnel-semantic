# -*- coding: utf-8 -*-
"""Versioned intermediate IFC parameter identities; independent from project inputs."""
from __future__ import unicode_literals
import uuid
from ifc44_psets import NAMESPACE, BOLT_DIAMETER_KEY

FILE_NAME = 'IFC44_PropertyTransit.txt'
PREFIX = 'IFC44_XFER_'
VERSION = 1


def identity(key):
    guid = uuid.uuid5(NAMESPACE, 'project-property-transit-v1:' + key)
    return PREFIX + guid.hex, str(guid)


def legacy_mirror_keys(payload):
    """Ignore the exact plugin-owned old occurrence copies, never any user definition."""
    keys = set(payload.get('legacy_mirror_keys', []))
    if not payload.get('property_transit_version'):
        older = set(payload.get('native_keys', []))
        if payload.get('bolt_diameter_transit'):
            older.discard(BOLT_DIAMETER_KEY)  # v5.2.3 used a separate BoltDiameter copy.
        keys.update(older)
        if payload.get('ignore_v522_bolt_diameter_mirror'):
            keys.add(BOLT_DIAMETER_KEY)
    return keys
