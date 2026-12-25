"""A job that comes due while the event loop is busy must still run, not be skipped (25 Dec 2026: a 3 second stall at
midnight cost the booster bonus and the winter rank colours)."""
import ast
import asyncio
import os
import time
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler

MAIN = os.path.join(os.path.dirname(__file__), "..", "main.py")


def _job_defaults():
    # read from the source, since importing main starts building the whole bot
    for node in ast.walk(ast.parse(open(MAIN, encoding="utf-8").read())):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "AsyncIOScheduler":
            return {k.arg: ast.literal_eval(k.value) for k in node.keywords}.get("job_defaults", {})
    raise AssertionError("main.py no longer builds an AsyncIOScheduler")


def _runs_after_stall(defaults):
    async def go():
        ran = []

        async def job():
            ran.append(1)

        scheduler = AsyncIOScheduler(job_defaults=defaults)
        scheduler.start()
        scheduler.add_job(job, "date", run_date=datetime.now(timezone.utc) + timedelta(seconds=0.2))
        await asyncio.sleep(0)
        time.sleep(1.6)  # the loop is stuck past the job's time
        await asyncio.sleep(0.3)
        scheduler.shutdown(wait=False)
        return len(ran)

    return asyncio.run(go())


def test_a_late_job_still_runs_with_the_bots_settings():
    assert _runs_after_stall(_job_defaults()) == 1


def test_the_library_default_would_skip_it():
    assert _runs_after_stall({}) == 0
