"""Building-level draft composition and Landscape previews for Paper Layout."""

from copy import deepcopy
from alct.blockout import BlockoutError, canonical, fields
from alct.heightfield import (HEIGHT_ZERO, edit, generate, ground_sampler, heights, manual_samples, same_grid,
                             terrain_source, visible_heights)


def layout_terrain(layout, *, recipe=None, source=None, patches=None):
    if recipe is not None and source is not None:
        raise BlockoutError("INVALID_HEIGHTFIELD", "Send a terrain recipe or a complete R16 grid.")
    if recipe is not None:
        source, _ = generate(recipe)
    previous = layout.get("heightfield")
    if source is not None:
        terrain_source(source)
        if "heightmap_r16" not in source:
            raise BlockoutError("INVALID_HEIGHTFIELD", "The source needs a 16-bit R16 base.")
        if previous:
            if "heightmap_r16" not in previous or not same_grid(previous, source):
                raise BlockoutError("TERRAIN_GRID_CHANGED", "Use the same R16 grid, datum and XY spacing for a terrain revision.")
            source = {**source, "patches": previous["patches"]}
            if "manual_heightmap_r16" in previous:
                source.setdefault("manual_heightmap_r16", previous["manual_heightmap_r16"])
    else:
        source = previous
    if source is None:
        raise BlockoutError("INVALID_HEIGHTFIELD", "Generate or import a terrain base first.")
    layout = {**layout, "heightfield": deepcopy(source)}
    if recipe is not None:
        layout["terrain_recipe"] = recipe
    elif previous is None or previous.get("heightmap_r16") != source.get("heightmap_r16"):
        layout.pop("terrain_recipe", None)
    if patches is not None:
        if not isinstance(patches, list):
            raise BlockoutError("INVALID_HEIGHTFIELD", "Terrain patches must be a list.")
        for row in patches:
            if not fields(row, {"mode", "bounds", "value_cm"}, {"falloff_cells"}):
                raise BlockoutError("INVALID_HEIGHTFIELD", "Invalid terrain patch fields.")
            edit(layout, "terrain.patch", row)
    terrain_source(layout["heightfield"])
    return layout


def read_level_terrain(layout, imported):
    terrain_source(imported)
    previous=layout.get("heightfield", {})
    out={**layout}
    if ("heightmap_r16" in previous and same_grid(previous,imported)
            and heights(canonical(previous))==heights(canonical(imported))):
        out["heightfield"]={k:v for k,v in previous.items() if k!="manual_heightmap_r16"}
        if "manual_heightmap_r16" in imported:
            out["heightfield"]["manual_heightmap_r16"]=imported["manual_heightmap_r16"]
    else:
        out["heightfield"]=imported
        out.pop("terrain_recipe",None)
    return out


def terrain_preview(source):
    ox,oy,oz=source['origin_cm']; w,h=source['quads']; step=source['cell_cm']; stride=w+1
    grid=visible_heights(canonical(source))
    # Omit interior columns with no horizontal grade change. Keep excavation edges at native resolution.
    columns={0,w,*(min(w,i+8) for i in range(0,w,8))}
    if 'heightmap_r16' in source:
        # R16 can change at every sample. Allow a full-resolution preview on smaller maps.
        columns.update(range(0, w+1, 1 if w*h <= 64000 else 2))
        for i,z in enumerate(manual_samples(source)):
            if z!=HEIGHT_ZERO:
                col=i%stride
                columns.update((max(0,col-1),col,min(w,col+1)))
    for patch in source['patches']:
        a,_,b,_=patch['bounds']
        if patch.get('falloff_cells'):
            columns.update(range(a,b+1))
        columns.update([max(0,a-1),a,b,min(w,b+1)])
    xs=sorted(columns)
    vertices=[[ox+x*step,oy+y*step,oz+grid[y*stride+x]-HEIGHT_ZERO] for y in range(h+1) for x in xs]
    nx=len(xs)
    triangles=[]
    for y in range(h):
        for x in range(nx-1):
            a=y*nx+x; b=a+1; c=a+nx; d=c+1
            triangles.extend(([a,b,d],[a,d,c]))
    z=[p[2] for p in vertices]
    return {'vertices':vertices,'triangles':triangles},[[ox,oy,min(z)],[ox+w*step,oy+h*step,max(z)]]


