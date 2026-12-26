# -*- coding: utf-8 -*-
"""Typed IFC property construction, shared by members and context objects."""
import math
from ifc44_psets import validate_record

def explicit_unit(model,unit):
    specifications={'mm':('LENGTHUNIT','METRE','MILLI'),'m':('LENGTHUNIT','METRE',None),
      'm2':('AREAUNIT','SQUARE_METRE',None),'m3':('VOLUMEUNIT','CUBIC_METRE',None),
      'kN':('FORCEUNIT','NEWTON','KILO'),'MPa':('PRESSUREUNIT','PASCAL','MEGA'),
      'N':('FORCEUNIT','NEWTON',None),'kg':('MASSUNIT','GRAM','KILO'),
      's':('TIMEUNIT','SECOND',None),'W':('POWERUNIT','WATT',None),
      'K':('THERMODYNAMICTEMPERATUREUNIT','KELVIN',None),
      'V':('ELECTRICVOLTAGEUNIT','VOLT',None),'ohm':('ELECTRICRESISTANCEUNIT','OHM',None),
      'J':('ENERGYUNIT','JOULE',None),'Hz':('FREQUENCYUNIT','HERTZ',None),
      'lx':('ILLUMINANCEUNIT','LUX',None)}
    if not unit or unit == 'dimensionless':return None
    if unit in specifications:
        kind,name,prefix=specifications[unit]
        for u in model.by_type('IfcSIUnit'):
            if (u.UnitType,u.Name,u.Prefix)==(kind,name,prefix):return u
        return model.create_entity('IfcSIUnit',UnitType=kind,Name=name,Prefix=prefix)
    if unit=='deg':
        for u in model.by_type('IfcConversionBasedUnit'):
            if u.UnitType=='PLANEANGLEUNIT' and u.Name.upper() in ('DEGREE','DEGREES'):return u
        radians=model.create_entity('IfcSIUnit',UnitType='PLANEANGLEUNIT',Name='RADIAN')
        factor=model.create_entity('IfcMeasureWithUnit',ValueComponent=model.create_entity('IfcPlaneAngleMeasure',math.pi/180.),UnitComponent=radians)
        dimensions=model.create_entity('IfcDimensionalExponents',0,0,0,0,0,0,0)
        return model.create_entity('IfcConversionBasedUnit',Dimensions=dimensions,UnitType='PLANEANGLEUNIT',Name='degree',ConversionFactor=factor)
    derived = {'kg/m': ('MASSPERLENGTHUNIT', [('kg', 1), ('m', -1)]),
               'm3/s': ('VOLUMETRICFLOWRATEUNIT', [('m', 3), ('s', -1)]),
               'm/s': ('LINEARVELOCITYUNIT', [('m', 1), ('s', -1)]),
               'W/m2': ('HEATFLUXDENSITYUNIT', [('W', 1), ('m', -2)]),
               'N/m2': ('PLANARFORCEUNIT', [('N', 1), ('m', -2)])}
    if unit in derived:
        kind, specs = derived[unit]
        expected = [(explicit_unit(model, name), power) for name, power in specs]
        for u in model.by_type('IfcDerivedUnit'):
            if u.UnitType == kind and {(e.Unit, e.Exponent) for e in u.Elements} == set(expected): return u
        return model.create_entity('IfcDerivedUnit', Elements=[model.create_entity('IfcDerivedUnitElement', Unit=u, Exponent=p) for u,p in expected], UnitType=kind)
    raise ValueError('尚未实现此显式单位，请先配置而不要猜测：'+unit)


def make_property(model,catalog,pset,name,record,definition=None):
    definition=definition or catalog.property(pset,name)
    if validate_record(definition,record['value'],record['unit'],catalog.schema)!=record:raise ValueError('属性记录与 PSD 不一致：'+pset+'.'+name)
    kind=record['kind'];dtype=record['data_type'];value=record['value'];unit=explicit_unit(model,record['unit'])
    def wrapped(v):
        if dtype == 'IfcLogical' and v in ('TRUE', 'FALSE'): v = v == 'TRUE'
        return model.create_entity(dtype,v)
    if kind=='TypePropertySingleValue':return model.create_entity('IfcPropertySingleValue',Name=name,NominalValue=wrapped(value),Unit=unit)
    if kind=='TypePropertyEnumeratedValue':
        dtype=dtype or 'IfcLabel'
        values=value if isinstance(value,list) else [value]
        enumeration=model.create_entity('IfcPropertyEnumeration',Name='PEnum_'+pset+'_'+name,EnumerationValues=[wrapped(v) for v in definition['enum']],Unit=unit)
        return model.create_entity('IfcPropertyEnumeratedValue',Name=name,EnumerationValues=[wrapped(v) for v in values],EnumerationReference=enumeration)
    if kind=='TypePropertyListValue':return model.create_entity('IfcPropertyListValue',Name=name,ListValues=[wrapped(v) for v in value],Unit=unit)
    if kind=='TypePropertyBoundedValue':
        names={'lower':'LowerBoundValue','upper':'UpperBoundValue','setpoint':'SetPointValue'}
        return model.create_entity('IfcPropertyBoundedValue',Name=name,Unit=unit,**{names[k]:wrapped(v) for k,v in value.items()})
    raise NotImplementedError('该 PSD 结构需单独实现，未静默转为文本：'+pset+'.'+name+' / '+kind)

