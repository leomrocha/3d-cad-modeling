#!/usr/bin/env python3
"""Read-only DXF entity/context inventory with source IDs and block transforms."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

from component_records import observe_file


PROFILE_TYPES={'LINE','ARC','CIRCLE','ELLIPSE','LWPOLYLINE','POLYLINE','SPLINE'}
ANNOTATION_TYPES={'TEXT','MTEXT','DIMENSION','LEADER','MLEADER','ATTRIB','ATTDEF'}


def serial(value):
    if value is None or isinstance(value,(str,bool,int)):return value
    if isinstance(value,float):
        if not math.isfinite(value):raise ValueError('Nonfinite DXF attribute')
        return value
    if isinstance(value,(list,tuple)) or hasattr(value,'__iter__'):
        return [serial(v) for v in value]
    return str(value)


def _read_dxf(path):
    import ezdxf

    return ezdxf.readfile(path, errors='strict')


def inspect(path,space='Model',layers=None,max_entities=10000,max_depth=32,max_bytes=67108864):
    import ezdxf
    from ezdxf.math import Matrix44
    from ezdxf.units import decode
    if max_entities<1 or max_depth<1 or max_bytes<1:raise ValueError('Positive inspection bounds required')
    path=Path(path).resolve()
    if path.stat().st_size>max_bytes:raise ValueError('DXF exceeds explicit byte limit')
    source=observe_file(path);doc=_read_dxf(path)
    names=doc.layouts.names()
    if space not in names:raise ValueError('Unknown drawing space: '+space)
    selected=set(layers or []);available={l.dxf.name for l in doc.layers}
    if selected-available:raise ValueError('Unknown layers: '+', '.join(sorted(selected-available)))
    code=int(doc.header.get('$INSUNITS',0))
    try:unit=decode(code) if code else None
    except (IndexError,ValueError):unit=None
    rows=[];issues=[];visited=0
    def walk(entities,parent,trail,ancestors,inherited_layer='0'):
        nonlocal visited
        if len(ancestors)>max_depth:raise ValueError('DXF block nesting exceeds explicit depth limit')
        for entity in entities:
            visited+=1
            if visited>max_entities:raise ValueError('DXF occurrence inventory exceeds explicit entity limit')
            kind=entity.dxftype();handle=entity.dxf.get('handle')
            source_layer=entity.dxf.get('layer','0')
            effective=inherited_layer if source_layer=='0' else source_layer
            occurrence=trail+[handle or 'unhandled-'+str(visited)]
            keep=not selected or effective in selected
            props={k:serial(v) for k,v in entity.dxf.all_existing_dxf_attribs().items()}
            row={'source_handle':handle,'occurrence_path':occurrence,'type':kind,
                 'source_layer':source_layer,'effective_layer':effective,'selected':keep,
                 'world_from_block_rows':[list(r) for r in parent.rows()],
                 'coordinate_contract':'Source entity attributes retain their own OCS/extrusion; matrix maps containing block coordinates to drawing WCS.',
                 'source_attributes':props}
            row['extrusion_normal']=serial(entity.dxf.get('extrusion',(0,0,1)))
            row['coordinate_system']='OCS' if kind in {'ARC','CIRCLE','LWPOLYLINE'} or (kind=='POLYLINE' and entity.is_2d_polyline) else 'WCS_or_entity_specific'
            if kind=='LWPOLYLINE':
                row['vertices_xy_start_end_width_bulge']=[list(p) for p in entity.get_points('xyseb')]
                row['closed']=entity.closed
            if kind=='POLYLINE':
                row['vertices']=[serial(v.dxf.location) for v in entity.vertices]
                row['closed']=entity.is_closed
            row['role']='block_reference' if kind=='INSERT' else 'profile_candidate' if kind in PROFILE_TYPES else 'annotation' if kind in ANNOTATION_TYPES else 'unclassified'
            rows.append(row)
            if kind!='INSERT':continue
            name=entity.dxf.name;row['block_name']=name
            if name in ancestors:
                issues.append({'kind':'cyclic_block','occurrence_path':occurrence,'block':name});continue
            block=entity.block()
            if block is None:
                issues.append({'kind':'missing_block','occurrence_path':occurrence,'block':name});continue
            row['block_units_code']=block.block_record.dxf.get('units',0)
            row['block_base_point']=serial(block.block.dxf.base_point)
            # ezdxf supplies OCS, scale, rotation and block-base-point handling.
            if entity.mcount>max_entities-visited:raise ValueError('DXF array exceeds explicit entity limit')
            inserts=entity.multi_insert() if entity.mcount>1 else [entity]
            for i,insert in enumerate(inserts):
                matrix=Matrix44.chain(insert.matrix44(),parent)
                branch=occurrence+(['array-cell-'+str(i)] if entity.mcount>1 else [])
                walk(block,matrix,branch,ancestors+[name],effective)
            if entity.attribs:
                # Attached ATTRIB coordinates already belong to the containing
                # reference frame; do not apply the INSERT transform twice.
                walk(entity.attribs,parent,occurrence+['attributes'],ancestors,inherited_layer)
                if entity.mcount>1:issues.append({'kind':'array_attributes_retained_at_source_occurrence','occurrence_path':occurrence})
    walk(doc.layouts.get(space),Matrix44(),[space],[])
    after=observe_file(path)
    if after['sha256']!=source['sha256']:raise ValueError('DXF source changed during inspection')
    chosen=[r for r in rows if r['selected']]
    return {'state':'INVENTORIED','source':source,'reader':{'library':'ezdxf','version':ezdxf.__version__,'recovery':False,'unit_conversion':False},
            'space':space,'available_spaces':names,'selected_layers':sorted(selected),'available_layers':sorted(available),
            'units':{'insunits_code':code,'label':unit,'evidence':'DXF $INSUNITS header','state':'DECLARED' if unit else 'NEEDS_UNIT_EVIDENCE'},
            'limits':{'max_entities':max_entities,'max_depth':max_depth,'max_bytes':max_bytes},
            'counts':{'occurrences':len(rows),'selected_occurrences':len(chosen),'by_type':dict(Counter(r['type'] for r in rows))},
            'entities':rows,'issues':issues,
            'handoff':{'action':'Create a mapped and explicitly cleaned derivative (CAD-08-A02)',
                       'agent_work':'Identify intended profile versus annotations/construction geometry; resolve unit/context evidence and choose target plane.',
                       'geometry_mapping':'Original coordinates and block transforms retained; source entity OCS conversion belongs to the selected geometry adapter.'}}


def _equal_attribute(value, candidate):
    if type(value) in (int, float):
        return type(candidate) in (int, float) and value == candidate
    if isinstance(value, list):
        return (isinstance(candidate, list) and len(value) == len(candidate)
                and all(_equal_attribute(a, b) for a, b in zip(value, candidate)))
    return type(value) is type(candidate) and value == candidate


def _match_attributes(entity, attributes, graphic_fields, source_handle):
    if not attributes:
        return {}
    stored = entity.dxf.all_existing_dxf_attribs()
    stored.update(graphic_fields)
    if source_handle is None:
        stored.pop('handle', None)
    else:
        stored['handle'] = source_handle
    matches = {}
    for name, expected in attributes:
        if name not in stored:
            return None
        value = serial(stored[name])
        if not isinstance(value, str):
            try:
                expected = json.loads(expected)
            except ValueError:
                return None
        if not _equal_attribute(value, expected):
            return None
        matches[name] = value
    return matches


def search(path, space, handle=None, entity_type=None, layer=None, block=None, attributes=()):
    """Find top-level DXF entities in one layout by their stored properties."""
    from ezdxf.entities import DXFTagStorage, is_graphic_entity

    if not space:
        raise ValueError('A drawing layout name is required')
    doc = _read_dxf(path)
    layout = doc.layouts.get(space)
    if handle is None:
        candidates = layout
    else:
        entity = doc.entitydb.get(handle.upper())
        candidates = [entity] if entity is not None and entity.is_alive and entity in layout else []

    matches = []
    for entity in candidates:
        kind = entity.dxftype()
        # Structural records can share the layout owner without being layout entities.
        if kind in {'BLOCK', 'ENDBLK', 'SEQEND'} or not is_graphic_entity(entity):
            continue
        if entity_type is not None and kind != entity_type.upper():
            continue
        if isinstance(entity, DXFTagStorage):
            graphic_fields = entity.graphic_properties()
            source_layer = graphic_fields.get('layer', '0')
            source_handle = entity.base_class.get_first_value(5, None)
        else:
            graphic_fields = {}
            source_layer = entity.dxf.get('layer', '0')
            # ezdxf can assign a handle during load and discards the original tags here.
            source_handle = None
        if layer is not None and doc.layers.key(source_layer) != doc.layers.key(layer):
            continue
        block_name = entity.dxf.name if kind == 'INSERT' else None
        if block is not None and (
            block_name is None or doc.blocks.key(block_name) != doc.blocks.key(block)
        ):
            continue
        source_attributes = _match_attributes(entity, attributes, graphic_fields, source_handle)
        if source_attributes is None:
            continue
        match = {'lookup_handle': entity.dxf.handle, 'type': kind, 'source_layer': source_layer}
        if source_handle is not None:
            match['source_handle'] = source_handle
        if block_name is not None:
            match['block_name'] = block_name
        if source_attributes:
            match['source_attributes'] = source_attributes
        matches.append(match)
    return {'state': 'SEARCHED', 'space': layout.name, 'entities': matches}


def _search_main(argv):
    parser = argparse.ArgumentParser(description='Find DXF entities in one drawing layout.')
    parser.add_argument('source', type=Path)
    parser.add_argument('--space', required=True, metavar='LAYOUT')
    parser.add_argument('--handle')
    parser.add_argument('--type', dest='entity_type')
    parser.add_argument('--layer')
    parser.add_argument('--block')
    parser.add_argument('--attribute', action='append', nargs=2, default=[], metavar=('FIELD', 'VALUE'))
    args = parser.parse_args(argv)
    try:
        from ezdxf import DXFError
    except ImportError as error:
        print(json.dumps({'state': 'FAILED', 'error': str(error)}))
        return 2
    try:
        result = search(args.source, args.space, args.handle, args.entity_type,
                        args.layer, args.block, args.attribute)
    except (OSError, ValueError, KeyError, DXFError) as error:
        print(json.dumps({'state': 'FAILED', 'error': str(error)}))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == '--search':
        return _search_main(argv[1:])
    p=argparse.ArgumentParser(description=__doc__, epilog='Use --search --help for layout search.')
    p.add_argument('source',type=Path);p.add_argument('--space',default='Model');p.add_argument('--layer',action='append')
    p.add_argument('--max-entities',type=int,default=10000);p.add_argument('--max-depth',type=int,default=32)
    p.add_argument('--max-bytes',type=int,default=67108864);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(argv)
    try:
        if a.output.exists():raise FileExistsError('Existing output preserved: '+str(a.output))
        if a.output.resolve()==a.source.resolve():raise ValueError('Source and output must differ')
        result=inspect(a.source,a.space,a.layer,a.max_entities,a.max_depth,a.max_bytes)
        with a.output.open('x',encoding='utf-8') as stream:json.dump(result,stream,indent=2,ensure_ascii=False,allow_nan=False);stream.write('\n')
        print(json.dumps({'state':result['state'],'output':str(a.output),'counts':result['counts'],'units':result['units']}));return 0
    except (OSError,ValueError,KeyError,ImportError) as e:
        print(json.dumps({'state':'FAILED','error':str(e)}));return 2


if __name__=='__main__':sys.exit(main())
