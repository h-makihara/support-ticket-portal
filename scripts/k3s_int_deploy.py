"""Owner-run deployment to the local, single-node Linux k3s instance."""
import argparse
import base64
import copy
import fcntl
import ipaddress
import json
import os
import platform
import re
import secrets
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
NS = "support-ticket-portal-int"
SECRET = "support-ticket-portal-secrets"
KUBE = Path("/etc/rancher/k3s/k3s.yaml")
IMAGES = ("backend", "frontend")
KEYS = ("REDMINE_API_KEY", "REDMINE_SECRET_KEY_BASE", "POSTGRES_PASSWORD",
        "TEST_ADMIN_PASSWORD", "TEST_SUPPORT_PASSWORD", "TEST_SALES_PASSWORD")
ADMIN = "INITIAL_REDMINE_ADMIN_PASSWORD"


class DeployError(RuntimeError):
    pass


def validate_host(host):
    labels = host.split(".")
    if len(host) > 253 or not (host.endswith(".home.arpa") or host.endswith(".test")):
        raise DeployError("use a LAN name ending in .home.arpa or .test")
    if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p) for p in labels):
        raise DeployError("invalid LAN host")
    return host


def credentials(path, existing):
    if path.is_symlink():
        raise DeployError("refusing a symlink credentials file")
    if not path.exists():
        if existing:
            raise DeployError("existing int data requires the original credentials file")
        data = {key: secrets.token_hex(20 if key == KEYS[0] else 32) for key in KEYS}
        data[ADMIN] = "Aa1!" + secrets.token_hex(20)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.writelines(f"{k}={v}\n" for k, v in data.items())
    if not path.is_file() or path.stat().st_mode & 0o077:
        raise DeployError("credentials file must have private permissions (0600)")
    data = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"([A-Z_]+)=([A-Za-z0-9_!@%+=.,:-]+)", line)
        if not match or match[1] not in (*KEYS, ADMIN) or match[1] in data:
            raise DeployError("invalid or duplicate entry in credentials file")
        data[match[1]] = match[2]
    if any(k not in data or data[k].startswith("replace-with-") for k in KEYS):
        raise DeployError("missing or placeholder credentials")
    if not re.fullmatch(r"[a-f0-9]{40}", data[KEYS[0]]):
        raise DeployError("Redmine API key must be 40 lowercase hexadecimal characters")
    return data


def check_credentials(local, live):
    remote = live.get("data", {})
    for key, value in local.items():
        if key != ADMIN and remote.get(key) != base64.b64encode(value.encode()).decode():
            raise DeployError(f"live credentials mismatch: {key}")
    if remote.get(ADMIN) and remote[ADMIN] != base64.b64encode(local.get(ADMIN, "").encode()).decode():
        raise DeployError("live initial admin credential differs")


def route(host):
    return {"apiVersion": "networking.k8s.io/v1", "kind": "Ingress",
            "metadata": {"name": "portal-int-lan", "namespace": NS,
                         "annotations": {"traefik.ingress.kubernetes.io/router.entrypoints": "web"}},
            "spec": {"ingressClassName": "traefik", "rules": [
                {"host": host, "http": {"paths": [{"path": "/", "pathType": "Prefix",
                                                  "backend": {"service": {"name": "frontend",
                                                                           "port": {"number": 80}}}}]}}]}}


def check_route(live, expected):
    meta = live.get("metadata", {})
    annotations = {k: v for k, v in meta.get("annotations", {}).items()
                   if k != "kubectl.kubernetes.io/last-applied-configuration"}
    if (live.get("spec") != expected["spec"] or annotations != expected["metadata"]["annotations"]
            or meta.get("ownerReferences") or meta.get("deletionTimestamp")):
        raise DeployError("existing portal ingress differs; refusing to change it")


def select_route(ingresses, expected):
    desired_host = expected["spec"]["rules"][0]["host"]
    found = False
    for obj in ingresses:
        meta = obj["metadata"]
        if meta["namespace"] == NS and meta["name"] == expected["metadata"]["name"]:
            check_route(obj, expected)
            found = True
        elif meta["namespace"] == NS or any(
            x.get("host") == desired_host for x in obj["spec"].get("rules", [])
        ):
            raise DeployError("another ingress already uses this namespace or host")
    return found


def overlay(current, sha):
    values = copy.deepcopy(current)
    values.setdefault("traefik", {}).update(install=False, externalIngressClass="traefik")
    values.setdefault("app", {}).update(sessionCookieSecure=False)
    values["app"].setdefault("testUsers", {})["enabled"] = True
    images = values.setdefault("images", {})
    for image in IMAGES:
        images.setdefault(image, {}).update(
            repository=f"localhost/support-ticket-portal/{image}", tag=sha, pullPolicy="IfNotPresent")
    slots = values.setdefault("blueGreen", {}).setdefault("slots", {})
    for slot in ("blue", "green"):
        slots.setdefault(slot, {}).update(backendTag=sha, frontendTag=sha)
    for key in ("ingress", "backendIngress", "redmineIngress"):
        values.setdefault(key, {})["enabled"] = False
    values.pop("secrets", None)
    return values


