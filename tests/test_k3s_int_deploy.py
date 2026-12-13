import base64
from pathlib import Path

import pytest

from scripts.k3s_int_deploy import (
    DeployError,
    check_credentials,
    check_route,
    credentials,
    overlay,
    route,
    validate_host,
)

HOST = "portal-int.home.arpa"


def test_only_local_dns_names():
    assert validate_host(HOST) == HOST
    for name in ("portal.example.com", "192.168.1.200", "foo.test/path", "https://foo.test", ".test", "-a.test"):
        with pytest.raises(DeployError):
            validate_host(name)


def test_generate_once_and_keep_existing_passwords(tmp_path):
    path = tmp_path / "int.env"
    first = credentials(path, existing=False)
    assert len(first["REDMINE_API_KEY"]) == 40
    assert path.stat().st_mode & 0o777 == 0o600
    assert credentials(path, existing=True) == first
    assert "INITIAL_REDMINE_ADMIN_PASSWORD" in first


def test_existing_storage_cannot_invent_credentials(tmp_path):
    with pytest.raises(DeployError):
        credentials(tmp_path / "int.env", existing=True)


def test_reject_unsafe_and_64_character_key(tmp_path):
    p = tmp_path / "int.env"
    data = credentials(p, existing=False)
    p.write_text(p.read_text().replace(data["REDMINE_API_KEY"], "a" * 64))
    with pytest.raises(DeployError, match="40"):
        credentials(p, existing=True)
    p.chmod(0o644)
    with pytest.raises(DeployError, match="permissions"):
        credentials(p, existing=True)


def test_secret_mismatch_stops():
    d = {"REDMINE_API_KEY": "a", "POSTGRES_PASSWORD": "b", "INITIAL_REDMINE_ADMIN_PASSWORD": "c"}
    live = {"data": {key: base64.b64encode(value.encode()).decode() for key, value in d.items() if not key.startswith("INITIAL")}}
    check_credentials(d, live)
    live["data"]["POSTGRES_PASSWORD"] = "Yw=="
    with pytest.raises(DeployError, match="POSTGRES_PASSWORD"):
        check_credentials(d, live)


def test_adopt_only_exact_route():
    expected = route(HOST)
    previous = {**expected, "metadata": {**expected["metadata"], "resourceVersion": "100"}}
    check_route(previous, expected)
    previous["spec"] = {**expected["spec"], "tls": [{"hosts": [HOST]}]}
    with pytest.raises(DeployError):
        check_route(previous, expected)


def test_overlay_has_no_ingress_and_keeps_active_slot():
    out = overlay({"blueGreen": {"activeSlot": "green"}, "persistence": {"postgresSize": "9Gi"}}, "a"*40)
    for key in ("ingress", "backendIngress", "redmineIngress"):
        assert out[key]["enabled"] is False
    assert out["blueGreen"]["activeSlot"] == "green"
    assert out["persistence"]["postgresSize"] == "9Gi"
    assert out["images"]["backend"]["tag"] == "a"*40
    assert out["blueGreen"]["slots"]["blue"]["backendTag"] == "a"*40
    assert out["app"]["sessionCookieSecure"] is False


@pytest.mark.parametrize("mode", ["fresh", "existing", "plan", "helm-failure"])
def test_deploy_order_and_stop(monkeypatch, tmp_path, mode):
    import json
    from types import SimpleNamespace

    from scripts import k3s_int_deploy as m

    calls = []
    args = SimpleNamespace(host=HOST, env_file=tmp_path / "int.env", plan=mode == "plan")
    existing = mode == "existing"
    data = credentials(args.env_file, False) if existing else {}
    expected = route(HOST)
    payloads = {
        ("get", "ingress", "-A", "-o", "json"): {"items": [expected] if existing else []},
        ("get", "ingressclass", "traefik", "-o", "json"): {"spec": {"controller": "traefik.io/ingress-controller"}},
        ("-n", "kube-system", "get", "svc", "traefik", "-o", "json"): {
            "spec": {"ports": [{"name": "web", "port": 80}]},
            "status": {"loadBalancer": {"ingress": [{"ip": "192.168.0.2"}]}}},
        ("-n", m.NS, "get", "pvc", "-o", "json"): {"items": [{"metadata": {"name": "data-postgres-0"}}]},
        ("-n", m.NS, "get", "secret", m.SECRET, "-o", "json"): {
            "data": {k: base64.b64encode(v.encode()).decode() for k, v in data.items()}},
        ("-n", m.NS, "get", "ingress", "portal-int-lan", "-o", "json"): expected,
    }

    def kube(*cmd, input_data=None):
        if cmd[0] == "create":
            assert json.loads(input_data) == expected
            calls.append("route")
            return b""
        if cmd in payloads:
            return json.dumps(payloads[cmd]).encode()
        if cmd[:2] == ("get", "namespace"):
            return m.NS.encode() if existing else b""
        if cmd[2] == "get" and cmd[3] == "deployment":
            return b""
        pytest.fail(f"unexpected kube: {cmd!r}")

    def fake_run(cmd, **kw):
        if cmd[:2] == ["helm", "list"]:
            return json.dumps([{"name": m.NS, "namespace": m.NS, "status": "deployed"}] if existing else []).encode()
        if cmd[:2] == ["helm", "-n"]:
            return b'{"blueGreen":{"activeSlot":"green"}}'
        if cmd[:2] == ["git", "rev-parse"]:
            return b"a" * 40
        if cmd[:2] == ["git", "status"]:
            return b""
        if cmd[:3] == ["helmfile", "-e", "int"]:
            calls.append(cmd[3])
            password = kw["env"]["PORTAL_K3S_ADMIN_PASSWORD"]
            assert password.startswith("Aa1!") and len(kw["env"]["REDMINE_API_KEY"]) == 40
            if cmd[3] == "sync" and mode == "helm-failure":
                raise DeployError("failed bootstrap")
            return b"\n".join(f"image: localhost/support-ticket-portal/{i}:{'a'*40}".encode() for i in m.IMAGES)
        pytest.fail(f"unexpected command: {cmd!r}")

    monkeypatch.setattr(m, "local_kubeconfig", lambda work: ({}, [], kube, "amd64"))
    monkeypatch.setattr(m, "build_and_import", lambda *a: calls.append("build"))
    monkeypatch.setattr(m, "smoke", lambda *a: calls.append("smoke"))
    monkeypatch.setattr(m, "run", fake_run)
    if mode == "helm-failure":
        with pytest.raises(DeployError):
            m.deploy(args, tmp_path)
        assert calls == ["template", "build", "sync"]
    else:
        m.deploy(args, tmp_path)
        if mode == "plan":
            assert calls == ["template"]
            assert not args.env_file.exists()
        else:
            tail = ["smoke"] if existing else ["route", "smoke"]
            assert calls == ["template", "build", "sync", *tail]
