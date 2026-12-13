import argparse
import json
from _kindart_dart.client import request


def main():
    parser = argparse.ArgumentParser(description='OpenDART JSON 조회')
    parser.add_argument('endpoint', help='list.json 등 JSON API 이름')
    parser.add_argument('params', nargs='*', help='corp_code=00126380 형태의 조회 조건')
    args = parser.parse_args()
    if not args.endpoint.endswith('.json'):
        parser.error('JSON API만 지원합니다. 원문은 dart_get_document 도구를 사용하세요.')
    params = {}
    for value in args.params:
        name, sep, text = value.partition('=')
        if not sep or name == 'crtfc_key':
            parser.error('조회 조건은 이름=값 형식입니다. 키는 환경설정에서 읽습니다.')
        params[name] = text
    print(json.dumps(request(args.endpoint, params), ensure_ascii=False))


if __name__ == '__main__':
    main()
