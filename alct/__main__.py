import argparse, json, sys
from .core import validate, road_bounds, affected

def read(path):
    with open(path, encoding='utf8') as f: return json.load(f, parse_constant=lambda x: (_ for _ in ()).throw(ValueError('Non-finite number')))

def main():
    p=argparse.ArgumentParser(prog='alct'); sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('capabilities')
    for command in ('validate','road-bounds'):
        s=sub.add_parser(command); s.add_argument('file')
    s=sub.add_parser('diff'); s.add_argument('old'); s.add_argument('new')
    args=p.parse_args(); result={'ok':False,'data':{},'warnings':[],'errors':[]}
    try:
        if args.command == 'capabilities': result.update(ok=True,data={'commands':['capabilities','validate','road-bounds','diff'],'ue_bridge':False,'apply':False})
        else:
            plans=[read(args.old),read(args.new)] if args.command=='diff' else [read(args.file)]
            errors=[e for plan in plans for e in validate(plan)]
            if errors: result['errors']=errors
            else: result.update(ok=True,data={} if args.command=='validate' else road_bounds(plans[0]) if args.command=='road-bounds' else affected(*plans))
    except (OSError,ValueError,TypeError) as e: result['errors']=[{'code':'INPUT_ERROR','message':str(e)}]
    print(json.dumps(result,ensure_ascii=False,allow_nan=False)); return 0 if result['ok'] else 1
if __name__=='__main__': sys.exit(main())
