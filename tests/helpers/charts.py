"""Copies of the charts for the tests."""

import shutil
import subprocess
from pathlib import Path

import yaml

UPDATE_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "update-chart-dependencies.sh"


def committed_dependencies(chart: Path) -> set[str]:
    """The dependencies whose files are in `charts/` of this repository: they name no Helm repository."""
    dependencies = yaml.safe_load((chart / "Chart.yaml").read_text()).get("dependencies") or []
    return {dependency["name"] for dependency in dependencies if not dependency.get("repository")}


def copy_chart(source: Path, target: Path) -> Path:
    """Copy a chart without the dependencies that Helm downloads, and keep the ones that are committed here."""
    committed = committed_dependencies(source)

    def ignore(directory: str, names: list[str]) -> set[str]:
        if Path(directory) == source:
            return {"Chart.lock"} & set(names) if committed else {"Chart.lock", "charts"} & set(names)
        if Path(directory) == source / "charts":
            return set(names) - committed
        if Path(directory).parent == source / "charts":
            return {"charts"} & set(names)
        return set()

    shutil.copytree(source, target, ignore=ignore)
    return target


def update_dependencies(chart: Path) -> None:
    """Download the dependencies of a chart, and those of the charts that are committed in its `charts/` directory."""
    subprocess.run([str(UPDATE_SCRIPT), str(chart)], check=True)
