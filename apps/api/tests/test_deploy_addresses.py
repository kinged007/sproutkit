"""The web image and the Helm chart must point at services that exist."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

INFRA = Path(__file__).resolve().parents[3] / "infra"
CHART = INFRA / "helm/sproutkit"

needs_helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")


# The chart does not render two API pods without a shared store.
SHARED_STORAGE = ("--set", "storage.driver=s3,storage.s3.bucket=files")


def _render(*args: str, storage=SHARED_STORAGE) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["helm", "template", "myapp", str(CHART), *storage, *args], capture_output=True, text=True
    )


def _resources(*args: str, storage=SHARED_STORAGE) -> dict[tuple[str, str], dict]:
    result = _render(*args, storage=storage)
    assert result.returncode == 0, result.stderr
    documents = [d for d in yaml.safe_load_all(result.stdout) if d]
    return {(d["kind"], d["metadata"]["name"]): d for d in documents}


def test_web_image_fills_in_the_api_address():
    conf = (INFRA / "docker/nginx.conf").read_text()
    dockerfile = (INFRA / "docker/Dockerfile.web").read_text()
    assert set(re.findall(r"proxy_pass\s+([^;]+);", conf)) == {"http://$API_UPSTREAM"}
    # Compose names its service `api`; the template directory is what the nginx
    # image's entrypoint reads.
    assert re.search(r"^ENV API_UPSTREAM=api:8000\b", dockerfile, re.MULTILINE)
    assert "infra/docker/nginx.conf /etc/nginx/templates/default.conf.template" in dockerfile


@needs_helm
def test_chart_defaults_point_at_its_own_services():
    resources = _resources()
    services = {name for kind, name in resources if kind == "Service"}
    secret = resources["Secret", "myapp-sproutkit-secrets"]["stringData"]
    web = resources["Deployment", "myapp-sproutkit-web"]["spec"]["template"]["spec"]
    env = {e["name"]: e["value"] for e in web["containers"][0]["env"]}

    hosts = {
        re.search(r"@([^:/]+):5432/", secret["DATABASE_URL"]).group(1),
        re.search(r"//([^:/]+):4222$", secret["NATS_URL"]).group(1),
        env["API_UPSTREAM"].removesuffix(":80"),
    }
    assert len(hosts) == 3
    assert hosts <= services


@needs_helm
def test_chart_keeps_configured_addresses():
    secret = _resources("--set", "databaseUrl=postgresql+asyncpg://db/x,natsUrl=nats://n:1")[
        "Secret", "myapp-sproutkit-secrets"
    ]["stringData"]
    assert secret["DATABASE_URL"] == "postgresql+asyncpg://db/x"
    assert secret["NATS_URL"] == "nats://n:1"


@needs_helm
@pytest.mark.parametrize(
    ("disabled", "missing"), [("postgres", "databaseUrl"), ("nats", "natsUrl")]
)
def test_chart_asks_for_an_address_it_cannot_know(disabled, missing):
    result = _render("--set", f"{disabled}.enabled=false")
    assert result.returncode != 0
    assert f"set {missing}" in result.stderr


@needs_helm
@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--set", "storage.driver=local"),
        ("--set", "storage.driver=memory"),
        # The chart cannot tell which driver an existing secret selects.
        ("--set", "existingSecret=mine"),
    ],
)
def test_chart_refuses_uploads_that_the_api_pods_do_not_share(args):
    result = _render(*args, storage=())
    assert result.returncode != 0
    assert "storage.driver" in result.stderr


def _api_pod(resources) -> tuple[dict, dict]:
    pod = resources["Deployment", "myapp-sproutkit-api"]["spec"]["template"]["spec"]
    return pod, {e["name"]: e["value"] for e in pod["containers"][0]["env"]}


@needs_helm
def test_chart_passes_s3_storage_to_the_api():
    resources = _resources()
    _, env = _api_pod(resources)
    assert env["STORAGE_DRIVER"] == "s3"
    assert resources["Secret", "myapp-sproutkit-secrets"]["stringData"]["STORAGE_S3_BUCKET"] == (
        "files"
    )


@needs_helm
def test_chart_mounts_a_shared_claim_for_local_storage():
    pod, env = _api_pod(_resources("--set", "storage.existingClaim=uploads", storage=()))
    assert "STORAGE_DRIVER" not in env  # the API default is local
    assert pod["volumes"][0]["persistentVolumeClaim"] == {"claimName": "uploads"}
    assert pod["containers"][0]["volumeMounts"][0]["mountPath"] == env["STORAGE_DIR"]


@needs_helm
def test_chart_allows_a_single_api_pod_without_shared_storage():
    pod, _ = _api_pod(_resources("--set", "api.replicas=1", storage=()))
    assert "volumes" not in pod


@needs_helm
def test_chart_leaves_the_driver_to_the_existing_secret():
    args = ("--set", "existingSecret=mine,api.replicas=1")
    _, env = _api_pod(_resources(*args, storage=()))
    assert "STORAGE_DRIVER" not in env


@needs_helm
def test_chart_renders_without_storage_values():
    """`helm upgrade --reuse-values` from an older chart has none."""
    pod, env = _api_pod(_resources("--set", "storage=null,api.replicas=1", storage=()))
    assert "STORAGE_DRIVER" not in env and "volumes" not in pod
    result = _render("--set", "storage=null", storage=())
    assert "set storage.driver=s3" in result.stderr
    assert _render("--set", "storage.s3=null", storage=()).returncode != 0
    result = _render("--set", "storage.driver=s3,storage.s3=null", storage=())
    assert "set storage.s3.bucket" in result.stderr
