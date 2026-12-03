import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .desk import Desk, principal
from .domain import COMMAND, TITLE
from .http_api import server
from .primitives import Problem, decode, record
from .domain import replay, sample_document
from .rollback_turnover import walkthrough as rollback_turnover


def input_command(routes, verb, operation, *, role=False):
    item = routes.add_parser(verb)
    item.set_defaults(action=operation, needs_body=True)
    item.add_argument('--input', default='-', metavar='JSON')
    if role:
        item.add_argument('--role', choices=['reader','reviewer','operator'], default='reader')


def parser():
    app = argparse.ArgumentParser(prog='toolturn', description=TITLE)
    app.add_argument('--db', default=os.getenv('DESK_DB') or 'state/catalog.sqlite3')
    routes = app.add_subparsers(dest='command',required=True)
    for label,binding in [('import','stage'),('publish','release'),('rollback','restore'),('signal','update'),(COMMAND,'lookup')]:
        input_command(routes,label,binding,role=binding=='lookup')
    for routine in ('demo','status','bootstrap'):
        routes.add_parser(routine).set_defaults(action=routine,needs_body=False)
    listener = routes.add_parser('serve')
    listener.add_argument('--bind',default='127.0.0.1')
    listener.add_argument('--port',default=8000,type=int)
    listener.set_defaults(action='serve',needs_body=False)
    return app


def load(source):
    if source=='-':
        raw = sys.stdin.buffer.read()
    else:
        with Path(source).open('rb') as stream:
            raw = stream.read()
    return record(decode(raw),'input')


def perform(args):
    binding = args.action
    if binding=='demo':
        with TemporaryDirectory(prefix='sample-desk-') as folder:
            report = replay(Desk(Path(folder)/'walkthrough.sqlite3'))
            report['rollback_turnover'] = rollback_turnover(Desk(Path(folder)/'turnover.sqlite3'))
            return report
    active = Desk(args.db)
    if binding=='serve':
        return server(active,args.bind,args.port)
    if binding=='status':
        return active.inspect()
    if binding=='bootstrap':
        return active.bootstrap(sample_document())
    data = load(args.input)
    if binding=='lookup':
        return active.lookup(data,principal(args.role))
    return getattr(active,binding)(data)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = perform(args)
    except Problem as error:
        print(json.dumps(error.response(),ensure_ascii=False),file=sys.stderr)
        return 2
    except OSError as error:
        print(json.dumps({'error':'LOCAL_IO_ERROR','detail':str(error)},ensure_ascii=False),file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    if result is not None:
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
