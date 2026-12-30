#!/usr/bin/env python3
"""
Validate server & client Modrinth mod lists against a target Minecraft version
and package the client Vanilla+ QoL modpack into:
  1. dist/mc1-vanilla-qol-<mc_version>.mrpack  (Modrinth App / Prism Launcher)
  2. dist/mc1-vanilla-qol-<mc_version>-mods.zip (SKlauncher / TLauncher / manual)
With --server-classpath it only downloads the jars that scripts/build-human-ai-mod.sh compiles against.

Uses only Python 3 standard library (no pip install needed in CI).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

MODRINTH_API = "https://api.modrinth.com/v2"
FABRIC_META_API = "https://meta.fabricmc.net/v2/versions/loader"
MOJANG_MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
USER_AGENT = "mc1-nguyenngocminh-dev/ci-builder (https://github.com/mrminht2000/minecraft-server)"


def http_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} for {url}: {body[:200]}") from exc


def http_download(url: str, expected_sha512: str | None = None, expected_sha1: str | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    if expected_sha512:
        actual = hashlib.sha512(data).hexdigest()
        if actual != expected_sha512:
            raise RuntimeError(
                f"SHA-512 mismatch for {url}: expected {expected_sha512}, got {actual}"
            )
    if expected_sha1 and hashlib.sha1(data).hexdigest() != expected_sha1:
        raise RuntimeError(f"SHA-1 mismatch for {url}: expected {expected_sha1}")
    return data


def parse_mod_list(path: Path) -> list[tuple[str, str | None]]:
    """Parse mods list lines: `slug` or `slug:version_id`."""
    entries: list[tuple[str, str | None]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" in line:
            slug, version_id = line.split(":", 1)
            entries.append((slug.strip(), version_id.strip()))
        else:
            entries.append((line, None))
    return entries


def get_latest_fabric_loader(mc_version: str) -> str:
    url = f"{FABRIC_META_API}/{urllib.parse.quote(mc_version)}"
    data = http_json(url)
    for item in data:
        if item.get("loader", {}).get("stable", False):
            return item["loader"]["version"]
    if data:
        return data[0]["loader"]["version"]
    raise RuntimeError(f"No Fabric loader found for Minecraft {mc_version}")


def candidate_game_versions(mc_version: str) -> list[str]:
    """
    Return exact version first, followed by minor-drop fallback (e.g. 26.4.1 -> 26.4)
    so mods targeting the minor branch still resolve cleanly when compatible.
    """
    parts = mc_version.split(".")
    versions = [mc_version]
    if len(parts) == 3:
        versions.append(".".join(parts[:2]))
    return versions


def resolve_mod_version(
    project_ref: str,
    pinned_version: str | None,
    mc_version: str,
    allow_alpha: bool = True,
) -> dict[str, Any]:
    if pinned_version:
        return http_json(f"{MODRINTH_API}/version/{urllib.parse.quote(pinned_version)}")

    allowed_types = ("release", "beta", "alpha") if allow_alpha else ("release", "beta")
    for gv in candidate_game_versions(mc_version):
        params = urllib.parse.urlencode(
            {
                "loaders": json.dumps(["fabric"]),
                "game_versions": json.dumps([gv]),
            }
        )
        url = f"{MODRINTH_API}/project/{urllib.parse.quote(project_ref)}/version?{params}"
        versions = http_json(url)
        # Prefer release > beta > alpha, newest first (API already returns newest first)
        for preferred_type in allowed_types:
            for ver in versions:
                if ver.get("version_type") == preferred_type:
                    return ver

    raise RuntimeError(
        f"No compatible Fabric version found on Modrinth for '{project_ref}' "
        f"(MC {mc_version})"
    )


def primary_file(version_obj: dict[str, Any]) -> dict[str, Any]:
    files = version_obj.get("files", [])
    for f in files:
        if f.get("primary"):
            return f
    if files:
        return files[0]
    raise RuntimeError(f"Version {version_obj.get('id')} has no downloadable files")


def resolve_with_dependencies(
    entries: list[tuple[str, str | None]],
    mc_version: str,
    label: str,
    strict: bool,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Resolve mods and required Modrinth dependencies recursively."""
    resolved_by_project_id: dict[str, dict[str, Any]] = {}
    queue: list[tuple[str, str | None, bool]] = [(r, p, False) for r, p in entries]
    errors: list[str] = []

    print(f"\n=== Resolving {label} mods for Fabric {mc_version} ===")
    while queue:
        ref, pinned, is_dep = queue.pop(0)
        try:
            proj = http_json(f"{MODRINTH_API}/project/{urllib.parse.quote(ref)}")
            pid = proj["id"]
            slug = proj["slug"]
            if pid in resolved_by_project_id:
                continue
            # Skip multi-loader Forge/NeoForge-only transitive dependencies (e.g., kotlin-lang-forge)
            if is_dep and "fabric" not in proj.get("loaders", []):
                print(f"  [SKIP] {slug:26s} (non-Fabric dependency: {proj.get('loaders')})")
                continue

            ver = resolve_mod_version(pid, pinned, mc_version, allow_alpha=True)
            pf = primary_file(ver)
            resolved_by_project_id[pid] = {
                "project_id": pid,
                "slug": slug,
                "title": proj.get("title", slug),
                "version_id": ver["id"],
                "version_number": ver["version_number"],
                "game_versions": ver.get("game_versions", []),
                "file": pf,
            }
            print(
                f"  [OK] {slug:28s} -> {ver['version_number']} "
                f"(MC {', '.join(ver.get('game_versions', [])[:3])})"
            )

            for dep in ver.get("dependencies", []):
                if dep.get("dependency_type") == "required":
                    dep_pid = dep.get("project_id")
                    dep_vid = dep.get("version_id")
                    if dep_pid and dep_pid not in resolved_by_project_id:
                        queue.append((dep_pid, dep_vid, True))
        except Exception as exc:  # noqa: BLE001
            msg = f"[{label}] {ref}: {exc}"
            print(f"  [ERR] {msg}", file=sys.stderr)
            errors.append(msg)

    if errors and strict:
        raise SystemExit(
            f"\nValidation failed with {len(errors)} unresolved mod(s).\n"
            "Tip: Pin a compatible version via `slug:version_id` or adjust MC_VERSION."
        )
    return resolved_by_project_id, errors


