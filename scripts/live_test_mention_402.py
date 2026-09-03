"""#402 live test -- post ONE comment with a real Unipile @mention.

ISOLATED and throwaway. It does NOT read or write the queue/Engagement Log,
does NOT touch the `mention_author_enabled` Config flag, and posts exactly one
comment to exactly one post you name. Its only job is the acceptance gate the
ticket requires: confirm a mention renders as a blue tag + fires a
notification, before anyone flips the flag on.

It reuses the SAME production code the pipeline will use --
`UnipileClient.resolve_post` / `.post_comment` and `poster._author_mention` --
so a green result here is evidence about the real path, not a parallel one.

Account: defaults to `Config.unipile_account_id` (Brent's testing account, the
identity the poster posts from today). It prints the id it will use and refuses
to post until you confirm, so a wrong/moved account can't post silently.

Inputs (env vars, or --flags):
  POST_URL       (required) the LinkedIn post to comment on. Use one of YOUR
                 OWN test posts, or a post you are content to comment on -- this
                 is a real public comment.
  MENTION_NAME   (required) the label the tag shows. The blue link comes from
                 the author's profile_id regardless; this is just the visible
                 text. Pass the author's real name so the test looks like prod.
  COMMENT_BODY   (optional) the comment text after the tag. Defaults to a short
                 neutral line clearly marked as a test.
  ACCOUNT_ID     (optional) override the account; defaults to the testing
                 account from Config.
  CONFIRM        set to "yes" to actually post. Without it the script does the
                 read-only resolve + prints exactly what it WOULD send, then
                 stops (a dry run).

Run in GitHub Actions (mention-test-402.yml) so UNIPILE_DSN / UNIPILE_API_KEY /
GOOGLE_SERVICE_ACCOUNT_JSON come from repo secrets, exactly like poster.yml.
"""
from __future__ import annotations

import argparse
import os
import sys

from src import config as config_mod
from src import unipile
from src.poster import _author_mention


def _arg(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--post-url", default=_arg("POST_URL"))
    ap.add_argument("--mention-name", default=_arg("MENTION_NAME"))
    ap.add_argument(
        "--comment-body",
        default=_arg(
            "COMMENT_BODY",
            "quick test of author tagging, please ignore.",
        ),
    )
    ap.add_argument("--account-id", default=_arg("ACCOUNT_ID"))
    ap.add_argument("--confirm", default=_arg("CONFIRM"))
    args = ap.parse_args()

    if not args.post_url:
        print("ERROR: POST_URL is required.", file=sys.stderr)
        return 2
    if not args.mention_name:
        print("ERROR: MENTION_NAME is required.", file=sys.stderr)
        return 2

    account_id = args.account_id.strip()
    if not account_id:
        cfg = config_mod.load()
        account_id = cfg.unipile_account_id
        print(f"[account] using Config.unipile_account_id = {account_id!r} "
              f"(the testing account the poster uses today)")
    else:
        print(f"[account] using ACCOUNT_ID override = {account_id!r}")

    client = unipile.UnipileClient(account_id)

    # Read-only resolve: same call the poster makes. Gives us social_id and the
    # author's provider_id straight off the post.
    social_id, count_before, author_provider_id = client.resolve_post(args.post_url)
    print(f"[resolve] social_id={social_id!r}  comment_counter={count_before}  "
          f"author_provider_id={author_provider_id!r}")

    mentions = _author_mention(args.mention_name, author_provider_id)
    if mentions is None:
        print("[abort] _author_mention returned None -- the author_provider_id "
              "is empty or not an individual (ACo/ADo). This post can't verify a "
              "mention. Pick a post whose author resolves to an ACo/ADo id.")
        return 1

    # Exactly what post_comment will assemble (it prepends {{0}} itself).
    preview_text = "{{0}} " + args.comment_body
    print(f"[payload] mentions={mentions}")
    print(f"[payload] text={preview_text!r}")

    if args.confirm.strip().lower() != "yes":
        print("[dry-run] CONFIRM != 'yes' -- nothing posted. Re-run with "
              "CONFIRM=yes to post this comment for real.")
        return 0

    comment_id = client.post_comment(social_id, args.comment_body, mentions=mentions)
    _, count_after, _ = client.resolve_post(args.post_url)
    print(f"[posted] comment_id={comment_id!r}  comment_counter {count_before} -> {count_after}")
    print("[verify] Open the post on LinkedIn and confirm: (1) the tag renders "
          "as a BLUE link to the author's profile, and (2) the author got a "
          "notification. Record the result on PR #403.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
