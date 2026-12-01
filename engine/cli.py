"""Command line: run an engagement, work the decision queue, produce outputs, serve the API.

    nistagent run      --engagement-file scope.yaml --inbox ./inbox [--db URL] [--out DIR]
    nistagent queue    --engagement ID
    nistagent decide   ITEM_ID --as reviewer --user alice (--approve | --override VERDICT --reason TEXT)
    nistagent report   --engagement ID --out DIR
    nistagent serve
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import yaml

from .audit import verify
from .decisions import decide
from .gateway import Gateway, GatewayConfig
from .models import EngagementScope, State
from .owners import InboxChannel
from .observability import configure_logging
from .pipeline import Engine
from .reporting import item_outcome, write_outputs
from .store import Store

DEFAULT_DB = os.environ.get("DATABASE_URL", "sqlite:///.runs/engine.db")


def _store(url: str) -> Store:
    if url.startswith("sqlite:///") and not url.startswith("sqlite:////"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return Store(url)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="nistagent", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=DEFAULT_DB)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="plan and run an engagement against an evidence inbox")
    r.add_argument("--engagement-file", required=True, type=Path)
    r.add_argument("--inbox", required=True, type=Path, help="folder with one sub-folder of evidence per owner")
    r.add_argument("--vault", type=Path, default=Path(".runs/vault"))
    r.add_argument("--workers", type=int, default=int(os.environ.get("ENGINE_WORKERS", 8)))
    r.add_argument("--out", type=Path, default=Path(".runs/out"))

    q = sub.add_parser("queue", help="list escalated items")
    q.add_argument("--engagement", required=True)

    d = sub.add_parser("decide", help="approve or override an escalated item")
    d.add_argument("item")
    d.add_argument("--as", dest="role", required=True)
    d.add_argument("--user", required=True)
    g = d.add_mutually_exclusive_group(required=True)
    g.add_argument("--approve", action="store_true")
    g.add_argument("--override", metavar="VERDICT")
    d.add_argument("--reason", default="")
    d.add_argument("--regression-dir", type=Path, default=Path("evals/regression"))

    o = sub.add_parser("report", help="write report.md and OSCAL outputs")
    o.add_argument("--engagement", required=True)
    o.add_argument("--out", type=Path, default=Path(".runs/out"))

    a = sub.add_parser("audit", help="verify the engagement's audit chain and evidence integrity")
    a.add_argument("--engagement", required=True)
    a.add_argument("--vault", type=Path, default=Path(".runs/vault"))

    s = sub.add_parser("serve", help="run the HTTP API (authentication from AUTH_MODE; see api/security.py)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)

    args = ap.parse_args(argv)
    configure_logging(level=os.environ.get("LOG_LEVEL", "WARNING"))
    store = _store(args.db)

    if args.cmd == "run":
        scope = EngagementScope.model_validate(yaml.safe_load(args.engagement_file.read_text(encoding="utf-8")))
        engine = Engine(store, Gateway(store, GatewayConfig.from_env()), InboxChannel(args.inbox), args.vault,
                        workers=args.workers)
        eid = engine.start(scope)
        engine.run(eid)
        paths = write_outputs(store, eid, args.out / eid)
        _print_summary(store, eid)
        print(f"\noutputs: {', '.join(str(p) for p in paths.values())}")
    elif args.cmd == "queue":
        for it in store.items(args.engagement, State.ESCALATED):
            out = item_outcome(it)
            print(f"{it.id:55} {str(out['verdict']):22} {it.data.get('severity') or '-':7} "
                  f"{','.join(it.data.get('escalation_reasons', []))}")
    elif args.cmd == "decide":
        res = decide(store, args.item, actor=args.user, role=args.role,
                     action="approve" if args.approve else "override", verdict=args.override, reason=args.reason,
                     regression_dir=args.regression_dir)
        print(res)
    elif args.cmd == "report":
        for p in write_outputs(store, args.engagement, args.out / args.engagement).values():
            print(p)
    elif args.cmd == "audit":
        res = verify(store, args.engagement, args.vault)
        print(json.dumps(res, indent=2))
        raise SystemExit(0 if res["ok"] else 1)
    elif args.cmd == "serve":
        import uvicorn

        from api.app import create_app
        from api.security import auth_from_env
        uvicorn.run(create_app(store, Path("evals/regression"), auth=auth_from_env(), vault_root=Path(".runs/vault")),
                    host=args.host, port=args.port)


def _print_summary(store: Store, eid: str) -> None:
    items = store.items(eid)
    print(f"engagement {eid}: {len(items)} items")
    for st in (State.CLOSED, State.ESCALATED):
        print(f"  {st.value:10} {sum(1 for i in items if i.state == st)}")


if __name__ == "__main__":
    main()