def building_contract(layout, regions, links, require):
    if 'building_access' not in layout:
        return
    records=layout['building_access']
    require(isinstance(records,list) and records,'可进入建筑清单需要至少一栋楼。')
    structures={s['id']:s for s in layout['structures']}
    owned=set()
    ids=set()
    used_rooms=set()
    for b in records:
        require(fields(b,{'id','label','entry','rooms','levels'}) and isinstance(b['id'],str)
                and isinstance(b['label'],str) and b['label'].strip() and b['id'] not in ids,
                '可进入建筑需要唯一 ID。')
        ids.add(b['id'])
        require(isinstance(b['rooms'],list) and len(b['rooms'])>=2 and len(set(b['rooms']))==len(b['rooms'])
                and not (used_rooms & set(b['rooms'])) and isinstance(b['levels'],list) and b['levels'],
                '可进入建筑必须拥有至少两个独立房间和一个楼层。',b['id'])
        used_rooms.update(b['rooms'])
        entry=links.get(b['entry'])
        require(entry is not None, '楼栋缺少通向街面的入口连接。',b['id'])
        interior=set(); floors=set()
        for level in b['levels']:
            require(fields(level,{'label','z_cm','structures','regions'}) and isinstance(level['label'],str)
                    and isinstance(level['z_cm'],(float,int)) and isinstance(level['regions'],list)
                    and isinstance(level['structures'],list) and level['structures'] and level['regions'],
                    '楼层需要标高、空间与真实构件。',b['id'])
            require(all(key in regions and key not in interior for key in level['regions'])
                    and all(key in structures and key not in owned for key in level['structures']),
                    '楼层缺少有效的构件或重复引用楼层。',b['id'])
            require(all(abs(regions[key]['floor_z_cm']-level['z_cm'])<=45 for key in level['regions']),
                    '房间标高与所属楼层不一致。',b['id'])
            owner_geometry=[structures[key] for key in level['structures']]
            require(any(s['role']=='wall' for s in owner_geometry) and any(s['role']=='floor' for s in owner_geometry),
                    '楼层须有可检验的墙体和楼板。',b['id'])
            floors.update(s['region'] for s in owner_geometry if s['role']=='floor')
            owned.update(level['structures']); interior.update(level['regions'])
        require(entry['to'] in interior and entry['from'] not in interior,
                '楼栋入口必须由街面接入室内。',b['id'])
        require(all(r in interior and r in floors and regions[r]['type']=='room' for r in b['rooms']),
                '每个可探索房间须为所声明楼层的独立房间，并有实体地板。',b['id'])
        reached={entry['to']}
        while True:
            more={l['to'] for l in links.values() if l['from'] in reached and l['to'] in interior and l['kind']!='one_way'}
            more|={l['from'] for l in links.values() if l['to'] in reached and l['from'] in interior and l['kind']!='one_way'}
            if more<=reached:
                break
            reached|=more
        require(set(b['rooms'])<=reached,'所有房间必须从街面入口可进可出。',b['id'])


def merge_building(layout,patch):
    """Apply one module, preserving all data outside its revision scope."""
    from .model import validate
    from alct.blockout import digest
    optional={'routes','replace_regions','replace_connections','replace_routes'}
    if not fields(patch,{'base_sha256','building','replace_structures','regions','connections','structures'},optional):
        raise BlockoutError('INVALID_BUILDING_PATCH','楼栋局部修改格式无效。')
    if digest(layout)!=patch['base_sha256']:
        raise BlockoutError('STALE_BUILDING_PATCH','底图已经变更。请用当前草案重新核对楼栋。')
    updated=deepcopy(layout)
    current={b['id']:b for b in layout.get('building_access',[])}
    incoming=patch['building']
    before=current.get(incoming['id'])
    ids=set(patch['replace_structures'])
    new_ids={s['id'] for s in patch['structures']}
    if len(ids)!=len(patch['replace_structures']) or not ids or not ids<={s['id'] for s in layout['structures']}:
        raise BlockoutError('INVALID_BUILDING_PATCH','必须指定要替换的现有楼壳构件。')
    if before:
        permitted={s for level in before['levels'] for s in level['structures']}
        if not ids<=permitted:
            raise BlockoutError('INVALID_BUILDING_PATCH','局部修改超出目标楼栋。')
    elif ids!={incoming['id']}:
        raise BlockoutError('INVALID_BUILDING_PATCH','首次转换只能替换同 ID 的普通楼壳。')
    if not new_ids<={s for level in incoming['levels'] for s in level['structures']}:
        raise BlockoutError('INVALID_BUILDING_PATCH','新增构件需要登记到楼栋楼层。')
    old_rooms={r for level in before['levels'] for r in level['regions']} if before else set()
    old_links={l['id'] for l in layout['connections'] if old_rooms.intersection((l['from'],l['to']))}
    old_routes={r['id'] for r in layout['routes'] if {l.removeprefix('-') for l in r['connections']}<=old_links}
    permitted={'structures':ids,'regions':old_rooms,'connections':old_links,'routes':old_routes}
    for key in ('regions','connections','structures','routes'):
        removing=set(patch.get('replace_'+key,[]))
        if not removing<=permitted[key]:
            raise BlockoutError('INVALID_BUILDING_PATCH','只能替换本楼栋拥有的空间、连接及路线。')
        updated[key]=[row for row in updated[key] if row['id'] not in removing]
        updated[key].extend(deepcopy(patch.get(key,[])))
    current[incoming['id']]=deepcopy(incoming)
    updated['building_access']=list(current.values())
    validate(updated)
    return updated
