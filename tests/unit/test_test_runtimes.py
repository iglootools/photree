"""Tests for what decides which tests run where (docs/test-runtimes.md)."""

from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests._runtime import Capability
from tests._runtime.capabilities import PROVIDES, runs_nowhere, why_skipped
from tests._runtime.detection import (
    RuntimeKind,
    UnknownRuntimeError,
    detect_runtime,
    why_not_here,
)
from tests._runtime.not_run import LACKING, count_lacking, format_not_run

_WORKFLOWS = Path(__file__).parents[2] / ".github" / "workflows"
_DRIVE = RuntimeKind.WSL2_WINDOWS_DRIVE


class TestDetectRuntime:
    @pytest.mark.parametrize(
        ("system", "kernel", "expected"),
        [
            ("darwin", "27.3.0", RuntimeKind.MACOS),
            ("linux", "6.17.0-1010-azure", RuntimeKind.LINUX),
            ("linux", "6.6.87.2-microsoft-standard-WSL2", RuntimeKind.WSL2),
        ],
    )
    def test_follows_the_system_and_its_kernel(
        self,
        system: str,
        kernel: str,
        expected: RuntimeKind,
    ) -> None:
        assert detect_runtime(system, kernel) == expected

    def test_another_system_is_an_error(self) -> None:
        with pytest.raises(UnknownRuntimeError, match="win32"):
            detect_runtime("win32", "11")


class TestWhyNotHere:
    def test_a_runtime_runs_on_its_system_only(self) -> None:
        linux, macos = RuntimeKind.LINUX, RuntimeKind.MACOS

        assert why_not_here(linux, here=linux, base_dir=None) is None
        reason = why_not_here(macos, here=linux, base_dir=None)
        assert reason == "macos cannot run here: this is linux"

    @pytest.mark.parametrize("base_dir", [None, "/home/tester/run"])
    def test_the_windows_drive_needs_a_directory_on_it(
        self,
        base_dir: str | None,
    ) -> None:
        reason = why_not_here(_DRIVE, here=RuntimeKind.WSL2, base_dir=base_dir)

        assert reason == "wsl2-windows-drive needs --basetemp=/mnt/c/<directory>"

    def test_the_windows_drive_runs_in_wsl2(self) -> None:
        drive, run = _DRIVE, "/mnt/c/run"

        assert why_not_here(drive, here=RuntimeKind.WSL2, base_dir=run) is None
        assert why_not_here(drive, here=RuntimeKind.LINUX, base_dir=run) is not None


class TestScope:
    def test_every_runtime_says_what_it_provides(self) -> None:
        assert set(PROVIDES) == set(RuntimeKind)

    def test_a_test_is_skipped_with_what_the_runtime_lacks(self) -> None:
        needs = frozenset({Capability.EXIFTOOL, Capability.SIPS})

        linux = why_skipped(needs, RuntimeKind.LINUX)
        assert linux == "linux does not provide: macOS's sips"
        assert why_skipped(needs, RuntimeKind.MACOS) is None

    def test_needs_that_no_runtime_provides_together_run_nowhere(self) -> None:
        exiftool, sips = Capability.EXIFTOOL, Capability.SIPS
        provides = {
            RuntimeKind.LINUX: frozenset({exiftool}),
            RuntimeKind.MACOS: frozenset({sips}),
        }

        assert runs_nowhere(frozenset({exiftool, sips}), provides)
        assert not runs_nowhere(frozenset({sips}), provides)
        assert not runs_nowhere(frozenset(), provides)


class TestNotRun:
    def test_it_says_what_was_lacking_and_which_runtime_has_it(self) -> None:
        lacking = Counter({Capability.SIPS: 7, Capability.RENAMING_CURRENT_DIR: 1})

        assert format_not_run(lacking, _DRIVE) == [
            "wsl2-windows-drive did not run every test:",
            "  7 tests need macOS's sips",
            "  1 test needs a filesystem that can rename the current directory",
            "They run on: macos",
        ]

    def test_it_says_nothing_when_every_test_ran(self) -> None:
        assert format_not_run(Counter(), RuntimeKind.MACOS) == []

    def test_only_the_properties_about_capabilities_count(self) -> None:
        properties = [
            (LACKING, Capability.SIPS.value),
            ("other", "macOS's sips"),
            (LACKING, Capability.SIPS.value),
        ]

        assert count_lacking(properties) == {Capability.SIPS: 2}


class TestWorkflows:
    """Each runtime has a workflow, without which its tests would run nowhere."""

    def test_linux_runs_on_pull_requests(self) -> None:
        job = _read_workflow("preflight")["jobs"]["preflight"]

        assert job["runs-on"] == "ubuntu-latest"
        assert _runs(job, "iglootools repo checks preflight")

    def test_macos_runs_every_week(self) -> None:
        workflow = _read_workflow("test-macos")
        job = workflow["jobs"]["test"]

        assert job["runs-on"] == "macos-latest"
        assert _runs(job, "iglootools repo checks test")
        assert workflow["env"]["PYTEST_ADDOPTS"] == "--weekly"

    def test_wsl2_runs_every_week_on_a_windows_drive_too(self) -> None:
        workflow = _read_workflow("test-wsl2")
        job = workflow["jobs"]["test-wsl2"]

        assert _runs(job, "iglootools repo checks test")
        assert _runs(job, f"--test-runtime {_DRIVE} --basetemp=/mnt/c/")
        assert workflow["env"]["PYTEST_ADDOPTS"] == "--weekly"
        assert "PYTEST_ADDOPTS" in workflow["env"]["WSLENV"].split(":")


def _read_workflow(name: str) -> dict[str, Any]:
    return yaml.safe_load((_WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8"))


def _runs(job: dict[str, Any], command: str) -> bool:
    return any(command in step.get("run", "") for step in job["steps"])
