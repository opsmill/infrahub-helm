"""Exercise Enterprise chart installs and upgrades in a vcluster."""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.conftest import portforward_service
from tests.helpers.utils import (
    check_infrahub_healthy,
    seed_infrahub_data,
    verify_infrahub_data,
)

pytestmark = [pytest.mark.e2e, pytest.mark.k8s, pytest.mark.enterprise]


def test_upgrade_does_not_reuse_neo4j_consent(
    vcluster: dict, staged_charts: dict[str, Path], tmp_path: Path
) -> None:
    """Helm must reject an old chart default even with a valid Infrahub choice."""
    # Store a 1.12 release with the former chart default and no user overrides.
    # No templates are needed to exercise Helm's own --reuse-values merge.
    (tmp_path / "Chart.yaml").write_text(
        'apiVersion: v2\nname: infrahub-enterprise\nversion: 4.26.1\nappVersion: "1.12.1"\n'
    )
    (tmp_path / "values.yaml").write_text(
        'infrahub:\n  neo4j:\n    neo4j:\n      edition: enterprise\n      acceptLicenseAgreement: "yes"\n'
    )
    helm = ["helm", "--kubeconfig", vcluster["kubeconfig_path"], "-n", "default"]
    release = "license-upgrade"
    subprocess.run([*helm, "install", release, str(tmp_path)], check=True)
    try:
        result = subprocess.run(
            [
                *helm,
                "upgrade",
                release,
                str(staged_charts["infrahub-enterprise"]),
                "--dry-run=client",
                "--reuse-values",
                "--set-string",
                "infrahub.licenseAgreement=eval",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode != 0
        assert "neo4jLicenseAgreement" in result.stderr, result.stderr
    finally:
        subprocess.run([*helm, "uninstall", release], check=True)


async def test_infrahub_enterprise_runs(infrahub_enterprise_k8s):
    """Infrahub Enterprise is reachable and a BuiltinTag round-trips via the SDK."""
    kubeconfig = infrahub_enterprise_k8s["kubeconfig_path"]
    namespace = infrahub_enterprise_k8s["namespace"]
    token = infrahub_enterprise_k8s["token"]

    async with portforward_service(
        kubeconfig, namespace, 8000,
        label_selector=infrahub_enterprise_k8s["server_label"],
        ready_path="/api/config",
    ) as url:
        health = await check_infrahub_healthy(url, token)
        assert "main" in health["branches"]

        seed = await seed_infrahub_data(url, token)
        await verify_infrahub_data(url, token, seed)
