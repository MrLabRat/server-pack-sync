#!/usr/bin/env python3
"""Generate a Simple Mod Sync schema from the Server Prism instance."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

try:
    import requests
except ImportError:
    print("Installing requests...")
    import subprocess

    subprocess.check_call([sys.executable, "-m", "pip", "install", "requests"])
    import requests

INSTANCE = Path(r"G:\Minecraft\Server\minecraft")
OUT = Path(__file__).resolve().parent / "pack.json"
API = "https://api.modrinth.com/v2"
HEADERS = {"User-Agent": "server-pack-sync/1.0 (MrLabRat)"}
NAME_PREFIX = "sv-"


def sha512(path: Path) -> str:
    digest = hashlib.sha512()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sms_sanitize(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9.\-_+]", "", value)


def toml_value(text: str, key: str) -> str | None:
    match = re.search(rf"^{re.escape(key)}\s*=\s*(['\"])(.*?)\1", text, re.M)
    if match:
        return match.group(2)
    match = re.search(rf"^{re.escape(key)}\s*=\s*(\d+)\s*$", text, re.M)
    if match:
        return match.group(1)
    return None


def parse_pw_toml(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    data: dict[str, str] = {}
    for key in (
        "filename",
        "name",
        "side",
        "url",
        "version",
        "x-prismlauncher-version-number",
        "file-id",
        "project-id",
        "hash",
    ):
        value = toml_value(text, key)
        if value:
            data[key] = value
    if "version" not in data and "x-prismlauncher-version-number" in data:
        data["version"] = data["x-prismlauncher-version-number"]
    if data.get("project-id") and data.get("file-id"):
        data["curseforge_url"] = (
            "https://www.curseforge.com/api/v1/mods/"
            f"{data['project-id']}/files/{data['file-id']}/download"
        )
        data.setdefault("version", data["file-id"])
    return data


def load_index(folder: Path) -> dict[str, dict[str, str]]:
    index: dict[str, dict[str, str]] = {}
    if not folder.is_dir():
        return index
    for path in folder.glob("*.pw.toml"):
        meta = parse_pw_toml(path)
        filename = meta.get("filename")
        if filename:
            meta["slug"] = path.name[: -len(".pw.toml")]
            index[filename] = meta
    return index


def sanitize_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._+-]+", "-", value).strip("-._")
    return cleaned or "content"


def unique_name(base: str, used: set[str]) -> str:
    name = sanitize_name(base)
    if name not in used:
        used.add(name)
        return name
    suffix = 2
    while f"{name}-{suffix}" in used:
        suffix += 1
    unique = f"{name}-{suffix}"
    used.add(unique)
    return unique


def lookup_hashes(hashes: list[str]) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for i in range(0, len(hashes), 64):
        chunk = hashes[i : i + 64]
        response = requests.post(
            f"{API}/version_files",
            json={"hashes": chunk, "algorithm": "sha512"},
            headers=HEADERS,
            timeout=30,
        )
        response.raise_for_status()
        found.update(response.json())
    return found


def lookup_projects(ids: list[str]) -> dict[str, dict]:
    projects: dict[str, dict] = {}
    unique_ids = list(dict.fromkeys(ids))
    for i in range(0, len(unique_ids), 100):
        chunk = unique_ids[i : i + 100]
        response = requests.get(
            f"{API}/projects",
            params={"ids": json.dumps(chunk)},
            headers=HEADERS,
            timeout=30,
        )
        response.raise_for_status()
        for project in response.json():
            projects[project["id"]] = project
    return projects


def primary_file(version: dict) -> dict | None:
    files = version.get("files") or []
    for file_info in files:
        if file_info.get("primary"):
            return file_info
    return files[0] if files else None


def collect_files(folder: Path, suffix: str) -> list[Path]:
    files: list[Path] = []
    if not folder.is_dir():
        return files
    for path in sorted(folder.iterdir(), key=lambda item: item.name.lower()):
        if not path.is_file():
            continue
        if path.name.endswith(".disabled"):
            continue
        if path.suffix.lower() != suffix:
            continue
        files.append(path)
    return files


def collect_entries(
    folder: Path, kind: str, suffix: str, index: dict[str, dict[str, str]]
) -> tuple[list[dict], list[Path]]:
    entries: list[dict] = []
    unmatched: list[Path] = []
    files = collect_files(folder, suffix)
    hashed = [(path, sha512(path)) for path in files]
    found = lookup_hashes([item[1] for item in hashed]) if hashed else {}
    projects = lookup_projects(
        [version["project_id"] for version in found.values()]
    )

    for path, file_hash in hashed:
        meta = index.get(path.name, {})
        version = found.get(file_hash)
        if version:
            file_info = None
            for candidate in version.get("files") or []:
                hashes = candidate.get("hashes") or {}
                if hashes.get("sha512") == file_hash:
                    file_info = candidate
                    break
            file_info = file_info or primary_file(version)
            if file_info:
                project = projects.get(version["project_id"], {})
                entries.append(
                    {
                        "url": file_info["url"],
                        "slug": project.get("slug") or meta.get("slug") or path.stem,
                        "fallback_version": version["id"],
                        "type": kind,
                        "source": path.name,
                    }
                )
                continue

        fallback_url = meta.get("url") or meta.get("curseforge_url")
        if fallback_url:
            entries.append(
                {
                    "url": fallback_url,
                    "slug": meta.get("slug") or path.stem,
                    "fallback_version": meta.get("file-id")
                    or meta.get("version")
                    or file_hash[:16],
                    "type": kind,
                    "source": path.name,
                }
            )
            continue

        unmatched.append(path)
    return entries, unmatched


def sms_filename(name: str, version: str, suffix: str) -> str:
    return f"{sms_sanitize(name)}-{sms_sanitize(version)}{suffix}"


def choose_identity(filename: str, sibling_names: list[str]) -> tuple[str, str] | None:
    path = Path(filename)
    stem = path.stem
    suffix = path.suffix
    if sms_sanitize(filename) != filename:
        return None

    parts = stem.split("-")
    sibling_stems = [Path(name).stem for name in sibling_names]
    for index in range(1, len(parts)):
        name = "-".join(parts[:index])
        version = "-".join(parts[index:])
        if not name or not version:
            continue
        if sms_sanitize(name) != name or sms_sanitize(version) != version:
            continue
        if sms_filename(name, version, suffix) != filename:
            continue
        prefix = f"{name}-"
        collision = any(
            other != stem and other.startswith(prefix) for other in sibling_stems
        )
        if collision:
            continue
        return name, version
    return None


def file_hashes(path: Path) -> tuple[str, str]:
    sha1 = hashlib.sha1()
    sha512_digest = hashlib.sha512()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            sha1.update(chunk)
            sha512_digest.update(chunk)
    return sha1.hexdigest(), sha512_digest.hexdigest()


def index_filename_for(path: Path, index: dict[str, dict[str, str]]) -> str:
    if path.name in index:
        return path.name
    sha1, sha512_hex = file_hashes(path)
    for filename, meta in index.items():
        expected = meta.get("hash")
        if expected and expected in {sha1, sha512_hex}:
            return filename
    return path.name


def path_pattern(folder: str, filename: str) -> str:
    escaped = re.escape(filename)
    return rf"^{folder}[/\\]{escaped}$"


def main() -> int:
    mods_dir = INSTANCE / "mods"
    packs_dir = INSTANCE / "resourcepacks"
    mod_entries, unmatched_mods = collect_entries(
        mods_dir, "mod", ".jar", load_index(mods_dir / ".index")
    )
    pack_entries, unmatched_packs = collect_entries(
        packs_dir, "resourcepack", ".zip", load_index(packs_dir / ".index")
    )

    mod_index = load_index(mods_dir / ".index")
    pack_index = load_index(packs_dir / ".index")
    indexes = {"mod": mod_index, "resourcepack": pack_index}
    folders = {"mod": mods_dir, "resourcepack": packs_dir}
    siblings = {
        "mod": [entry["source"] for entry in mod_entries],
        "resourcepack": [entry["source"] for entry in pack_entries],
    }
    used: set[str] = set()
    sync = []
    modify = []
    rename_needed: list[str] = []

    for entry in sorted(mod_entries + pack_entries, key=lambda item: item["slug"].lower()):
        identity = choose_identity(entry["source"], siblings[entry["type"]])
        folder = "mods" if entry["type"] == "mod" else "resourcepacks"
        suffix = ".jar" if entry["type"] == "mod" else ".zip"
        original_name = index_filename_for(
            folders[entry["type"]] / entry["source"], indexes[entry["type"]]
        )
        if identity:
            name, version = identity
        else:
            name = unique_name(f"{NAME_PREFIX}{entry['slug']}", used)
            version = sms_sanitize(str(entry["fallback_version"])) or "0"
        target = sms_filename(name, version, suffix)
        if original_name != target:
            rename_needed.append(original_name)
            modify.append(
                {
                    "type": "rename",
                    "pattern": path_pattern(folder, original_name),
                    "result": target,
                    "path": ".",
                    "when": "pre-sync",
                }
            )
            modify.append(
                {
                    "type": "remove",
                    "pattern": path_pattern(folder, original_name),
                    "path": ".",
                    "when": "after-sync",
                }
            )
        used.add(name)
        sync.append(
            {
                "url": entry["url"],
                "name": name,
                "version": version,
                "type": entry["type"],
            }
        )

    schema = {"sync_version": 3, "sync": sync, "modify": modify}
    OUT.write_text(json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Wrote {len(sync)} entries to {OUT}")
    print(f"Mods: {len(mod_entries)}  Resource packs: {len(pack_entries)}")
    print(f"Matched existing filenames: {len(sync) - len(rename_needed)}")
    if rename_needed:
        print("Needs rename before sync:")
        for name in rename_needed:
            print(f" - {name}")
    if unmatched_mods or unmatched_packs:
        print("Unmatched files:")
        for path in unmatched_mods + unmatched_packs:
            print(f" - {path.name}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
