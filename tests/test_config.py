from pathlib import Path

from understory.config import Settings, settings


def test_the_suite_does_not_read_the_developers_env_file(tmp_path, monkeypatch):
    """A key saved in .env once reached the tests, which would then have called a paid model."""
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=planted\nMODEL_FAST=planted\n")
    monkeypatch.chdir(tmp_path)
    assert Settings(_env_file=".env").models_enabled              # the file is readable from here
    assert not Settings().models_enabled and Settings().model_fast == "claude-haiku-5-5"
    assert not settings().models_enabled


def test_the_example_file_has_no_comment_behind_a_value():
    """Docker reads `KEY=   # note` as the value `# note`: the reviewer token was once a sentence from this file."""
    lines = [x for x in Path(".env.example").read_text().splitlines() if x and not x.startswith("#")]
    assert len(lines) > 20 and not [x for x in lines if "#" in x or " " in x]
