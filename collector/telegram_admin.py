#!/usr/bin/env python3
"""채널 관리용 도구: 봇이 올린 글을 번호로 지운다.

    TELEGRAM_BOT_TOKEN=... python3 collector/telegram_admin.py delete 2,3,4,5,6

글 번호는 채널 글 링크의 마지막 숫자다 (t.me/ssagaesa/7 → 7).
지운 글은 모든 구독자에게서 사라지고 되돌릴 수 없다.
"""
from __future__ import annotations

import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import telegram_post  # noqa: E402


def delete(ids, opener=None, sleep=time.sleep, log=print) -> int:
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    channel = (os.environ.get("TELEGRAM_CHANNEL") or "").strip() or "@ssagaesa"
    if not token:
        log("telegram: TELEGRAM_BOT_TOKEN not set, nothing deleted")
        return 2
    failed = 0
    for message_id in ids:
        args = (token, "deleteMessage", {"chat_id": channel, "message_id": message_id})
        result = telegram_post._call(*args, opener) if opener else telegram_post._call(*args)
        if result.get("ok"):
            log(f"telegram: deleted post {message_id}")
        else:
            failed += 1
            log(f"telegram: could not delete post {message_id}: {result.get('description', 'unknown error')}")
        sleep(0.5)
    return 1 if failed else 0


def parse_ids(text: str):
    ids = [int(part) for part in re.split(r"[\s,]+", str(text or "").strip()) if part.isdigit()]
    return [i for i in dict.fromkeys(ids) if i > 1]  # post 1 is the "Channel created" notice


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] != "delete":
        sys.exit(__doc__)
    wanted = parse_ids(" ".join(sys.argv[2:]))
    if not wanted or len(wanted) > 100:
        sys.exit("give 1 to 100 post numbers, e.g. delete 2,3,4")
    sys.exit(delete(wanted))
