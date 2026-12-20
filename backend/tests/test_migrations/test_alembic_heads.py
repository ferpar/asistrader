"""The migration history has one head, so `alembic upgrade head` (the
backend's start command) applies everything: AsisTrader's revisions and
procrastinate's bundled branch, merged by 039 (ADR 0008).

Fails after a procrastinate upgrade that ships new revisions: add a merge
revision down from the current head and procrastinate's new one."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[2]


def test_one_head_merging_procrastinates_branch() -> None:
    config = Config(str(BACKEND / "alembic.ini"))
    # alembic.ini's script_location is relative to backend/, where it's run.
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    script = ScriptDirectory.from_config(config)

    heads = script.get_heads()
    assert len(heads) == 1, f"several heads {heads}: add a merge revision"
    ancestors = {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert "procrastinate_0000" in ancestors
    assert "001" in ancestors
