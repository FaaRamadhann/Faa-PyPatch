from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = PROJECT_ROOT / "build" / "build.py"
CONFIG_DIR = PROJECT_ROOT / "build" / "config"
MODULE_DIR = PROJECT_ROOT / "module"
FIXED_TIMESTAMP = (1980, 1, 1, 0, 0, 0)

BASE_FILES = {
    "LICENSE",
    "META-INF/com/google/android/update-binary",
    "META-INF/com/google/android/updater-script",
    "customize.sh",
    "module.prop",
    "system/bin/pypatch",
    "system/etc/faapypatch/pypatch.py",
    "system/etc/faapypatch/variant",
}
EXECUTABLE_FILES = {
    "META-INF/com/google/android/update-binary",
    "customize.sh",
    "system/bin/pypatch",
}
RUNTIME_REQUIRED = {
    "system/bin/faapypatch-python3.14",
    "system/lib64/faapypatch/libpython3.14.so",
    "system/lib64/faapypatch/lib/python3.14/build-details.json",
    "system/lib64/faapypatch/lib/python3.14/LICENSE.txt",
    "system/lib64/faapypatch/lib/python3.14/os.py",
    "system/lib64/faapypatch/lib/python3.14/hashlib.py",
    "system/lib64/faapypatch/lib/python3.14/hmac.py",
    "system/lib64/faapypatch/lib/python3.14/json/__init__.py",
    "system/lib64/faapypatch/lib/python3.14/zipfile/__init__.py",
    "system/lib64/faapypatch/lib/python3.14/pathlib/__init__.py",
    "system/lib64/faapypatch/lib/python3.14/encodings/__init__.py",
    "system/etc/faapypatch/runtime/NOTICE.txt",
    "system/etc/faapypatch/runtime/LICENSE-Magisk-Python.txt",
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def run_command(
    args: list[str],
    *,
    cwd: Path | str | None = None,
    env_overrides: dict[str, str | None] | None = None,
    timeout: int = 300,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if env_overrides:
        for key, value in env_overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd is not None else str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def find_shell() -> str | None:
    candidates: list[str] = []
    which_bash = shutil.which("bash")
    if which_bash and Path(which_bash).suffix.lower() != ".bat":
        candidates.append(which_bash)
    if os.name == "nt":
        for root in {
            os.environ.get("ProgramFiles", ""),
            os.environ.get("ProgramW6432", ""),
            os.environ.get("LOCALAPPDATA", ""),
        }:
            if root:
                candidates.append(str(Path(root) / "Git" / "bin" / "bash.exe"))
                candidates.append(str(Path(root) / "Programs" / "Git" / "bin" / "bash.exe"))
    else:
        for name in ("bash", "sh"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
        candidates.extend(["/bin/sh", "/bin/bash"])
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        path = Path(candidate)
        if path.is_file() and path.suffix.lower() not in {".bat", ".cmd"}:
            return str(path)
    return None


@pytest.fixture(scope="session")
def shell() -> str:
    found = find_shell()
    if not found:
        pytest.skip("POSIX shell (Git Bash / bash / sh) tidak tersedia di host")
    return found


@pytest.fixture(scope="session")
def built_dist(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("pypatch_dist")
    out_dir = base / "Dist With Spaces"
    out_dir.mkdir()
    proc = run_command(
        [sys.executable, str(BUILD_SCRIPT), "--output-dir", str(out_dir)],
        cwd=PROJECT_ROOT,
        timeout=300,
    )
    assert proc.returncode == 0, (
        f"build gagal ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    return out_dir


def artifact_names() -> dict[str, str]:
    module_cfg = read_json(CONFIG_DIR / "module.json")
    variants_cfg = read_json(CONFIG_DIR / "variants.json")
    return {
        variant: variants_cfg[variant]["artifact"].format(
            version=module_cfg["version"],
            cli_version=module_cfg["cliVersion"],
        )
        for variant in ("built-in", "single")
    }


def extract_zip(zip_path: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(dest)
    return dest


def test_module_and_cli_metadata_consistency() -> None:
    module_cfg = read_json(CONFIG_DIR / "module.json")
    variants_cfg = read_json(CONFIG_DIR / "variants.json")

    assert module_cfg == {
        "schema": 1,
        "id": "faapypatch",
        "name": "Faa PyPatch",
        "version": "1.0.0",
        "versionCode": 100,
        "author": "Faa Ramadhan",
        "cliVersion": "2.0.2",
        "cliEntry": "pypatch.py",
        "moduleCliPath": "system/etc/faapypatch/pypatch.py",
        "license": "MIT",
    }
    assert set(variants_cfg) == {"built-in", "single"}
    assert variants_cfg["built-in"]["artifact"] == "faa-pypatch_{version}_built-in.zip"
    assert variants_cfg["single"]["artifact"] == "faa-pypatch_{version}_single.zip"
    assert "Tanpa Python bundled" in variants_cfg["single"]["description"]
    assert "Python 3.14.7" in variants_cfg["built-in"]["description"]

    runtime = variants_cfg["built-in"]["runtime"]
    assert runtime["version"] == "3.14.7"
    assert runtime["abi"] == "arm64-v8a"
    assert runtime["elfMachine"] == 183
    assert runtime["python"] == "system/bin/faapypatch-python3.14"
    assert runtime["home"] == "system/lib64/faapypatch"
    assert runtime["stdlib"] == "lib/python3.14"
    assert "runtime" not in variants_cfg["single"]

    cli_text = (PROJECT_ROOT / "pypatch.py").read_text(encoding="utf-8")
    tree = ast.parse(cli_text, filename="pypatch.py", feature_version=(3, 10))
    versions = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    versions.append(ast.literal_eval(node.value))
    assert versions == ["2.0.2"]

    standalone = PROJECT_ROOT / "standalone_file" / "pypatch.py"
    assert standalone.is_file()
    assert standalone.read_bytes() == (PROJECT_ROOT / "pypatch.py").read_bytes()

    assert "from datetime import datetime, timezone" in cli_text
    assert "datetime.now(UTC)" not in cli_text
    assert cli_text.count("datetime.now(timezone.utc)") == 3

    license_text = (PROJECT_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("MIT License\n")
    assert "Copyright (c) 2026 Faa Ramadhan" in license_text
    assert "Permission is hereby granted" in license_text

    for name in ("README.md", "README_EN.md"):
        readme = (PROJECT_ROOT / name).read_text(encoding="utf-8")
        assert "standalone_file/pypatch.py" in readme
        assert "faa-pypatch_1.0.0_built-in.zip" in readme
        assert "faa-pypatch_1.0.0_single.zip" in readme
        assert "https://faaramadhann.github.io/Faa-PyPatch/" in readme
        assert "MIT" in readme


def test_standalone_cli_runs_without_module() -> None:
    proc = run_command(
        [sys.executable, str(PROJECT_ROOT / "standalone_file" / "pypatch.py"), "--version"],
        cwd=PROJECT_ROOT / "standalone_file",
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == "pypatch 2.0.2"
    assert proc.stderr == ""


def test_gitignore_does_not_hide_release_sources() -> None:
    if not (PROJECT_ROOT / ".git").exists() or not shutil.which("git"):
        pytest.skip("git repository tidak tersedia")
    protected = [
        "build/build.py",
        "build/config/module.json",
        "build/config/variants.json",
        "module/common/customize.sh",
        "module/common/system/bin/pypatch",
        "module/built-in/system/bin/faapypatch-python3.14",
        "module/built-in/system/lib64/faapypatch/lib/python3.14/venv/__init__.py",
        "module/single/system/etc/faapypatch/variant",
        "docs/index.html",
        "docs/en/index.html",
        "standalone_file/pypatch.py",
        "tests/test_module_packaging.py",
        "README.md",
        "README_EN.md",
        "LICENSE",
    ]
    proc = subprocess.run(
        ["git", "check-ignore", "--stdin"],
        cwd=str(PROJECT_ROOT),
        input="\n".join(protected).encode("utf-8"),
        capture_output=True,
        text=False,
        check=False,
    )
    ignored = [
        chunk.decode("utf-8").strip()
        for chunk in proc.stdout.split(b"\n")
        if chunk.strip()
    ]
    assert ignored == [], f"source rilis ikut ter-ignore: {ignored}"

    for artifact in ("dist/faa-pypatch_1.0.0_single.zip", "tests/__pycache__/x.pyc", "backup_001/x"):
        check = subprocess.run(
            ["git", "check-ignore", "-q", artifact],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        assert check.returncode == 0, f"artefak generated tidak ter-ignore: {artifact}"


def test_gitattributes_line_endings_and_binaries() -> None:
    if not (PROJECT_ROOT / ".git").exists() or not shutil.which("git"):
        pytest.skip("git repository tidak tersedia")
    attrs = [
        "module/common/customize.sh",
        "module/common/system/bin/pypatch",
        "module/common/META-INF/com/google/android/update-binary",
        "docs/index.html",
        "build/build.py",
        "tests/example.bat",
        "module/built-in/system/bin/faapypatch-python3.14",
        "module/built-in/system/lib64/faapypatch/libpython3.14.so",
    ]
    proc = subprocess.run(
        ["git", "check-attr", "--stdin", "text", "eol", "binary"],
        cwd=str(PROJECT_ROOT),
        input="\n".join(attrs).encode("utf-8"),
        capture_output=True,
        text=False,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    rows: dict[str, dict[str, str]] = {}
    for line in proc.stdout.decode("utf-8").splitlines():
        path, attr, value = line.split(": ", 2)
        rows.setdefault(path, {})[attr] = value

    for path in attrs[:5]:
        if path.endswith(".bat"):
            assert rows[path].get("eol") == "crlf"
        else:
            assert rows[path].get("eol") == "lf", path
    assert rows["tests/example.bat"].get("eol") == "crlf"
    assert rows["module/built-in/system/bin/faapypatch-python3.14"].get("binary") == "set"
    assert rows["module/built-in/system/lib64/faapypatch/libpython3.14.so"].get("binary") == "set"


def test_build_check_mode_validates_without_writing(tmp_path: Path) -> None:
    out_dir = tmp_path / "must not be created"
    proc = run_command(
        [sys.executable, str(BUILD_SCRIPT), "--check", "--output-dir", str(out_dir)],
        cwd=PROJECT_ROOT,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "OK [Built-in] validasi source" in proc.stdout
    assert "OK [Single] validasi source" in proc.stdout
    assert not out_dir.exists()

    single_only = run_command(
        [sys.executable, str(BUILD_SCRIPT), "--check", "--variant", "single"],
        cwd=PROJECT_ROOT,
    )
    assert single_only.returncode == 0, single_only.stderr
    assert "OK [Single] validasi source" in single_only.stdout
    assert "Built-in" not in single_only.stdout


def test_build_artifacts_checksums_and_structure(built_dist: Path) -> None:
    names = artifact_names()
    built_in_zip = built_dist / names["built-in"]
    single_zip = built_dist / names["single"]
    assert built_in_zip.is_file()
    assert single_zip.is_file()
    assert sorted(p.name for p in built_dist.glob("*.zip")) == sorted(names.values())

    assert single_zip.stat().st_size < 512 * 1024
    assert built_in_zip.stat().st_size > 5 * 1024 * 1024
    assert built_in_zip.stat().st_size > single_zip.stat().st_size

    sums_path = built_dist / "SHA256SUMS.txt"
    assert sums_path.is_file()
    sums_text = sums_path.read_text(encoding="utf-8")
    assert "\r" not in sums_text
    sums_rows = [line.split("  ", 1) for line in sums_text.splitlines()]
    assert len(sums_rows) == 2
    assert [row[1] for row in sums_rows] == [names["built-in"], names["single"]]
    for digest, name in sums_rows:
        assert digest == sha256_file(built_dist / name)

    module_cfg = read_json(CONFIG_DIR / "module.json")
    variants_cfg = read_json(CONFIG_DIR / "variants.json")
    cli_bytes = (PROJECT_ROOT / "pypatch.py").read_bytes()
    standalone_bytes = (PROJECT_ROOT / "standalone_file" / "pypatch.py").read_bytes()
    license_bytes = (PROJECT_ROOT / "LICENSE").read_bytes()
    launcher_bytes = (MODULE_DIR / "common" / "system" / "bin" / "pypatch").read_bytes()
    customize_bytes = (MODULE_DIR / "common" / "customize.sh").read_bytes()

    for variant, zip_path in (("built-in", built_in_zip), ("single", single_zip)):
        with zipfile.ZipFile(zip_path) as archive:
            assert archive.testzip() is None
            infos = archive.infolist()
            entry_names = [info.filename for info in infos]
            assert len(entry_names) == len(set(entry_names))
            assert entry_names == sorted(entry_names)

            regular: dict[str, zipfile.ZipInfo] = {}
            for info in infos:
                name = info.filename
                stripped = name[:-1] if info.is_dir() else name
                assert not name.startswith("/")
                assert "\\" not in name
                assert ":" not in stripped
                assert all(part not in {"", ".", ".."} for part in stripped.split("/"))
                assert info.create_system == 3
                assert info.date_time == FIXED_TIMESTAMP
                assert info.compress_type == zipfile.ZIP_DEFLATED
                raw_mode = info.external_attr >> 16
                if info.is_dir():
                    assert stat.S_ISDIR(raw_mode), name
                    assert raw_mode & 0o7777 == 0o755, name
                else:
                    assert stat.S_ISREG(raw_mode), name
                    regular[name] = info
                    expected_mode = 0o755 if (
                        name in EXECUTABLE_FILES or name.startswith("system/bin/")
                    ) else 0o644
                    assert raw_mode & 0o7777 == expected_mode, name

            assert BASE_FILES <= set(regular)
            assert "system/bin/python3" not in regular
            for name in regular:
                assert not any(
                    part in {"__pycache__", ".git", ".pytest_cache", ".ruff_cache"}
                    for part in name.split("/")
                )
                assert not name.endswith((".pyc", ".pyo", ".log", ".tmp", ".bak"))
                assert Path(name).name not in {
                    "README.md",
                    "README_EN.md",
                    "requirements-dev.txt",
                    ".gitignore",
                    ".gitattributes",
                }
                assert Path(name).name not in {"service.sh", "post-fs-data.sh", "action.sh"}
                top = name.split("/", 1)[0]
                assert top in {"LICENSE", "module.prop", "customize.sh", "META-INF", "system"}
                if top == "system":
                    assert name.startswith(("system/bin/", "system/etc/faapypatch/")) or (
                        variant == "built-in" and name.startswith("system/lib64/faapypatch/")
                    ), name

            prop_raw = archive.read("module.prop")
            assert b"\r" not in prop_raw
            assert prop_raw.endswith(b"\n")
            prop_lines = prop_raw.decode("utf-8").splitlines()
            description = variants_cfg[variant]["description"].format(
                version=module_cfg["version"],
                cli_version=module_cfg["cliVersion"],
            )
            assert prop_lines == [
                "id=faapypatch",
                "name=Faa PyPatch",
                "version=1.0.0",
                "versionCode=100",
                "author=Faa Ramadhan",
                f"description={description}",
            ]

            variant_text = archive.read("system/etc/faapypatch/variant").decode("utf-8")
            assert variant_text.startswith(f"variant={variant}\n")
            assert b"\r" not in archive.read("system/etc/faapypatch/variant")

            assert archive.read("LICENSE") == license_bytes
            assert archive.read("system/etc/faapypatch/pypatch.py") == cli_bytes
            assert archive.read("system/etc/faapypatch/pypatch.py") == standalone_bytes
            assert archive.read("system/bin/pypatch") == launcher_bytes
            assert archive.read("customize.sh") == customize_bytes
            for name in regular:
                if name.endswith((".sh", ".py", ".prop", ".txt", ".json", "variant")) or name in {
                    "LICENSE",
                    "system/bin/pypatch",
                }:
                    assert b"\r\n" not in archive.read(name), f"CRLF di {variant}:{name}"

            if variant == "single":
                assert set(regular) == BASE_FILES
                for name in regular:
                    assert not name.startswith("system/lib64/")
                    assert "runtime" not in name
                    assert "faapypatch-python" not in name
                assert not any(info.filename.startswith("system/lib64/") for info in infos)
            else:
                assert RUNTIME_REQUIRED <= set(regular)
                assert len(regular) > 600

                interpreter = archive.read("system/bin/faapypatch-python3.14")
                assert interpreter[:4] == b"\x7fELF"
                assert interpreter[4] == 2
                assert interpreter[5] == 1
                assert int.from_bytes(interpreter[18:20], "little") == 183
                assert b"/system/bin/linker64" in interpreter

                libpython = archive.read("system/lib64/faapypatch/libpython3.14.so")
                assert libpython[:4] == b"\x7fELF"
                assert int.from_bytes(libpython[18:20], "little") == 183
                details = json.loads(
                    archive.read(
                        "system/lib64/faapypatch/lib/python3.14/build-details.json"
                    ).decode("utf-8")
                )
                info = details["language"]["version_info"]
                assert (info["major"], info["minor"], info["micro"]) == (3, 14, 7)
                assert "android" in details["platform"].lower()
                assert "arm64" in details["platform"].lower()

                dynload = [
                    name
                    for name in regular
                    if name.startswith(
                        "system/lib64/faapypatch/lib/python3.14/lib-dynload/"
                    )
                ]
                assert any(Path(name).name.startswith("zlib") and name.endswith(".so") for name in dynload)
                assert any(
                    Path(name).name.startswith("_hashlib") and name.endswith(".so")
                    for name in dynload
                )
                notice = archive.read("system/etc/faapypatch/runtime/NOTICE.txt").decode("utf-8")
                assert "Python 3.14.7" in notice
                assert "PSF License" in notice
                credit = archive.read(
                    "system/etc/faapypatch/runtime/LICENSE-Magisk-Python.txt"
                ).decode("utf-8")
                assert "MIT License" in credit
                assert "Faa Ramadhan" in credit


def test_build_is_reproducible_and_variant_selectable(
    built_dist: Path,
    tmp_path: Path,
) -> None:
    names = artifact_names()
    second = tmp_path / "Second Build With Spaces"
    second.mkdir()
    proc = run_command(
        [sys.executable, str(BUILD_SCRIPT), "--output-dir", str(second)],
        cwd=PROJECT_ROOT,
        timeout=300,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    for name in (*names.values(), "SHA256SUMS.txt"):
        assert (second / name).read_bytes() == (built_dist / name).read_bytes(), name

    single_only_dir = tmp_path / "Single Only"
    single_only_dir.mkdir()
    proc = run_command(
        [
            sys.executable,
            str(BUILD_SCRIPT),
            "--variant",
            "single",
            "--output-dir",
            str(single_only_dir),
        ],
        cwd=PROJECT_ROOT,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert sorted(p.name for p in single_only_dir.iterdir()) == sorted(
        ["SHA256SUMS.txt", names["single"]]
    )
    sums = (single_only_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    assert sums == [f"{sha256_file(single_only_dir / names['single'])}  {names['single']}"]


def test_extract_install_and_uninstall_in_path_with_spaces(
    built_dist: Path,
    tmp_path: Path,
) -> None:
    names = artifact_names()
    source_zip = built_dist / names["single"]
    assert source_zip.is_file()

    install_parent = tmp_path / "Install Dir With Spaces"
    install_parent.mkdir()
    modpath = extract_zip(source_zip, install_parent / "faapypatch")
    before_parent_entries = {p.name for p in install_parent.iterdir()}
    assert before_parent_entries == {"faapypatch"}
    assert (modpath / "module.prop").is_file()
    assert (modpath / "customize.sh").is_file()
    assert (modpath / "system/bin/pypatch").is_file()
    assert (modpath / "system/etc/faapypatch/pypatch.py").is_file()
    assert (modpath / "system/etc/faapypatch/variant").read_text(encoding="utf-8").startswith(
        "variant=single\n"
    )
    assert not (modpath / "system/lib64").exists()
    extracted_files = sorted(p.relative_to(modpath).as_posix() for p in modpath.rglob("*") if p.is_file())
    with zipfile.ZipFile(source_zip) as archive:
        zip_files = sorted(info.filename for info in archive.infolist() if not info.is_dir())
    assert extracted_files == zip_files
    assert not any(
        part in {"__pycache__", ".git", ".pytest_cache"} for p in modpath.rglob("*") for part in p.parts
    )

    shutil.rmtree(modpath)
    assert not modpath.exists()
    assert {p.name for p in install_parent.iterdir()} == set()


def test_metadata_validation_rejects_invalid_config() -> None:
    spec = importlib.util.spec_from_file_location("faapypatch_build_module", BUILD_SCRIPT)
    assert spec is not None and spec.loader is not None
    build_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_mod)

    module_cfg = read_json(CONFIG_DIR / "module.json")
    variants_cfg = read_json(CONFIG_DIR / "variants.json")

    def copy_configs() -> tuple[dict, dict]:
        return json.loads(json.dumps(module_cfg)), json.loads(json.dumps(variants_cfg))

    def expect_invalid(modifications) -> None:
        mod, var = copy_configs()
        modifications(mod, var)
        with pytest.raises(build_mod.BuildError):
            build_mod.validate_metadata(mod, var)

    expect_invalid(lambda mod, var: mod.update(version="1.0"))
    expect_invalid(lambda mod, var: mod.update(version="01.0.0"))
    expect_invalid(lambda mod, var: mod.update(versionCode=0))
    expect_invalid(lambda mod, var: mod.update(versionCode=True))
    expect_invalid(lambda mod, var: mod.update(id="Bad ID"))
    expect_invalid(lambda mod, var: mod.update(cliVersion="2.1"))
    expect_invalid(lambda mod, var: mod.update(moduleCliPath="/system/etc/x.py"))
    expect_invalid(lambda mod, var: var.pop("single"))
    expect_invalid(lambda mod, var: var.update(extra={}))
    expect_invalid(lambda mod, var: var["single"].update(runtime={}))
    expect_invalid(lambda mod, var: var["single"].update(artifact="single.zip"))
    expect_invalid(lambda mod, var: var["single"].update(artifact="../escape_{version}.zip"))
    expect_invalid(lambda mod, var: var["built-in"].update(artifact="pypatch_{version}.tar"))
    expect_invalid(lambda mod, var: var["built-in"]["runtime"].update(elfMachine=62))
    expect_invalid(lambda mod, var: var["built-in"]["runtime"].update(version="3.14"))
    expect_invalid(lambda mod, var: var["built-in"]["runtime"].update(home="system/lib64/other"))
    expect_invalid(lambda mod, var: var["single"].update(description=""))

    mod, var = copy_configs()
    rendered = build_mod.render_module_prop(mod, var, "single")
    assert rendered.endswith("\n") and "\r" not in rendered
    lines = rendered.splitlines()
    assert lines[0] == "id=faapypatch"
    assert "description=" + var["single"]["description"].format(
        version="1.0.0", cli_version="2.0.2"
    ) in lines


def test_module_sources_are_clean_and_have_no_empty_or_dev_dirs() -> None:
    assert MODULE_DIR.is_dir()
    files: list[Path] = []
    for path in sorted(MODULE_DIR.rglob("*")):
        rel = path.relative_to(MODULE_DIR)
        assert not path.is_symlink(), rel
        if path.is_dir():
            assert any(path.iterdir()), f"direktori kosong: {rel}"
            assert not any(
                part in {"__pycache__", ".pytest_cache", ".ruff_cache", ".git"}
                for part in rel.parts
            )
        else:
            assert path.is_file(), rel
            files.append(path)
            assert path.name not in {
                "service.sh",
                "post-fs-data.sh",
                "action.sh",
                "uninstall.sh",
                ".gitignore",
                ".gitattributes",
                "README.md",
                "README_EN.md",
            }
            if path.suffix.lower() in {".pyc", ".pyo", ".log", ".tmp", ".bak"}:
                raise AssertionError(f"artefak dev/cache di module: {rel}")

    assert files
    scripts = [
        MODULE_DIR / "common" / "customize.sh",
        MODULE_DIR / "common" / "system" / "bin" / "pypatch",
        MODULE_DIR / "common" / "META-INF" / "com" / "google" / "android" / "update-binary",
        MODULE_DIR / "common" / "META-INF" / "com" / "google" / "android" / "updater-script",
    ]
    for script in scripts[:3]:
        data = script.read_bytes()
        assert b"\r" not in data, script
        assert data.startswith(b"#!/"), script
    assert scripts[0].read_bytes().startswith(b"#!/system/bin/sh\n")
    assert scripts[1].read_bytes().startswith(b"#!/system/bin/sh\n")
    updater_script = scripts[3].read_bytes()
    assert b"\r" not in updater_script
    assert updater_script == b"#MAGISK\n"

    # Packaged runtime must not leak into the single overlay or common layer.
    assert not (MODULE_DIR / "common" / "system" / "lib64").exists()
    assert not (MODULE_DIR / "common" / "system" / "bin" / "faapypatch-python3.14").exists()
    assert not (MODULE_DIR / "single" / "system" / "lib64").exists()
    assert (MODULE_DIR / "built-in" / "system" / "etc" / "faapypatch" / "runtime" / "NOTICE.txt").is_file()


def test_customize_single_extracted_zip(shell: str, built_dist: Path, tmp_path: Path) -> None:
    names = artifact_names()
    modpath = extract_zip(built_dist / names["single"], tmp_path / "Mod Path With Spaces" / "faapypatch")
    fake_bin = tmp_path / "Fake Bin With Spaces"
    fake_bin.mkdir()
    fake_py = fake_bin / "python3"
    fake_py.write_bytes(
        b"#!/bin/sh\necho 'pypatch 2.0.2'\nexit 0\n"
    )
    fake_py.chmod(0o755)

    parent = modpath.parent
    sentinel = parent / "sentinel outside module.txt"
    sentinel.write_text("keep\n", encoding="utf-8")
    before = {p.name for p in parent.iterdir()}

    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    env["MODPATH"] = modpath.as_posix()
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    proc = subprocess.run(
        [shell, (modpath / "customize.sh").as_posix()],
        cwd=str(modpath),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    output = proc.stdout + proc.stderr
    assert proc.returncode == 0, output
    assert "Faa PyPatch v1.0.0" in output
    assert "varian: single" in output
    assert "PyPatch CLI: pypatch 2.0.2" in output
    assert "Instalasi selesai" in output
    assert "Tidak ada patching otomatis atau service boot" in output
    assert sentinel.read_text(encoding="utf-8") == "keep\n"
    after = {p.name for p in parent.iterdir()}
    assert after == before
    assert not (modpath / "service.sh").exists()
    assert not (modpath / "post-fs-data.sh").exists()


def test_customize_single_without_external_python(shell: str, built_dist: Path, tmp_path: Path) -> None:
    names = artifact_names()
    modpath = extract_zip(built_dist / names["single"], tmp_path / "Single Missing Py" / "faapypatch")
    empty_bin = tmp_path / "Empty Path Dir"
    empty_bin.mkdir()
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    env["MODPATH"] = modpath.as_posix()
    env["PATH"] = str(empty_bin)

    # Ensure the test host cannot accidentally expose a Python through PATH.
    probe = subprocess.run(
        [shell, "--noprofile", "--norc", "-c", "command -v python3 >/dev/null 2>&1 || command -v python >/dev/null 2>&1"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0:
        pytest.skip("host shell tetap menemukan Python walau PATH dikosongkan")

    proc = subprocess.run(
        [shell, (modpath / "customize.sh").as_posix()],
        cwd=str(modpath),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    output = proc.stdout + proc.stderr
    assert proc.returncode == 0, output
    assert "varian: single" in output
    assert "belum ada modul Python luar" in output or "python3/python belum aktif" in output
    assert "faa-python" in output or "faapython" in output
    assert "Instalasi selesai" in output


def make_builtin_customize_tree(dest: Path) -> Path:
    common = MODULE_DIR / "common"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(common / "customize.sh", dest / "customize.sh")
    (dest / "system/bin").mkdir(parents=True)
    (dest / "system/etc/faapypatch").mkdir(parents=True)
    (dest / "system/lib64/faapypatch/lib/python3.14/lib-dynload").mkdir(parents=True)
    (dest / "module.prop").write_bytes(
        b"id=faapypatch\nname=Faa PyPatch\nversion=1.0.0\nversionCode=100\n"
        b"author=Faa Ramadhan\ndescription=test\n"
    )
    (dest / "system/etc/faapypatch/variant").write_bytes(b"variant=built-in\n")
    (dest / "system/etc/faapypatch/pypatch.py").write_bytes(
        (PROJECT_ROOT / "pypatch.py").read_bytes()
    )
    (dest / "system/lib64/faapypatch/libpython3.14.so").write_bytes(b"placeholder")
    fake = dest / "system/bin/faapypatch-python3.14"
    fake.write_bytes(
        b"#!/bin/sh\n"
        b"if [ \"$1\" = \"-c\" ]; then\n"
        b"  echo '3.14.7'\n"
        b"  exit 0\n"
        b"fi\n"
        b"echo 'pypatch 2.0.2'\n"
        b"exit 0\n"
    )
    fake.chmod(0o755)
    cli = dest / "customize.sh"
    cli.chmod(0o755)
    return dest


def test_customize_builtin_success_and_missing_runtime(
    shell: str,
    tmp_path: Path,
) -> None:
    modpath = make_builtin_customize_tree(tmp_path / "Built In Mod With Spaces")
    parent = modpath.parent
    before = {p.name for p in parent.iterdir()}
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    env["MODPATH"] = modpath.as_posix()
    proc = subprocess.run(
        [shell, (modpath / "customize.sh").as_posix()],
        cwd=str(modpath),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    output = proc.stdout + proc.stderr
    assert proc.returncode == 0, output
    assert "varian: built-in" in output
    assert "Runtime: Python 3.14.7" in output
    assert "PyPatch CLI: pypatch 2.0.2" in output
    assert "OK: modul siap dipakai" in output
    assert {p.name for p in parent.iterdir()} == before

    broken = make_builtin_customize_tree(tmp_path / "Broken Built In Mod")
    shutil.rmtree(broken / "system/lib64/faapypatch/lib/python3.14/lib-dynload")
    env["MODPATH"] = broken.as_posix()
    proc = subprocess.run(
        [shell, (broken / "customize.sh").as_posix()],
        cwd=str(broken),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    output = proc.stdout + proc.stderr
    assert proc.returncode == 1, output
    assert "runtime Python 3.14.7 bundled tidak lengkap" in output
    assert "Reinstall ZIP faa-pypatch varian Built-in" in output
