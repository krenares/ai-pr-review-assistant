"""Operator commands for the authentication cutover and admin-issued password resets.

Usage (from backend/, with the API stopped for bootstrap):
  python -m auth_cli status
  python -m auth_cli bootstrap-admin --expect-reviews 15 --expect-static-runs 5
  python -m auth_cli issue-reset --email person@example.com

Passwords are read interactively with hidden input and are never accepted as
arguments, environment variables or piped input. Output contains counts only,
except `issue-reset`, which prints its single-use reset link once by design.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from getpass import getpass
import sys

from auth_service import AuthError, AuthService, TRANSFER_REVISION
from database import DatabaseError


def prompt_password(read: Callable[[str], str] = getpass) -> str:
    first = read('Administrator password (hidden, 12–128 characters): ')
    if read('Confirm password: ') != first:
        raise AuthError(422, 'Passwords did not match. Nothing was changed.')
    return first


def main(argv: list[str] | None = None, *, service: AuthService | None = None,
         ask: Callable[[str], str] = input, read_secret: Callable[[str], str] = getpass,
         interactive: Callable[[], bool] = lambda: sys.stdin.isatty(), out=print) -> int:
    parser = argparse.ArgumentParser(prog='python -m auth_cli', description='Authentication cutover commands.')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status', help='Show schema revision and ownership counts.')
    bootstrap = commands.add_parser('bootstrap-admin', help='Create the first administrator and transfer unowned history.')
    bootstrap.add_argument('--expect-reviews', type=int, required=True)
    bootstrap.add_argument('--expect-static-runs', type=int, required=True)
    reset = commands.add_parser('issue-reset', help='Issue a single-use 30-minute password reset link.')
    reset.add_argument('--email', required=True)
    args = parser.parse_args(argv)
    service = service or AuthService()
    try:
        if args.command == 'status':
            for key, value in service.status_report().items():
                out(f'{key}: {value}')
            return 0
        if not interactive():
            out('This command must be run in an interactive terminal. Nothing was changed.')
            return 2
        if args.command == 'bootstrap-admin':
            out(f'This creates the first administrator and assigns {args.expect_reviews} reviews and '
                f'{args.expect_static_runs} static runs to it, at schema revision {TRANSFER_REVISION}.')
            email = ask('Administrator email: ')
            name = ask('Display name: ')
            password = prompt_password(read_secret)
            if ask('Type TRANSFER to continue: ').strip() != 'TRANSFER':
                out('Cancelled. Nothing was changed.')
                return 1
            result = service.bootstrap_admin(email, name, password, expect_reviews=args.expect_reviews,
                                             expect_static_runs=args.expect_static_runs)
            out(f'Administrator created. Transferred {result.reviews} reviews and {result.static_runs} static runs.')
            out('Next: apply migration 0006_require_ownership, then verify with `python -m auth_cli status`.')
            return 0
        issued = service.issue_reset_for_email(args.email)
        out('Single-use reset link (expires in 30 minutes; share only with the account owner):')
        out(f'/reset-password#token={issued.token}')
        return 0
    except AuthError as error:
        out(error.message)
        return 1
    except DatabaseError as error:
        out(str(error))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
