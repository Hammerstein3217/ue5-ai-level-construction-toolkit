import math

def valid_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

def validate(plan):
    errors = []
    def fail(code, message): errors.append({'code': code, 'message': message})
    if not isinstance(plan, dict): return [{'code':'INVALID_PLAN','message':'Expected object'}]
    if plan.get('schema_version') != '1.0': fail('UNSUPPORTED_SCHEMA', 'Expected version 1.0')
    if not isinstance(plan.get('plan_id'), str) or not plan.get('plan_id'): fail('INVALID_ID', 'Missing plan_id')
    world = plan.get('world', {})
    bounds = world.get('bounds_cm') if isinstance(world, dict) else None
    if not (isinstance(bounds, list) and len(bounds) == 4 and all(valid_number(x) for x in bounds) and bounds[0] < bounds[2] and bounds[1] < bounds[3]): fail('INVALID_BOUNDS', 'Expected ordered finite bounds')
    ids, regions, roads = set(), {}, []
    for key in ('regions', 'roads', 'terrain_ops'):
        items = plan.get(key, [])
        if not isinstance(items, list): fail('INVALID_LIST', key); continue
        for obj in items:
            if not isinstance(obj, dict) or not isinstance(obj.get('id'), str) or not obj['id']: fail('INVALID_ID', key); continue
            ident = obj['id']
            if ident in ids: fail('DUPLICATE_ID', ident)
            ids.add(ident)
            if key == 'regions':
                regions[ident] = obj
                p = obj.get('center_cm')
                if not (isinstance(p, list) and len(p) == 3 and all(valid_number(x) for x in p)): fail('INVALID_POSITION', ident)
            if key == 'roads':
                roads.append(obj)
                for field in ('max_grade', 'width_cm'):
                    if not valid_number(obj.get(field)) or obj[field] <= 0: fail('INVALID_ROAD', ident + ': ' + field)
    for road in roads:
        if road.get('from') not in regions or road.get('to') not in regions: fail('MISSING_REFERENCE', road['id'])
        if road.get('from') == road.get('to'): fail('INVALID_ROAD', road['id'] + ': endpoints identical')
    return errors

def road_bounds(plan):
    regions = {r['id']:r for r in plan.get('regions', [])}
    result = []
    for road in plan.get('roads', []):
        a, b = regions[road['from']]['center_cm'], regions[road['to']]['center_cm']
        minimum = abs(a[2]-b[2])/road['max_grade']
        distance = math.hypot(a[0]-b[0], a[1]-b[1])
        result.append({'road_id':road['id'], 'straight_horizontal_cm':distance, 'minimum_horizontal_path_cm':minimum, 'straight_line_meets_average_grade':distance >= minimum, 'route_status':'not_solved'})
    return result

def affected(old, new):
    def index(p): return {x['id']:(kind,x) for kind in ('regions','roads','terrain_ops') for x in p.get(kind, [])}
    a,b=index(old),index(new)
    changed={k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
    result=set(changed)
    for p in (old,new):
        for r in p.get('roads', []):
            if r.get('from') in changed or r.get('to') in changed: result.add(r['id'])
    return {'changed_ids':sorted(changed),'affected_ids':sorted(result),'complete':False,'warning':'Spatial and terrain dependencies require UE inspection.'}
