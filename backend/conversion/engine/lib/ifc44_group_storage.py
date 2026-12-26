# -*- coding: utf-8 -*-
"""Independent invisible carrier definitions for Revit model groups."""
from __future__ import unicode_literals
import uuid
from ifc44_psets import NAMESPACE

GROUP_STORAGE = 'HydraulicTunnel_IFC44GroupStorage'
GROUP_CONTEXT = 'HydraulicTunnel_IFC44GroupContext'


def group_guid(original_guid):
    return str(uuid.uuid5(NAMESPACE, 'model-group-carrier:' + str(original_guid).lower()))


def group_name(original_name):
    return 'IFC44G_' + original_name


def parameter(element, original_guid):
    from System import Guid
    from ifc44_revit import is_model_group
    from ifc44_revit import uses_entity_storage
    if uses_entity_storage(element):
        if not hasattr(element, 'GetEntity'): return None
        from ifc44_curve_storage import parameter as curve_parameter
        return curve_parameter(element, original_guid)
    guid = group_guid(original_guid) if is_model_group(element) else str(original_guid)
    return element.get_Parameter(Guid(guid))


def definition_for_group(app, original_name, original_guid):
    import os
    from System import Guid
    old = app.SharedParametersFilename
    try:
        app.SharedParametersFilename = os.path.join(os.path.dirname(__file__), 'IFC44_GroupCarriers.txt')
        source = app.OpenSharedParameterFile()
        group = source.Groups.get_Item('IFC44_GroupCarriers') if source else None
        definition = group.Definitions.get_Item(group_name(original_name)) if group else None
        if definition is None or definition.GUID != Guid(group_guid(original_guid)) or definition.Visible:
            raise ValueError('模型组隐藏参数定义不匹配：' + original_name)
        return definition
    finally:
        app.SharedParametersFilename = old