def run(args, *, env=None, input_data=None, show=False, stage=None):
    try:
        p = subprocess.run(args, cwd=ROOT, env=env, input=input_data,
                           stdout=None if show else subprocess.PIPE,
                           stderr=None if show else subprocess.PIPE, check=False)
    except OSError as e:
        raise DeployError(f"{stage or args[0]} unavailable: {e.strerror}") from None
    if p.returncode:
        # Helm, kubectl and the bootstrap may handle credentials: never echo their output.
        raise DeployError(f"{stage or args[0]} failed (exit {p.returncode})")
    return p.stdout


def local_kubeconfig(work):
    if platform.system() != "Linux":
        raise DeployError("run on the Linux k3s server")
    sudo = []
    if os.geteuid() != 0:
        run(["sudo", "-v"], show=True, stage="sudo")
        sudo = ["sudo", "-n"]
    config = work / "kubeconfig"
    config.write_bytes(run([*sudo, "cat", str(KUBE)], stage="read local k3s kubeconfig"))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HELM_KUBE", "HELMFILE_"))}
    env.update(KUBECONFIG=str(config), HELM_DRIVER="secret")
    def kube(*args, input_data=None):
        return run(["k3s", "kubectl", *args], env=env, input_data=input_data, stage="kubectl " + args[0])
    cluster = json.loads(kube("config", "view", "--minify", "-o", "json"))["clusters"][0]
    if urlparse(cluster["cluster"]["server"]).hostname not in {"127.0.0.1", "::1", "localhost"}:
        raise DeployError("local k3s kubeconfig must point to loopback")
    info = json.loads(kube("get", "nodes", "-o", "json"))["items"]
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
    if (not arch or len(info) != 1
            or info[0]["status"]["nodeInfo"]["architecture"] != arch
            or "+k3s" not in info[0]["status"]["nodeInfo"]["kubeletVersion"]):
        raise DeployError("expected one local k3s node matching the host architecture")
    return env, sudo, kube, arch


def build_and_import(work, sha, arch, sudo):
    ctr = [*sudo, "k3s", "ctr", "-n", "k8s.io", "images"]
    present = set(run([*ctr, "ls", "-q"]).decode().splitlines())
    required = {image: f"localhost/support-ticket-portal/{image}:{sha}" for image in IMAGES}
    missing = {image: tag for image, tag in required.items() if tag not in present}
    if not missing:
        return
    src = work / "src"
    src.mkdir()
    archive = work / "source.tar"
    with archive.open("wb") as f:
        subprocess.run(["git", "archive", sha], cwd=ROOT, stdout=f, check=True)
    run(["tar", "-xf", str(archive), "-C", str(src)])
    tags = []
    for image, tag in missing.items():
        context = src if image == "backend" else src / "frontend"
        run(["docker", "build", "--platform", f"linux/{arch}",
             "-f", str(src / image / "Dockerfile"), "-t", tag, str(context)], show=True)
        tags.append(tag)
    bundle = work / "images.tar"
    run(["docker", "image", "save", "-o", str(bundle), *tags])
    run([*ctr, "import", str(bundle)])
    if not set(required.values()).issubset(run([*ctr, "ls", "-q"]).decode().splitlines()):
        raise DeployError("one or more application images did not import")


def no_public_objects(manifest, sha):
    if re.search(rb"(?m)^kind: (Ingress\w*|DaemonSet)\s*$|^\s+type: (LoadBalancer|NodePort|ExternalName)\s*$|^\s+(externalIPs|hostPort|hostNetwork):", manifest):
        raise DeployError("unexpected exposure in Helmfile render")
    for image in IMAGES:
        if f"localhost/support-ticket-portal/{image}:{sha}".encode() not in manifest:
            raise DeployError("local image missing from Helmfile render")


def traefik_address(service):
    if not any(p.get("name") == "web" and p["port"] == 80 for p in service["spec"]["ports"]):
        raise DeployError("expected the existing k3s Traefik service with web/80")
    addresses = [a["ip"] for a in service.get("status", {}).get("loadBalancer", {}).get("ingress", [])
                 if a.get("ip")]
    private = [ip for ip in addresses if any(ipaddress.ip_address(ip) in ipaddress.ip_network(net)
               for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))]
    if len(set(private)) != 1 or set(private) != set(addresses):
        raise DeployError("expected one private IPv4 address for the k3s Traefik service")
    return private[0]


def smoke(host, ip):
    for _ in range(12):
        try:
            result = run(["curl", "--noproxy", "*", "--connect-timeout", "3", "--max-time", "5",
                          "--resolve", f"{host}:80:{ip}", "-fsS", f"http://{host}/"])
            if "<title>社内問い合わせチケット管理システム</title>".encode() in result:
                return
        except DeployError:
            pass
        time.sleep(2)
    raise DeployError("int was applied, but HTTP smoke did not return HTML through Traefik")


