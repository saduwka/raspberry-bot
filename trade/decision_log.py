"""Журнал решений трейдера: JSONL по дням в logs/trade-decisions, хранится TRADE_LOG_DAYS дней."""
import json
import logging
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)
LOG_DIR = Path(os.getenv("TRADE_LOG_DIR", Path(__file__).resolve().parents[1] / "logs" / "trade-decisions"))
KEEP_DAYS = int(os.getenv("TRADE_LOG_DAYS", "35"))
_last_cleanup = None


def _cleanup(today):
    global _last_cleanup
    if _last_cleanup == today:
        return
    _last_cleanup = today
    border = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    for f in LOG_DIR.glob("*.jsonl"):
        if f.stem < border:
            f.unlink(missing_ok=True)


def log_event(event: str, pair: str | None = None, **data):
    """Никогда не бросает исключений — журнал не должен ломать торговлю."""
    try:
        now = datetime.now(timezone.utc)
        day = now.strftime("%Y-%m-%d")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        rec = {"ts": now.isoformat(timespec="seconds"), "event": event, "pair": pair, **data}
        with open(LOG_DIR / f"{day}.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        _cleanup(day)
    except Exception as e:
        logger.debug("decision log failed: %s", e)


def read_events(days: int = 7):
    border = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out = []
    for f in sorted(LOG_DIR.glob("*.jsonl")):
        if f.stem < border[:10]:
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("ts", "") >= border:
                out.append(r)
    return out


def summarize(days: int = 7) -> str:
    ev = read_events(days)
    if not ev:
        return f"За {days} дн. записей нет (журнал ведётся с момента обновления)."
    first = ev[0]["ts"][:16].replace("T", " ")
    evals = [e for e in ev if e["event"] == "eval"]
    by_pair = defaultdict(list)
    for e in evals:
        by_pair[e["pair"]].append(e)
    lines = [f"<b>Журнал трейдера за {days} дн.</b> (с {first} UTC)", ""]
    for pair, rows in sorted(by_pair.items()):
        n = len(rows)
        up = sum(1 for r in rows if r.get("htf") == "up")
        brk = sum(1 for r in rows if (r.get("snap") or {}).get("dist_to_breakout_pct") is not None
                  and r["snap"]["dist_to_breakout_pct"] <= 0)
        buy = sum(1 for r in rows if r.get("signal") == "BUY")
        short = sum(1 for r in rows if r.get("signal") == "SHORT")
        dists = [r["snap"]["dist_to_breakout_pct"] for r in rows
                 if (r.get("snap") or {}).get("dist_to_breakout_pct") is not None]
        p0 = (rows[0].get("snap") or {}).get("price")
        p1 = (rows[-1].get("snap") or {}).get("price")
        chg = f"{(p1 / p0 - 1) * 100:+.1f}%" if p0 and p1 else "—"
        reasons = Counter(x for r in rows for x in (r.get("failed") or []))
        top = ", ".join(f"{k} ({v})" for k, v in reasons.most_common(2)) or "—"
        lines.append(
            f"<b>{pair}</b> {chg}: свечей 1h {n}, тренд 4h ↑ {up} ч ({up * 100 // max(n, 1)}%), "
            f"пробоев {brk}, сигналов BUY {buy}, SHORT {short}"
            + (f", мин. до пробоя {min(dists):.2f}%" if dists else "")
            + f"\nМешало: {top}")
    cnt = Counter(e["event"] for e in ev)
    lines += ["", f"Входов {cnt.get('buy', 0)} лонг / {cnt.get('short', 0)} шорт, выходов {cnt.get('exit', 0)}, "
                  f"пропусков {cnt.get('skip', 0)}, вето модели {cnt.get('veto', 0)}, ошибок {cnt.get('error', 0)}"]
    return "\n".join(lines)
