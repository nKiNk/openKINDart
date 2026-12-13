import argparse
import json
from pathlib import Path
import sys
import urllib.request
import urllib.error


def main(argv=None, base=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('tool')
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--tid', required=True)
    parser.add_argument('--args-file')
    parser.add_argument('--query', action='append')
    parser.add_argument('--code')
    args=parser.parse_args(argv)
    if base is None:
        base=json.loads(Path(__file__).with_name('connection.json').read_text(encoding='utf-8'))['base']
    values=json.loads(Path(args.args_file).read_text(encoding='utf-8-sig')) if args.args_file else {}
    if not isinstance(values,dict):
        parser.error('args-file에는 인자 객체를 저장하세요.')
    if args.query:
        values['queries' if args.tool=='guide_bundle' else 'query']=args.query if args.tool=='guide_bundle' else ' '.join(args.query)
    if args.code:values['code']=args.code
    payload={'workspace':str(Path(args.workspace).resolve()),'tid':args.tid,'args':values}
    data=json.dumps(payload,ensure_ascii=False).encode('utf-8')
    from urllib.parse import quote
    request=urllib.request.Request(base+'/'+quote(args.tool,safe=''),data=data,headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(request,timeout=180) as response:
            result=json.load(response)
    except urllib.error.HTTPError as exc:
        result={'ok':False,'status':exc.code,'detail':exc.read().decode('utf-8',errors='replace')}
    except urllib.error.URLError as exc:
        result={'ok':False,'detail':str(exc.reason)}
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
    if not result.get('ok'):raise SystemExit(1)


if __name__=='__main__':
    main()