def deploy(args, work):
    sha = run(["git", "rev-parse", "HEAD"]).decode().strip()
    if not re.fullmatch(r"[a-f0-9]{40}", sha) or run(["git", "status", "--porcelain", "--untracked-files=no"]).strip():
        raise DeployError("deploy from a clean, committed checkout")
    env, sudo, kube, arch = local_kubeconfig(work)
    expected = route(args.host)
    found_route = select_route(json.loads(kube("get", "ingress", "-A", "-o", "json"))["items"], expected)
    ingress_class = json.loads(kube("get", "ingressclass", "traefik", "-o", "json"))
    if ingress_class["spec"]["controller"] != "traefik.io/ingress-controller":
        raise DeployError("unexpected Traefik ingress class")
    ip = traefik_address(json.loads(kube("-n", "kube-system", "get", "svc", "traefik", "-o", "json")))
    releases = json.loads(run(["helm", "list", "-A", "--deployed", "--failed", "--pending", "--uninstalled",
                               "--uninstalling", "--filter", "^" + NS + "(-traefik)?$", "-o", "json"], env=env))
    if any(x["name"] != NS or x["namespace"] != NS or x["status"] != "deployed" for x in releases):
        raise DeployError("conflicting or incomplete Helm release")
    ns_exists = bool(kube("get", "namespace", NS, "--ignore-not-found", "-o", "name").strip())
    volumes = {}
    if ns_exists:
        existing_apps = kube("-n", NS, "get", "deployment", "backend", "frontend",
                             "--ignore-not-found", "-o", "name")
        if existing_apps:
            raise DeployError("legacy single-slot release requires the documented migration")
        volumes = json.loads(kube("-n", NS, "get", "pvc", "-o", "json"))["items"]
        if not releases:
            if kube("-n", NS, "get", "deployment,statefulset", "-o", "name").strip():
                raise DeployError("unmanaged workload in the target namespace")
            if any(v["metadata"]["name"] != "data-postgres-0" for v in volumes):
                raise DeployError("unexpected retained PVC in the target namespace")
    if found_route and not releases:
        raise DeployError("route exists without a deployed int release")
    if args.plan and not (args.env_file.exists() or args.env_file.is_symlink() or releases or volumes):
        data = {key: "0" * (40 if key == KEYS[0] else 64) for key in KEYS}
        data[ADMIN] = "Aa1!preview-only"
    else:
        data = credentials(args.env_file, existing=bool(releases or volumes))
    if releases:
        live = json.loads(kube("-n", NS, "get", "secret", SECRET, "-o", "json"))
        check_credentials(data, live)
    # A retained database may belong to an earlier attempt; never recreate its credentials.
    initial = data.get(ADMIN, "")
    if not releases and not initial:
        raise DeployError("first install requires INITIAL_REDMINE_ADMIN_PASSWORD in the local credentials file")
    cur = json.loads(run(["helm", "-n", NS, "get", "values", NS, "-o", "json"], env=env)) if releases else {}
    values_file = work / "values.json"
    values_file.write_text(json.dumps(overlay(cur or {}, sha)))
    helm_env = {**env, **{k: data[k] for k in KEYS}, "PORTAL_NAMESPACE": NS,
                "PORTAL_K3S_INT_VALUES": str(values_file), "PORTAL_K3S_ADMIN_PASSWORD": initial,
                "PORTAL_TRACKER_MIGRATION": "false", "PORTAL_BLUE_GREEN_PHASE": "active"}
    manifest = run(["helmfile", "-e", "int", "template"], env=helm_env, stage="Helmfile render")
    no_public_objects(manifest, sha)
    print(f"Verified plan: {NS}, HTTP {args.host}, commit {sha[:12]}", flush=True)
    if args.plan:
        return
    build_and_import(work, sha, arch, sudo)
    print("Applying int with Helmfile...", flush=True)
    run(["helmfile", "-e", "int", "sync"], env=helm_env, stage="Helmfile int sync (inspect redmine-bootstrap Job if it failed)")
    if not found_route:
        kube("create", "-f", "-", input_data=json.dumps(expected).encode())
    else:
        check_route(json.loads(kube("-n", NS, "get", "ingress", "portal-int-lan", "-o", "json")), expected)
    smoke(args.host, ip)
    print(f"INT_DEPLOYED http://{args.host}/ (set LAN DNS/hosts on clients; disposable accounts only)")
    print(f"Credentials retained at {args.env_file}; values are not printed.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host", required=True, type=validate_host)
    p.add_argument("--env-file", type=Path, default=ROOT / "deploy/env/int.env",
                   help="private int.env; use the original file for existing data")
    p.add_argument("--plan", action="store_true", help="preflight and render only; no new credentials, build or apply")
    os.umask(0o077)
    try:
        args = p.parse_args()
        args.env_file = args.env_file.absolute()
        # Lock the canonical local cluster configuration for concurrent invocations,
        # without creating any file in /etc. The lease is scoped to this user.
        lock_dir = Path.home() / ".local/state/support-ticket-portal"
        lock_dir.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_dir / "k3s-int.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as lock, tempfile.TemporaryDirectory(prefix="portal-k3s-int-") as work:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            deploy(args, Path(work))
    except (DeployError, OSError, ValueError, subprocess.SubprocessError, KeyError) as e:
        p.exit(1, f"STOP: {e}\n")


if __name__ == "__main__":
    main()
