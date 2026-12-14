"""Operational commands: ``python -m app.cli <command>``.

create-admin   bootstrap a platform administrator (password read from a prompt or stdin;
               never a fixed default)
purge          apply retention: expired sessions, old rate-limit buckets, old audit entries
import-legacy  import a legacy mostra.db (SQLite) into a new event (dry-run available)
seed-demo      development/test only: load one of the nine demonstration scenarios
"""

from __future__ import annotations

import argparse
import getpass
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_

from app.core import ratelimit
from app.core.errors import AppError
from app.database.models import AuthSession
from app.database.session import get_sessionmaker
from app.modules import audit
from app.modules.auth import service as auth


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Senha (mín. 12 caracteres): ")
    if first != getpass.getpass("Repita a senha: "):
        raise SystemExit("As senhas não conferem.")
    return first


def create_admin(args: argparse.Namespace) -> int:
    password = _read_password(args.password_stdin)
    with get_sessionmaker()() as db:
        try:
            user = auth.create_user(db, args.email, args.name, password, superadmin=True)
        except AppError as e:
            print(e.message, file=sys.stderr)
            return 1
        db.commit()
        print(f"Administrador criado: {user.email} (id {user.id})")
    return 0


def purge(args: argparse.Namespace) -> int:
    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        res = db.execute(
            delete(AuthSession).where(
                or_(AuthSession.expires_at < now - timedelta(days=1), AuthSession.revoked_at < now - timedelta(days=1))
            )
        )
        db.commit()
        n_sessions = res.rowcount or 0  # type: ignore[attr-defined]
        n_audit = audit.purge(db, args.audit_retention_days)
    n_buckets = ratelimit.purge_expired()
    print(f"sessões removidas: {n_sessions} · auditoria removida: {n_audit} · limites removidos: {n_buckets}")
    return 0


def import_legacy_cmd(args: argparse.Namespace) -> int:
    import json
    from pathlib import Path

    from app.database.models import EventStatus
    from app.importer.legacy import ImportAborted, import_legacy

    with get_sessionmaker()() as db:
        try:
            report = import_legacy(
                db,
                Path(args.source),
                args.slug,
                args.name,
                timezone=args.timezone,
                status=EventStatus(args.status),
                dry_run=args.dry_run,
                backup_dir=Path(args.backup_dir) if args.backup_dir else None,
            )
        except ImportAborted as e:
            print(f"importação cancelada: {e}", file=sys.stderr)
            return 1
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0


def seed_demo(args: argparse.Namespace) -> int:
    from app.core.config import get_settings
    from app.devseed import CENARIOS, seed

    if get_settings().environment == "production":
        print("seed-demo é bloqueado em produção.", file=sys.stderr)
        return 2
    if args.scenario not in CENARIOS:
        print("cenários: " + ", ".join(CENARIOS), file=sys.stderr)
        return 1
    with get_sessionmaker()() as db:
        report, s = seed(db, args.scenario, args.slug)
    print(
        f"evento {report.event_id} criado ({args.slug or 'demo-' + args.scenario}); "
        f"reconciliação: {'ok' if not report.mismatches else report.mismatches}"
    )
    for code, label in list(s.rotulos.items())[:40]:
        print(f"  {code}  {label}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-admin", help="cria um administrador da plataforma")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--password-stdin", action="store_true", help="lê a senha da entrada padrão")
    p.set_defaults(func=create_admin)
    p = sub.add_parser("purge", help="aplica a política de retenção")
    p.add_argument("--audit-retention-days", type=int, default=365)
    p.set_defaults(func=purge)
    p = sub.add_parser("import-legacy", help="importa um mostra.db antigo para um novo evento")
    p.add_argument("source", help="caminho do mostra.db (aberto somente para leitura)")
    p.add_argument("--slug", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--timezone", default="America/Sao_Paulo")
    p.add_argument("--status", default="draft", choices=["draft", "open", "closed"])
    p.add_argument("--backup-dir", help="copia o arquivo de origem para esta pasta antes de importar")
    p.add_argument("--dry-run", action="store_true", help="executa e reconcilia, depois desfaz tudo")
    p.set_defaults(func=import_legacy_cmd)
    p = sub.add_parser("seed-demo", help="(desenvolvimento) carrega um cenário de demonstração")
    p.add_argument("scenario")
    p.add_argument("--slug")
    p.set_defaults(func=seed_demo)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
