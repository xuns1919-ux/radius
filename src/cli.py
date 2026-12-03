"""Radius v0.3 command line.

Usage (from /opt/radius):
    python3 -m src.cli get
    python3 -m src.cli version
    python3 -m src.cli commit --feeling "..." --reason "..." [--cause ...]
    python3 -m src.cli recall --feeling "..." [--cause ...] [--meaning ...]
    python3 -m src.cli reflect --decision unchanged|changed|uncertain
    python3 -m src.cli hint
    python3 -m src.cli calibrate --episode <id> --feedback "..." \
        --observation "..." --avoid "a;b"
    python3 -m src.cli delete --episode <id> --by owner [--reason ...]
    python3 -m src.cli restore --episode <id>
    python3 -m src.cli export [--out data/export.json]
    python3 -m src.cli shadow
    python3 -m src.cli shadow-end            # 只看是否已跑满 + 待确认通知，不结束
    python3 -m src.cli shadow-end --confirm --by owner
                                            # 只有实例拥有者能确认结束影子期
    python3 -m src.cli veto --shadow <id>
    python3 -m src.cli auth list            # 看已发的 OAuth 授权（只列
                                            # 授权 id / 应用 / scope，不列 token）
    python3 -m src.cli auth revoke --grant <grant_id>
                                            # 撤销一次授权，令牌立刻失效
    python3 -m src.cli status

Data lives in ./data/store.json. The embedding client reads its URL / key
from the environment (SELF_STATE_FEELING_EMBEDDING_*) or, on the server,
from /etc/radius.env. Secrets are never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from embedding import EmbeddingClient  # noqa: E402
from injection import start_conversation, weak_hint  # noqa: E402
from lifecycle import export_to_file, restore, soft_delete  # noqa: E402
from oauth import AuthStore  # noqa: E402
from radius_commit import commit  # noqa: E402
from radius_get import get_current  # noqa: E402
from radius_recall import claim_candidate, recall  # noqa: E402
from radius_reflect import reflect  # noqa: E402
from shadow import (auto_pass_due, check_end_ready, confirm_end,  # noqa: E402
                    summary as shadow_summary, veto)  # noqa: E402
from store import Store  # noqa: E402
from voice import calibrate  # noqa: E402


def base_dir() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config():
    with open(os.path.join(base_dir(), "config.json"), encoding="utf-8") as fh:
        return json.load(fh)


def read_version() -> str:
    """Version string from the VERSION file at the repo root."""
    try:
        with open(os.path.join(base_dir(), "VERSION"),
                  encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return "unknown"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="radius")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("get")
    sub.add_parser("hint")
    sub.add_parser("status")
    sub.add_parser("version")
    sub.add_parser("shadow")
    p = sub.add_parser("commit")
    p.add_argument("--feeling", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--cause")
    p.add_argument("--meaning")
    p.add_argument("--carry")
    p.add_argument("--pleasure-band", choices=["negative", "neutral", "positive"])
    p.add_argument("--arousal-band", choices=["low", "medium", "high"])
    p = sub.add_parser("recall")
    p.add_argument("--feeling", required=True)
    p.add_argument("--cause")
    p.add_argument("--meaning")
    p.add_argument("--exact", action="store_true")
    p = sub.add_parser("reflect")
    p.add_argument("--decision", required=True,
                   choices=["unchanged", "changed", "uncertain"])
    p.add_argument("--reason", default="")
    p = sub.add_parser("calibrate")
    p.add_argument("--episode", required=True)
    p.add_argument("--feedback", required=True)
    p.add_argument("--observation", required=True)
    p.add_argument("--avoid", default="")
    p = sub.add_parser("delete")
    p.add_argument("--episode", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--reason", default="")
    p = sub.add_parser("restore")
    p.add_argument("--episode", required=True)
    p = sub.add_parser("export")
    p.add_argument("--out", default=None)
    p = sub.add_parser("shadow-end")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--by", default="")
    p = sub.add_parser("veto")
    p.add_argument("--shadow", required=True)
    p = sub.add_parser("claim")
    p.add_argument("--episode", required=True)
    p = sub.add_parser("auth")
    p.add_argument("action", choices=["list", "revoke"])
    p.add_argument("--grant", default="")
    args = ap.parse_args(argv)

    cfg = load_config()
    store = Store(os.path.join(base_dir(), "data"))
    cfg_emb = cfg.get("embedding", {})
    client = EmbeddingClient(model=cfg_emb.get("model"),
                             provider=cfg_emb.get("provider"))

    if args.cmd == "get":
        print(json.dumps(get_current(store), ensure_ascii=False, indent=2))
    elif args.cmd == "version":
        print(json.dumps({"version": read_version()}, ensure_ascii=False))
    elif args.cmd == "hint":
        print(json.dumps(start_conversation(store), ensure_ascii=False, indent=2))
    elif args.cmd == "status":
        print(json.dumps({
            "embedding": {"model": cfg_emb.get("model"),
                          "provider": cfg_emb.get("provider")},
            "episodes": len(store.episodes(include_deleted=True)),
            "active_episodes": len(store.episodes()),
            "shadow": shadow_summary(store),
            "current": get_current(store),
        }, ensure_ascii=False, indent=2))
    elif args.cmd == "commit":
        data = {"feeling": args.feeling, "reason": args.reason,
                "cause": args.cause, "meaning": args.meaning,
                "carry": args.carry,
                "pleasure_band": args.pleasure_band,
                "arousal_band": args.arousal_band}
        out = commit(store, data, client, cfg)
        print(json.dumps({"episode_id": out["episode"]["id"],
                          "warnings": out["warnings"],
                          "duplicate": out["duplicate"],
                          "duplicate_check": out["duplicate_check"]},
                         ensure_ascii=False, indent=2))
    elif args.cmd == "recall":
        query = {"feeling": args.feeling, "cause": args.cause,
                 "meaning": args.meaning}
        out = recall(store, query, client, cfg, exact=args.exact)
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.cmd == "reflect":
        print(json.dumps(reflect(store, args.decision, reason=args.reason),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "calibrate":
        avoid = [x for x in args.avoid.split(";") if x] if args.avoid else []
        cal = calibrate(store, args.episode, args.feedback,
                        args.observation, avoid)
        print(json.dumps(cal, ensure_ascii=False, indent=2))
    elif args.cmd == "delete":
        ep = soft_delete(store, args.episode, args.by, args.reason)
        print(json.dumps({"deleted": ep["id"], "deleted_at": ep["deleted_at"]},
                         ensure_ascii=False, indent=2))
    elif args.cmd == "restore":
        ep = restore(store, args.episode)
        print(json.dumps({"restored": ep["id"]}, ensure_ascii=False, indent=2))
    elif args.cmd == "export":
        out = args.out or os.path.join(base_dir(), "data", "export.json")
        print(export_to_file(store, out))
    elif args.cmd == "shadow":
        now = __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc)
        changed = auto_pass_due(store, now, cfg)
        check_end_ready(store, now, cfg)
        print(json.dumps({"summary": shadow_summary(store),
                          "auto_passed_now": len(changed),
                          "pending": [e for e in store.data["shadow_log"]
                                      if e["judgement"] == "pending"]},
                         ensure_ascii=False, indent=2))
    elif args.cmd == "shadow-end":
        now = __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc)
        if not args.confirm:
            note = check_end_ready(store, now, cfg)
            print(json.dumps({"ended": shadow_summary(store)["ended"],
                              "end_ready": shadow_summary(store)["end_ready"],
                              "end_notification": note},
                             ensure_ascii=False, indent=2))
        else:
            try:
                out = confirm_end(store, now=now, by=args.by, config=cfg)
            except ValueError as exc:
                print(json.dumps({"error": str(exc)},
                                 ensure_ascii=False), file=sys.stderr)
                return 2
            print(json.dumps(out, ensure_ascii=False, indent=2))
    elif args.cmd == "veto":
        print(json.dumps(veto(store, args.shadow), ensure_ascii=False, indent=2))
    elif args.cmd == "claim":
        print(json.dumps(claim_candidate(store, args.episode),
                         ensure_ascii=False, indent=2))
    elif args.cmd == "auth":
        auth_store = AuthStore(os.path.join(base_dir(), "data"), cfg)
        if args.action == "list":
            print(json.dumps({"grants": auth_store.list_grants()},
                             ensure_ascii=False, indent=2))
        else:
            if not args.grant:
                print(json.dumps({"error": "auth revoke needs --grant <id>"},
                                 ensure_ascii=False), file=sys.stderr)
                return 2
            try:
                grant = auth_store.revoke(args.grant)
            except ValueError as exc:
                print(json.dumps({"error": str(exc)},
                                 ensure_ascii=False), file=sys.stderr)
                return 2
            print(json.dumps({"revoked": True,
                              "grant_id": grant["grant_id"]},
                             ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
