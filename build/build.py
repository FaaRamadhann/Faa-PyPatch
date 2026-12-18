#!/usr/bin/env python3
"""build.py - build the two Faa PyPatch Magisk module ZIPs.

Sources (single source of truth for metadata, module files, and the CLI):

    build/config/module.json     module identity, version, versionCode
    build/config/variants.json   per-variant artifact + description + runtime
    module/common/               files shared by both variants
    module/built-in/             private CPython 3.14.7 arm64 runtime
    module/single/               variant marker (no Python runtime)
    pypatch.py                   PyPatch CLI copied into the module
    LICENSE                      module license

Outputs (default dist/):

    dist/faa-pypatch_<version>_built-in.zip
    dist/faa-pypatch_<version>_single.zip
    dist/SHA256SUMS.txt

The build validates metadata, LF line endings, ELF ABI/linker compatibility of
the bundled runtime, permissions stored in the ZIP, forbidden files, and ZIP
integrity. ZIP entries use sorted names, fixed timestamps, and fixed
compression settings so repeated builds on the same toolchain are reproducible.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "build" / "config"
MODULE_SRC = ROOT / "module"
DEFAULT_DIST = ROOT / "dist"

FIXED_DATE_TIME = (1980, 1, 1, 0, 0, 0)
ZIP_COMPRESSLEVEL = 9
ZIP_CHUNK_SIZE = 1024 * 1024
EXPECTED_ELF_MACHINE = 183  # EM_AARCH64
EXPECTED_LINKER = b"/system/bin/linker64"
VARIANT_ORDER = ("built-in", "single")

BASE_EXECUTABLES = {
    "customize.sh",
    "META-INF/com/google/android/update-binary",
    "system/bin/pypatch",
}
BASE_REQUIRED = [
    "LICENSE",
    "module.prop",
    "customize.sh",
    "META-INF/com/google/android/update-binary",
    "META-INF/com/google/android/updater-script",
    "system/bin/pypatch",
    "system/etc/faapypatch/pypatch.py",
    "system/etc/faapypatch/variant",
]
RUNTIME_NOTE_FILES = [
    "system/etc/faapypatch/runtime/NOTICE.txt",
    "system/etc/faapypatch/runtime/LICENSE-Magisk-Python.txt",
]
REQUIRED_STDLIB = [
    "os.py",
    "encodings/__init__.py",
    "hashlib.py",
    "hmac.py",
    "json/__init__.py",
    "zipfile/__init__.py",
    "pathlib/__init__.py",
    "difflib.py",
    "dataclasses.py",
    "tempfile.py",
    "shutil.py",
]
FORBIDDEN_DIR_NAMES = {
    "__pycache__",
    ".git",
    ".github",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
}
FORBIDDEN_FILE_NAMES = {
    ".DS_Store",
    "Thumbs.db",
    ".gitignore",
    ".gitattributes",
    "README.md",
    "README_EN.md",
    "requirements-dev.txt",
    "pyproject.toml",
}
FORBIDDEN_SUFFIXES_OUTSIDE_RUNTIME = {
    ".pyc",
    ".pyo",
    ".log",
    ".tmp",
    ".zip",
    ".bak",
    ".orig",
    ".rej",
    ".pyd",
    ".dll",
    ".exe",
    ".o",
    ".a",
    ".dylib",
}
TEXT_SUFFIXES = {
    ".py",
    ".sh",
    ".prop",
    ".txt",
    ".json",
    ".cfg",
    ".ini",
    ".rst",
    ".cmake",
    ".c",
    ".h",
    ".in",
    ".ps1",
    ".fish",
    ".csh",
}
TOP_LEVEL_ALLOWED = {
    "LICENSE",
    "module.prop",
    "customize.sh",
    "META-INF",
    "system",
}
SYSTEM_ALLOWED_PREFIXES = (
    "system/bin/",
    "system/etc/faapypatch/",
)


class BuildError(Exception):
    """Fatal validation or build error."""


def fail(message: str) -> None:
    raise BuildError(message)


def read_text(path: Path, label: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        fail(f"{label}: gagal dibaca ({path}): {exc}")
    except UnicodeDecodeError as exc:
        fail(f"{label}: bukan UTF-8 valid ({path}): {exc}")
    raise AssertionError("unreachable")


def read_json(path: Path, label: str) -> object:
    try:
        return json.loads(read_text(path, label))
    except json.JSONDecodeError as exc:
        fail(f"{label}: JSON tidak valid ({path}): {exc}")
    raise AssertionError("unreachable")


def parse_version(value: object, label: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or not re.fullmatch(
        r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value
    ):
        fail(f"{label}: versi harus MAJOR.MINOR.PATCH tanpa leading zero: {value!r}")
    major, minor, patch = (int(part) for part in value.split("."))
    return major, minor, patch


def validate_metadata(module_cfg: object, variants_cfg: object) -> None:
    if not isinstance(module_cfg, dict):
        fail("module.json harus berupa object JSON")
    if not isinstance(variants_cfg, dict):
        fail("variants.json harus berupa object JSON")

    required_keys = (
        "schema",
        "id",
        "name",
        "version",
        "versionCode",
        "author",
        "cliVersion",
        "cliEntry",
        "moduleCliPath",
        "license",
    )
    missing = [key for key in required_keys if key not in module_cfg]
    if missing:
        fail("module.json tidak memiliki field: " + ", ".join(missing))
    if module_cfg["schema"] != 1:
        fail(f"module.json schema tidak didukung: {module_cfg['schema']!r}")

    module_id = module_cfg["id"]
    if not isinstance(module_id, str) or not re.fullmatch(
        r"[a-z][a-z0-9._-]*", module_id
    ):
        fail(f"id modul tidak valid: {module_id!r}")
    for key in ("name", "author", "cliEntry", "moduleCliPath", "license"):
        value = module_cfg[key]
        if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
            fail(f"module.json field {key} tidak valid: {value!r}")

    parse_version(module_cfg["version"], "module.json version")
    parse_version(module_cfg["cliVersion"], "module.json cliVersion")
    version_code = module_cfg["versionCode"]
    if isinstance(version_code, bool) or not isinstance(version_code, int) or version_code <= 0:
        fail(f"versionCode harus integer positif: {version_code!r}")

    cli_rel = module_cfg["moduleCliPath"]
    if not cli_rel.startswith("system/etc/faapypatch/") or not cli_rel.endswith(".py"):
        fail(f"moduleCliPath tidak valid: {cli_rel!r}")

    if set(variants_cfg) != set(VARIANT_ORDER):
        fail(
            "variants.json harus memiliki varian tepat: "
            + ", ".join(VARIANT_ORDER)
            + f" (ditemukan: {', '.join(sorted(variants_cfg))})"
        )

    for variant in VARIANT_ORDER:
        cfg = variants_cfg[variant]
        if not isinstance(cfg, dict):
            fail(f"variants.json[{variant}] harus berupa object")
        for key in ("label", "artifact", "description"):
            value = cfg.get(key)
            if not isinstance(value, str) or not value.strip():
                fail(f"variants.json[{variant}].{key} wajib string tidak kosong")
        for key in ("label", "artifact", "description"):
            if "\n" in cfg[key] or "\r" in cfg[key]:
                fail(f"variants.json[{variant}].{key} tidak boleh multi-baris")
        artifact = cfg["artifact"]
        if "{version}" not in artifact:
            fail(f"artifact {variant} harus memuat placeholder {{version}}")
        if not artifact.endswith(".zip"):
            fail(f"artifact {variant} harus berakhiran .zip")
        if "/" in artifact or "\\" in artifact:
            fail(f"artifact {variant} tidak boleh memuat path: {artifact!r}")
        try:
            rendered_name = artifact.format(
                version=module_cfg["version"],
                cli_version=module_cfg["cliVersion"],
            )
        except (KeyError, IndexError, ValueError) as exc:
            fail(f"artifact {variant} placeholder tidak dikenal: {exc}")
        if not rendered_name or "/" in rendered_name or "\\" in rendered_name:
            fail(f"nama artifact {variant} tidak valid: {rendered_name!r}")
        try:
            rendered_desc = cfg["description"].format(
                version=module_cfg["version"],
                cli_version=module_cfg["cliVersion"],
            )
        except (KeyError, IndexError, ValueError) as exc:
            fail(f"description {variant} placeholder tidak dikenal: {exc}")
        if not rendered_desc.strip():
            fail(f"description {variant} kosong setelah format")

    runtime = variants_cfg["built-in"].get("runtime")
    if not isinstance(runtime, dict):
        fail("variants.json['built-in'].runtime wajib object")
    for key in ("version", "abi", "elfMachine", "python", "home", "stdlib", "cacheTag"):
        if key not in runtime:
            fail(f"runtime built-in tidak memiliki field: {key}")
    parse_version(runtime["version"], "runtime.version")
    if runtime["elfMachine"] != EXPECTED_ELF_MACHINE:
        fail(
            "runtime.elfMachine harus 183 (AArch64): "
            f"{runtime['elfMachine']!r}"
        )
    if not isinstance(runtime["abi"], str) or "arm64" not in runtime["abi"].lower():
        fail(f"runtime.abi harus arm64: {runtime['abi']!r}")
    if runtime["python"] != "system/bin/faapypatch-python3.14":
        fail(f"runtime.python tidak sesuai launcher: {runtime['python']!r}")
    if runtime["home"] != "system/lib64/faapypatch":
        fail(f"runtime.home tidak sesuai launcher: {runtime['home']!r}")
    if runtime["stdlib"] != "lib/python3.14":
        fail(f"runtime.stdlib tidak sesuai layout: {runtime['stdlib']!r}")
    if "runtime" in variants_cfg["single"]:
        fail("varian single tidak boleh memiliki runtime")


def read_cli_version(path: Path) -> str:
    tree = ast.parse(read_text(path, "pypatch.py"), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    try:
                        value = ast.literal_eval(node.value)
                    except (ValueError, SyntaxError):
                        fail("pypatch.py __version__ bukan literal string")
                    if not isinstance(value, str):
                        fail("pypatch.py __version__ bukan string")
                    return value
    fail("pypatch.py tidak memiliki __version__")
    raise AssertionError("unreachable")


def load_config() -> tuple[dict, dict]:
    module_cfg = read_json(CONFIG_DIR / "module.json", "build/config/module.json")
    variants_cfg = read_json(CONFIG_DIR / "variants.json", "build/config/variants.json")
    validate_metadata(module_cfg, variants_cfg)
    return module_cfg, variants_cfg  # type: ignore[return-value]


def copy_source_tree(src: Path, dst: Path, label: str) -> None:
    if not src.is_dir():
        fail(f"direktori source tidak ditemukan: {src}")
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src)
        rel_posix = rel.as_posix()
        if any(part in FORBIDDEN_DIR_NAMES for part in rel.parts):
            fail(f"{label}: file/direktori terlarang di source: {rel_posix}")
        if path.is_symlink():
            fail(f"{label}: symlink tidak didukung: {rel_posix}")
        if path.is_dir() and not any(path.iterdir()):
            fail(f"{label}: direktori kosong tidak diizinkan: {rel_posix}")
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            if rel.name in FORBIDDEN_FILE_NAMES:
                fail(f"{label}: file dev/cache terlarang di source: {rel_posix}")
            if target.exists():
                fail(f"{label}: konflik file antar-source: {rel_posix}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        else:
            fail(f"{label}: tipe file tidak didukung: {rel_posix}")


def render_module_prop(module_cfg: dict, variants_cfg: dict, variant: str) -> str:
    desc = variants_cfg[variant]["description"].format(
        version=module_cfg["version"],
        cli_version=module_cfg["cliVersion"],
    )
    lines = [
        f"id={module_cfg['id']}",
        f"name={module_cfg['name']}",
        f"version={module_cfg['version']}",
        f"versionCode={module_cfg['versionCode']}",
        f"author={module_cfg['author']}",
        f"description={desc}",
    ]
    return "\n".join(lines) + "\n"


def parse_module_prop(path: Path) -> dict[str, str]:
    text = read_text(path, "module.prop")
    if "\r" in text:
        fail("module.prop memakai CR, harus LF")
    entries: dict[str, str] = {}
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line or "=" not in line:
            fail(f"module.prop baris {line_no} tidak valid: {line!r}")
        key, value = line.split("=", 1)
        if not key or not value:
            fail(f"module.prop baris {line_no} kosong key/value")
        if key in entries:
            fail(f"module.prop key ganda: {key}")
        entries[key] = value
    return entries


def read_variant_marker(path: Path) -> dict[str, str]:
    text = read_text(path, "variant")
    if "\r" in text:
        fail("file variant memakai CR, harus LF")
    marker: dict[str, str] = {}
    for line in text.splitlines():
        if not line or "=" not in line:
            fail(f"baris variant tidak valid: {line!r}")
        key, value = line.split("=", 1)
        marker[key] = value
    return marker


def check_elf(path: Path, expected_machine: int, label: str) -> bytes:
    try:
        header = path.read_bytes()[:64]
    except OSError as exc:
        fail(f"{label}: gagal membaca ELF {path}: {exc}")
    if len(header) < 20 or header[:4] != b"\x7fELF":
        fail(f"{label}: bukan file ELF: {path}")
    if header[4] != 2:
        fail(f"{label}: ELF harus 64-bit: {path}")
    if header[5] != 1:
        fail(f"{label}: ELF harus little-endian: {path}")
    machine = int.from_bytes(header[18:20], "little")
    if machine != expected_machine:
        fail(f"{label}: ELF machine {machine} != {expected_machine} (AArch64): {path}")
    return header


def check_runtime(path: Path, runtime_cfg: dict, label: str) -> None:
    home_rel = runtime_cfg["home"]
    stdlib_rel = f"{home_rel}/{runtime_cfg['stdlib']}"
    interpreter_rel = runtime_cfg["python"]
    expected_machine = runtime_cfg["elfMachine"]

    interpreter = path / interpreter_rel
    if not interpreter.is_file():
        fail(f"{label}: interpreter runtime hilang: {interpreter_rel}")
    check_elf(interpreter, expected_machine, f"{label} interpreter")
    try:
        interp_bytes = interpreter.read_bytes()
    except OSError as exc:
        fail(f"{label}: gagal membaca interpreter: {exc}")
    if EXPECTED_LINKER not in interp_bytes:
        fail(f"{label}: interpreter tidak memakai {EXPECTED_LINKER.decode()}: {interpreter_rel}")

    libpython = path / home_rel / "libpython3.14.so"
    if not libpython.is_file():
        fail(f"{label}: libpython3.14.so hilang di {home_rel}")
    check_elf(libpython, expected_machine, f"{label} libpython")

    stdlib = path / stdlib_rel
    if not stdlib.is_dir():
        fail(f"{label}: standard library hilang: {stdlib_rel}")
    for rel in REQUIRED_STDLIB:
        if not (stdlib / rel).is_file():
            fail(f"{label}: modul standard library hilang: {stdlib_rel}/{rel}")
    if not (stdlib / "LICENSE.txt").is_file():
        fail(f"{label}: lisensi PSF runtime hilang: {stdlib_rel}/LICENSE.txt")
    dynload = stdlib / "lib-dynload"
    if not dynload.is_dir():
        fail(f"{label}: direktori lib-dynload hilang: {stdlib_rel}/lib-dynload")
    for pattern in ("zlib*.so", "_hashlib*.so"):
        matches = sorted(dynload.glob(pattern))
        if not matches:
            fail(f"{label}: ekstensi runtime hilang: {pattern}")
        for match in matches:
            check_elf(match, expected_machine, f"{label} {match.name}")

    details_path = stdlib / "build-details.json"
    if not details_path.is_file():
        fail(f"{label}: build-details.json runtime hilang")
    details = read_json(details_path, f"{label} build-details.json")
    if not isinstance(details, dict):
        fail(f"{label}: build-details.json tidak valid")
    expected_version = parse_version(runtime_cfg["version"], "runtime.version")
    language = details.get("language", {})
    info = language.get("version_info", {}) if isinstance(language, dict) else {}
    actual_version = (
        info.get("major"),
        info.get("minor"),
        info.get("micro"),
    )
    if actual_version != expected_version:
        fail(
            f"{label}: versi runtime {actual_version} != {expected_version} "
            "di module.json/variants.json"
        )
    platform = str(details.get("platform", "")).lower()
    if "android" not in platform or ("arm64" not in platform and "aarch64" not in platform):
        fail(f"{label}: platform runtime bukan Android arm64: {platform!r}")
    abi = details.get("abi", {})
    if isinstance(abi, dict):
        abi_text = json.dumps(abi).lower()
        if "aarch64" not in abi_text and "arm64" not in abi_text:
            fail(f"{label}: ABI runtime tidak arm64: {abi!r}")

    for rel in RUNTIME_NOTE_FILES:
        if not (path / rel).is_file():
            fail(f"{label}: dokumen runtime hilang: {rel}")


def is_text_file(path: Path) -> bool:
    suffix = path.suffix.lower()
    if suffix in {".so", ".whl", ".zip", ".png", ".jpg", ".jpeg", ".gif"}:
        return False
    try:
        head = path.read_bytes()[:4]
    except OSError:
        return False
    if head == b"\x7fELF":
        return False
    if suffix in TEXT_SUFFIXES:
        return True
    if path.name in {"customize.sh", "update-binary", "updater-script", "variant", "LICENSE"}:
        return True
    return "." not in path.name


def validate_staging(
    staging: Path,
    variant: str,
    module_cfg: dict,
    variants_cfg: dict,
) -> None:
    label = f"[{variant}]"
    runtime_cfg = variants_cfg["built-in"].get("runtime", {})
    runtime_home = runtime_cfg.get("home", "system/lib64/faapypatch")
    runtime_prefix = runtime_home.rstrip("/") + "/"

    required = list(BASE_REQUIRED)
    if variant == "built-in":
        required.append(runtime_cfg["python"])
        required.extend(
            [
                f"{runtime_home}/libpython3.14.so",
                f"{runtime_home}/{runtime_cfg['stdlib']}/os.py",
                f"{runtime_home}/{runtime_cfg['stdlib']}/hashlib.py",
                f"{runtime_home}/{runtime_cfg['stdlib']}/hmac.py",
                f"{runtime_home}/{runtime_cfg['stdlib']}/zipfile/__init__.py",
                f"{runtime_home}/{runtime_cfg['stdlib']}/encodings/__init__.py",
                *RUNTIME_NOTE_FILES,
            ]
        )
    missing = [rel for rel in required if not (staging / rel).is_file()]
    if missing:
        fail(f"{label}: file wajib hilang: " + ", ".join(missing))

    if variant == "built-in":
        check_runtime(staging, runtime_cfg, label)
    else:
        leaked = []
        for path in staging.rglob("*"):
            rel = path.relative_to(staging).as_posix()
            if rel in {runtime_cfg.get("python"), runtime_home} or rel.startswith(
                (runtime_prefix, "system/etc/faapypatch/runtime/")
            ):
                leaked.append(rel)
        if leaked:
            fail(f"{label}: varian single membocorkan runtime: " + ", ".join(sorted(leaked)[:5]))

    for path in sorted(staging.rglob("*")):
        rel_path = path.relative_to(staging)
        rel = rel_path.as_posix()
        if path.is_symlink():
            fail(f"{label}: symlink tidak boleh masuk modul: {rel}")
        if any(part in FORBIDDEN_DIR_NAMES for part in rel_path.parts):
            fail(f"{label}: direktori cache/terlarang masuk modul: {rel}")
        if path.is_dir():
            continue
        if not path.is_file():
            fail(f"{label}: tipe file tidak didukung: {rel}")
        if path.name in FORBIDDEN_FILE_NAMES:
            fail(f"{label}: file dev/cache terlarang masuk modul: {rel}")

        top = rel_path.parts[0]
        if top not in TOP_LEVEL_ALLOWED:
            fail(f"{label}: file di luar struktur modul: {rel}")
        if top == "system" and not (
            any(rel.startswith(prefix) for prefix in SYSTEM_ALLOWED_PREFIXES)
            or (variant == "built-in" and rel.startswith(runtime_prefix))
        ):
            fail(f"{label}: path system tidak diizinkan: {rel}")

        in_runtime = variant == "built-in" and (
            rel == runtime_cfg["python"] or rel.startswith(runtime_prefix)
        )
        suffix = path.suffix.lower()
        if not in_runtime and suffix in FORBIDDEN_SUFFIXES_OUTSIDE_RUNTIME:
            fail(f"{label}: file terlarang masuk modul: {rel}")

        try:
            head = path.read_bytes()[:4]
        except OSError as exc:
            fail(f"{label}: gagal membaca {rel}: {exc}")
        if head == b"\x7fELF":
            allowed_elf = rel == runtime_cfg.get("python") or (
                variant == "built-in" and rel.startswith(runtime_prefix)
            )
            if not allowed_elf:
                fail(f"{label}: binary ELF di luar runtime tidak diizinkan: {rel}")

        if is_text_file(path):
            try:
                data = path.read_bytes()
            except OSError as exc:
                fail(f"{label}: gagal membaca {rel}: {exc}")
            if b"\r\n" in data:
                fail(f"{label}: file teks/script memakai CRLF, harus LF: {rel}")

    prop = parse_module_prop(staging / "module.prop")
    expected_prop = {
        "id": str(module_cfg["id"]),
        "name": str(module_cfg["name"]),
        "version": str(module_cfg["version"]),
        "versionCode": str(module_cfg["versionCode"]),
        "author": str(module_cfg["author"]),
        "description": variants_cfg[variant]["description"].format(
            version=module_cfg["version"],
            cli_version=module_cfg["cliVersion"],
        ),
    }
    if prop != expected_prop:
        fail(f"{label}: isi module.prop tidak sesuai build/config: {prop!r}")

    marker = read_variant_marker(staging / "system/etc/faapypatch/variant")
    if marker.get("variant") != variant:
        fail(f"{label}: marker variant tidak cocok: {marker!r}")

    staged_cli = staging / module_cfg["moduleCliPath"]
    cli_version = read_cli_version(staged_cli)
    if cli_version != module_cfg["cliVersion"]:
        fail(
            f"{label}: versi pypatch.py {cli_version} != cliVersion "
            f"{module_cfg['cliVersion']} di build/config/module.json"
        )

    if variant == "single" and (staging / runtime_home).exists():
        fail(f"{label}: varian single tidak boleh memiliki {runtime_home}")


def assemble_module(
    module_cfg: dict,
    variants_cfg: dict,
    variant: str,
    staging: Path,
) -> None:
    staging.mkdir(parents=True, exist_ok=False)
    copy_source_tree(MODULE_SRC / "common", staging, f"module/common ({variant})")
    copy_source_tree(MODULE_SRC / variant, staging, f"module/{variant}")

    cli_dest = staging / module_cfg["moduleCliPath"]
    if cli_dest.exists():
        fail(f"module/common tidak boleh menduplikasi {module_cfg['moduleCliPath']}")
    cli_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / module_cfg["cliEntry"], cli_dest)

    license_dest = staging / "LICENSE"
    if license_dest.exists():
        fail("module/common tidak boleh menduplikasi LICENSE")
    shutil.copyfile(ROOT / "LICENSE", license_dest)

    (staging / "module.prop").write_bytes(
        render_module_prop(module_cfg, variants_cfg, variant).encode("utf-8")
    )


def mode_for(rel: str, is_dir: bool) -> int:
    if is_dir:
        return stat.S_IFDIR | 0o755
    if rel in BASE_EXECUTABLES or rel.startswith("system/bin/"):
        return stat.S_IFREG | 0o755
    return stat.S_IFREG | 0o644


def write_zip(staging: Path, out_zip: Path) -> int:
    entries = sorted(
        staging.rglob("*"),
        key=lambda path: path.relative_to(staging).as_posix(),
    )
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    if out_zip.exists():
        out_zip.unlink()
    file_count = 0
    with zipfile.ZipFile(
        out_zip,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=ZIP_COMPRESSLEVEL,
        allowZip64=True,
    ) as archive:
        for path in entries:
            rel = path.relative_to(staging).as_posix()
            is_dir = path.is_dir()
            arcname = rel + "/" if is_dir else rel
            info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_DATE_TIME)
            info.create_system = 3  # Unix: permission bits in external_attr
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = mode_for(rel, is_dir) << 16
            if is_dir:
                info.external_attr |= 0x10
                archive.writestr(info, b"")
                continue
            with path.open("rb") as source, archive.open(info, "w") as target:
                while chunk := source.read(ZIP_CHUNK_SIZE):
                    target.write(chunk)
            file_count += 1
    return file_count


def verify_zip(
    zip_path: Path,
    variant: str,
    module_cfg: dict,
    variants_cfg: dict,
) -> None:
    label = f"[{variant}]"
    runtime_cfg = variants_cfg["built-in"].get("runtime", {})
    runtime_home = runtime_cfg.get("home", "system/lib64/faapypatch")
    runtime_prefix = runtime_home.rstrip("/") + "/"
    expected_artifact = variants_cfg[variant]["artifact"].format(
        version=module_cfg["version"],
        cli_version=module_cfg["cliVersion"],
    )
    if zip_path.name != expected_artifact:
        fail(f"{label}: nama artifact {zip_path.name} != {expected_artifact}")

    with zipfile.ZipFile(zip_path) as archive:
        bad = archive.testzip()
        if bad is not None:
            fail(f"{label}: ZIP korup pada entry: {bad}")
        names = archive.namelist()
        if len(names) != len(set(names)):
            fail(f"{label}: ZIP memiliki entry ganda")
        for name in names:
            stripped = name.removesuffix("/")
            if (
                name.startswith("/")
                or "\\" in name
                or ":" in stripped
                or any(part in {"", ".", ".."} for part in stripped.split("/"))
            ):
                fail(f"{label}: path ZIP tidak aman: {name!r}")
            if any(part in FORBIDDEN_DIR_NAMES for part in stripped.split("/")):
                fail(f"{label}: entry cache/terlarang di ZIP: {name}")
        required = list(BASE_REQUIRED)
        if variant == "built-in":
            required.extend(
                [
                    runtime_cfg["python"],
                    f"{runtime_home}/libpython3.14.so",
                    f"{runtime_home}/{runtime_cfg['stdlib']}/os.py",
                    *RUNTIME_NOTE_FILES,
                ]
            )
        for rel in required:
            if rel not in names:
                fail(f"{label}: entry wajib hilang di ZIP: {rel}")
        for name in names:
            if name.endswith("/"):
                continue
            info = archive.getinfo(name)
            mode = (info.external_attr >> 16) & 0o777
            expected_mode = 0o755 if (
                name in BASE_EXECUTABLES or name.startswith("system/bin/")
            ) else 0o644
            if mode != expected_mode:
                fail(
                    f"{label}: mode ZIP {oct(mode)} != {oct(expected_mode)} untuk {name}"
                )
            if info.date_time != FIXED_DATE_TIME:
                fail(f"{label}: timestamp ZIP tidak deterministik: {name}")
        if variant == "single":
            leaked = [
                name
                for name in names
                if name in {runtime_cfg.get("python"), runtime_home}
                or name.startswith((runtime_prefix, "system/etc/faapypatch/runtime/"))
            ]
            if leaked:
                fail(f"{label}: ZIP single tidak boleh memuat runtime: {leaked[:5]}")
        prop_data = archive.read("module.prop")
        if b"\r" in prop_data or not prop_data.endswith(b"\n"):
            fail(f"{label}: module.prop di ZIP bukan LF/berakhir newline")
        prop_lines = prop_data.decode("utf-8").splitlines()
        if f"id={module_cfg['id']}" not in prop_lines:
            fail(f"{label}: id module.prop di ZIP tidak sesuai")
        if f"version={module_cfg['version']}" not in prop_lines:
            fail(f"{label}: version module.prop di ZIP tidak sesuai")
        if f"versionCode={module_cfg['versionCode']}" not in prop_lines:
            fail(f"{label}: versionCode module.prop di ZIP tidak sesuai")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(ZIP_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def build_variant(
    variant: str,
    module_cfg: dict,
    variants_cfg: dict,
    out_dir: Path | None,
    check_only: bool,
) -> Path | None:
    with tempfile.TemporaryDirectory(prefix=f"faapypatch-build-{variant}-") as tmp:
        staging = Path(tmp) / "module"
        assemble_module(module_cfg, variants_cfg, variant, staging)
        validate_staging(staging, variant, module_cfg, variants_cfg)
        if check_only:
            return None
        assert out_dir is not None
        artifact = variants_cfg[variant]["artifact"].format(
            version=module_cfg["version"],
            cli_version=module_cfg["cliVersion"],
        )
        out_zip = out_dir / artifact
        file_count = write_zip(staging, out_zip)
        verify_zip(out_zip, variant, module_cfg, variants_cfg)
        size = out_zip.stat().st_size
        digest = sha256_file(out_zip)
        label = variants_cfg[variant]["label"]
        print(f"OK [{label}] {out_zip}")
        print(f"  files : {file_count}")
        print(f"  size  : {size} bytes ({size / (1024 * 1024):.2f} MiB)")
        print(f"  sha256: {digest}")
        return out_zip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build ZIP modul Faa PyPatch (Built-in dan Single)."
    )
    parser.add_argument(
        "--variant",
        choices=("all", *VARIANT_ORDER),
        default="all",
        help="Varian yang dibangun (default: all)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Direktori output (default: dist/)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validasi config/source tanpa menulis ZIP",
    )
    args = parser.parse_args(argv)

    try:
        module_cfg, variants_cfg = load_config()
        cli_path = ROOT / module_cfg["cliEntry"]
        if not cli_path.is_file():
            fail(f"CLI tidak ditemukan: {cli_path}")
        cli_version = read_cli_version(cli_path)
        if cli_version != module_cfg["cliVersion"]:
            fail(
                f"versi CLI {cli_version} != cliVersion {module_cfg['cliVersion']} "
                "di build/config/module.json"
            )

        selected = VARIANT_ORDER if args.variant == "all" else (args.variant,)
        out_dir = (
            (args.output_dir if args.output_dir.is_absolute() else Path.cwd() / args.output_dir).resolve()
            if args.output_dir is not None
            else DEFAULT_DIST
        )
        if not args.check:
            out_dir.mkdir(parents=True, exist_ok=True)

        built: list[Path] = []
        for variant in selected:
            result = build_variant(
                variant,
                module_cfg,
                variants_cfg,
                None if args.check else out_dir,
                args.check,
            )
            if result is not None:
                built.append(result)
            elif args.check:
                label = variants_cfg[variant]["label"]
                print(f"OK [{label}] validasi source")

        if not args.check and built:
            sums = [
                f"{sha256_file(path)}  {path.name}"
                for path in built
            ]
            sums_path = out_dir / "SHA256SUMS.txt"
            sums_path.write_bytes(("\n".join(sums) + "\n").encode("utf-8"))
            print(f"SHA-256: {sums_path}")
    except BuildError as exc:
        print(f"BUILD ERROR: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"BUILD ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
