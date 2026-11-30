"""Tests for the robust project-root locator."""

from pathlib import Path

from travel_agent import paths


def test_project_root_contains_pyproject() -> None:
    root = paths.project_root()

    assert (root / "pyproject.toml").is_file()
    assert (root / "src" / "travel_agent").is_dir()


def test_project_root_env_override(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(paths.PROJECT_ROOT_ENV, str(tmp_path))

    assert paths.project_root() == tmp_path.resolve()