def build_client_packages(
    resolved_mods: dict[str, dict[str, Any]],
    mc_version: str,
    fabric_loader: str,
    pack_version: str,
    out_dir: Path,
    download_zip: bool,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    mrpack_files: list[dict[str, Any]] = []

    for mod in sorted(resolved_mods.values(), key=lambda m: m["slug"]):
        f = mod["file"]
        mrpack_files.append(
            {
                "path": f"mods/{f['filename']}",
                "hashes": {
                    "sha1": f["hashes"]["sha1"],
                    "sha512": f["hashes"]["sha512"],
                },
                "env": {
                    "client": "required",
                    "server": "unsupported",
                },
                "downloads": [f["url"]],
                "fileSize": f["size"],
            }
        )

    index_json = {
        "formatVersion": 1,
        "game": "minecraft",
        "versionId": pack_version,
        "name": "MC1 Vanilla+ QoL",
        "summary": (
            f"Vanilla+ QoL & FPS modpack for mc1.nguyenngocminh.dev "
            f"(Fabric {mc_version})"
        ),
        "files": mrpack_files,
        "dependencies": {
            "minecraft": mc_version,
            "fabric-loader": fabric_loader,
        },
    }

    mrpack_path = out_dir / f"mc1-vanilla-qol-{mc_version}.mrpack"
    with zipfile.ZipFile(mrpack_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "modrinth.index.json",
            json.dumps(index_json, indent=2, ensure_ascii=False),
        )
        overrides_dir = Path("modpack/overrides")
        if overrides_dir.is_dir():
            for file_path in overrides_dir.rglob("*"):
                if file_path.is_file():
                    rel = file_path.relative_to(overrides_dir)
                    zf.write(file_path, arcname=f"overrides/{rel.as_posix()}")

    print(f"\n[BUILT] {mrpack_path} ({len(mrpack_files)} mods)")

    if download_zip:
        zip_path = out_dir / f"mc1-vanilla-qol-{mc_version}-mods.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for mod in sorted(resolved_mods.values(), key=lambda m: m["slug"]):
                f = mod["file"]
                print(f"  [DL] {f['filename']} ...")
                jar_bytes = http_download(f["url"], f["hashes"]["sha512"])
                zf.writestr(f"mods/{f['filename']}", jar_bytes)
            overrides_dir = Path("modpack/overrides")
            if overrides_dir.is_dir():
                for file_path in sorted(overrides_dir.rglob("*")):
                    if file_path.is_file():
                        zf.write(file_path, arcname=file_path.relative_to(overrides_dir).as_posix())
        print(f"[BUILT] {zip_path} (Ready to extract into .minecraft/ for TLauncher/SKlauncher)")


def download_server_classpath(server_entries: list[tuple[str, str | None]], mc_version: str, out_dir: Path) -> None:
    """Lay out the server, its libraries, Fabric Loader, Fabric API and Carpet the way a server data dir has them."""

    def save(rel: str, data: bytes) -> None:
        target = (out_dir / rel).resolve()
        if not target.is_relative_to(out_dir.resolve()):
            raise RuntimeError(f"Refusing to write outside {out_dir}: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    entry = next((v for v in http_json(MOJANG_MANIFEST)["versions"] if v["id"] == mc_version), None)
    if entry is None:
        raise SystemExit(f"Mojang does not list Minecraft {mc_version}")
    server = json.loads(http_download(entry["url"], expected_sha1=entry["sha1"]))["downloads"]["server"]
    with zipfile.ZipFile(io.BytesIO(http_download(server["url"], expected_sha1=server["sha1"]))) as bundle:
        for name in bundle.namelist():
            if name.endswith(".jar") and name.startswith(("META-INF/versions/", "META-INF/libraries/")):
                save(name.removeprefix("META-INF/"), bundle.read(name))

    loader = get_latest_fabric_loader(mc_version)
    profile = http_json(f"{FABRIC_META_API}/{urllib.parse.quote(mc_version)}/{urllib.parse.quote(loader)}/server/json")
    for lib in profile["libraries"]:
        group, artifact, version = lib["name"].split(":")[:3]
        path = f"{group.replace('.', '/')}/{artifact}/{version}/{artifact}-{version}.jar"
        save(f"libraries/{path}", http_download(lib["url"].rstrip("/") + "/" + path, expected_sha1=lib.get("sha1")))

    needed = {slug: pin for slug, pin in server_entries if slug in {"fabric-api", "carpet"}}
    for slug in ("fabric-api", "carpet"):
        version = resolve_mod_version(slug, needed.get(slug), mc_version)
        file = primary_file(version)
        save(f"mods/{file['filename']}", http_download(file["url"], file["hashes"]["sha512"]))
        print(f"  [OK] {slug} -> {version['version_number']}")
    print(f"[OK] Classpath for Minecraft {mc_version} + Fabric Loader {loader} in {out_dir}")


def download_client_classpath(server_entries: list[tuple[str, str | None]], mc_version: str, out_dir: Path) -> None:
    """Isolated client + server/shared libraries; never starts Minecraft or accepts its EULA."""
    download_server_classpath(server_entries, mc_version, out_dir)
    entry = next(v for v in http_json(MOJANG_MANIFEST)["versions"] if v["id"] == mc_version)
    metadata = json.loads(http_download(entry["url"], expected_sha1=entry["sha1"]))
    downloads = [("minecraft-client.jar", metadata["downloads"]["client"])]
    downloads += [("client-libraries/" + lib["downloads"]["artifact"]["path"], lib["downloads"]["artifact"])
                  for lib in metadata["libraries"] if "artifact" in lib.get("downloads", {})]
    for name, item in downloads:
        path = (out_dir / name).resolve()
        if not path.is_relative_to(out_dir.resolve()):
            raise RuntimeError("Client library path escapes isolated directory")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(http_download(item["url"], expected_sha1=item["sha1"]))
    print(f"[OK] Client classpath for Minecraft {mc_version} in {out_dir}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate mods & build client modpack.")
    parser.add_argument("--mc-version", default=os.environ.get("MC_VERSION", "26.4.1"))
    parser.add_argument("--pack-version", default=os.environ.get("PACK_VERSION", "1.0.0"))
    parser.add_argument("--server-mods", type=Path, default=Path("mods/server-mods.txt"))
    parser.add_argument("--client-mods", type=Path, default=Path("modpack/client-mods.txt"))
    parser.add_argument("--out-dir", type=Path, default=Path("dist"))
    parser.add_argument("--build-client", action="store_true")
    parser.add_argument("--build-zip", action="store_true")
    parser.add_argument("--non-strict", action="store_true")
    parser.add_argument("--server-classpath", type=Path, help="Download the mod's compile classpath here and exit")
    parser.add_argument("--client-classpath", type=Path, help="Download isolated matching client + shared compile dependencies and exit")
    args = parser.parse_args()

    strict = not args.non_strict
    server_entries = parse_mod_list(args.server_mods)
    if args.client_classpath:
        download_client_classpath(server_entries, args.mc_version, args.client_classpath)
        return
    if args.server_classpath:
        download_server_classpath(server_entries, args.mc_version, args.server_classpath)
        return
    resolve_with_dependencies(server_entries, args.mc_version, "server", strict=strict)

    if args.build_client:
        client_entries = parse_mod_list(args.client_mods)
        client_resolved, _ = resolve_with_dependencies(
            client_entries, args.mc_version, "client", strict=strict
        )
        fabric_loader = get_latest_fabric_loader(args.mc_version)
        print(f"\nDetected latest stable Fabric Loader for {args.mc_version}: {fabric_loader}")
        build_client_packages(
            resolved_mods=client_resolved,
            mc_version=args.mc_version,
            fabric_loader=fabric_loader,
            pack_version=args.pack_version,
            out_dir=args.out_dir,
            download_zip=args.build_zip,
        )


if __name__ == "__main__":
    main()
