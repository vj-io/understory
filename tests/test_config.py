from understory.config import Settings, settings


def test_the_suite_does_not_read_the_developers_env_file(tmp_path, monkeypatch):
    """A key saved in .env once reached the tests, which would then have called a paid model."""
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=planted\nMODEL_FAST=planted\n")
    monkeypatch.chdir(tmp_path)
    assert Settings(_env_file=".env").models_enabled              # the file is readable from here
    assert not Settings().models_enabled and Settings().model_fast == "claude-haiku-5-5"
    assert not settings().models_enabled
