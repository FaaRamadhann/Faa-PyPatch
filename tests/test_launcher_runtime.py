from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = PROJECT_ROOT / "build" / "build.py"
MODULE_COMMON = PROJECT_ROOT / "module" / "common"
REAL_PYTHON = Path(sys.executable).as_posix()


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
def single_zip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("single_artifact")
    out_dir = base / "Build Output With Spaces"
    out_dir.mkdir()
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--variant", "single", "--output-dir", str(out_dir)],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    artifact = out_dir / "faa-pypatch_1.0.0_single.zip"
    assert artifact.is_file()
    return artifact


def extract_single(zip_path: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(dest)
    return dest


def write_executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))
    path.chmod(0o755)
    return path


def base_env(**overrides: str | None) -> dict[str, str]:
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    for key in (
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "PYTHONNOUSERSITE",
        "PYTHONDONTWRITEBYTECODE",
    ):
        env.pop(key, None)
    env.pop("LD_LIBRARY_PATH", None)
    for key, value in overrides.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return env


def run_launcher(
    launcher: Path,
    args: list[str],
    *,
    shell: str,
    env: dict[str, str],
    cwd: Path,
    timeout: int = 60,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [shell, launcher.as_posix(), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def make_wrapper_python(path: Path, delegating_to: str = REAL_PYTHON) -> Path:
    return write_executable(
        path,
        f"#!/bin/sh\nexec \"{delegating_to}\" \"$@\"\n",
    )


def test_single_launcher_runs_real_cli_and_preserves_args(
    shell: str,
    single_zip: Path,
    tmp_path: Path,
) -> None:
    modpath = extract_single(single_zip, tmp_path / "Single Module With Spaces" / "faapypatch")
    launcher = modpath / "system" / "bin" / "pypatch"
    wrapper_bin = tmp_path / "Python Wrapper With Spaces"
    make_wrapper_python(wrapper_bin / "python3")
    other_cwd = tmp_path / "Different Working Directory"
    other_cwd.mkdir()

    env = base_env(
        PATH=str(wrapper_bin) + os.pathsep + os.environ.get("PATH", ""),
        PYTHONPATH="/should/be/unset",
        PYTHONSTARTUP="/should/be/unset.py",
        PYTHONNOUSERSITE="0",
        PYTHONDONTWRITEBYTECODE="0",
    )

    version = run_launcher(launcher, ["--version"], shell=shell, env=env, cwd=other_cwd)
    assert version.returncode == 0, version.stderr
    assert version.stdout.strip() == "pypatch 2.0.2"
    assert version.stderr == ""

    # Invoking from a terminal PATH gives /system/bin/pypatch as argv[0]; using
    # the module path directly must resolve relative to the script location.
    relative = subprocess.run(
        [shell, "./system/bin/pypatch", "--help"],
        cwd=str(modpath),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert relative.returncode == 0, relative.stderr
    assert "usage: pypatch" in relative.stdout
    assert relative.stderr == ""

    invalid = run_launcher(
        launcher,
        ["--definitely-not-a-valid-option"],
        shell=shell,
        env=env,
        cwd=other_cwd,
    )
    assert invalid.returncode == 2
    assert "usage: pypatch" in invalid.stderr
    assert invalid.stdout == ""

    project = tmp_path / "Project Folder With Spaces"
    project.mkdir()
    target = project / "hello world.txt"
    target.write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    patch_dir = tmp_path / "Patch Folder With Spaces"
    patch_dir.mkdir()
    patch_file = patch_dir / "change line.pypatch"
    patch_file.write_text(
        "# pypatch v1\n"
        "--- hello world.txt\n"
        "+++ hello world.txt\n"
        "2- beta\n"
        "2+ BETA\n",
        encoding="utf-8",
    )

    check = run_launcher(
        launcher,
        ["check", patch_file.as_posix(), "-d", project.as_posix()],
        shell=shell,
        env=env,
        cwd=other_cwd,
    )
    assert check.returncode == 0, check.stdout + check.stderr
    assert target.read_text(encoding="utf-8") == "alpha\nbeta\ngamma\n"

    apply = run_launcher(
        launcher,
        ["apply", patch_file.as_posix(), "-d", project.as_posix()],
        shell=shell,
        env=env,
        cwd=project,
    )
    assert apply.returncode == 0, apply.stdout + apply.stderr
    assert target.read_text(encoding="utf-8") == "alpha\nBETA\ngamma\n"
    backups = list((project / ".pypatch-backup").glob("backup_*"))
    assert len(backups) == 1

    undo = run_launcher(
        launcher,
        ["undo", "latest"],
        shell=shell,
        env=env,
        cwd=project,
    )
    assert undo.returncode == 0, undo.stdout + undo.stderr
    assert target.read_text(encoding="utf-8") == "alpha\nbeta\ngamma\n"


def test_single_launcher_rejects_old_and_incomplete_python(
    shell: str,
    single_zip: Path,
    tmp_path: Path,
) -> None:
    modpath = extract_single(single_zip, tmp_path / "Single Broken Candidates" / "faapypatch")
    launcher = modpath / "system" / "bin" / "pypatch"
    wrapper_bin = tmp_path / "Fake Python Bin"
    write_executable(
        wrapper_bin / "python3",
        "#!/bin/sh\n"
        "echo 'butuh Python 3.10+, ditemukan 3.9.0' >&2\n"
        "exit 3\n",
    )
    write_executable(
        wrapper_bin / "python",
        "#!/bin/sh\n"
        "echo 'standard library tidak lengkap: zlib (ImportError)' >&2\n"
        "exit 4\n",
    )
    env = base_env(PATH=str(wrapper_bin) + os.pathsep + os.environ.get("PATH", ""))
    proc = run_launcher(launcher, ["--version"], shell=shell, env=env, cwd=tmp_path)
    assert proc.returncode == 127
    assert proc.stdout == ""
    assert "Peringatan: kandidat python3" in proc.stderr
    assert "3.9.0" in proc.stderr
    assert "Peringatan: kandidat python" in proc.stderr
    assert "standard library tidak lengkap: zlib (ImportError)" in proc.stderr
    assert "ERROR: Python 3.10+ dengan standard library lengkap tidak ditemukan" in proc.stderr
    assert "faapython" in proc.stderr
    assert "faapythn" in proc.stderr
    candidate_lines = [line for line in proc.stderr.splitlines() if line.strip().startswith("- python")]
    assert len(candidate_lines) == 2, proc.stderr
    assert "pypatch 2.0.2" not in proc.stdout


def test_single_launcher_uses_valid_second_candidate_after_rejection(
    shell: str,
    single_zip: Path,
    tmp_path: Path,
) -> None:
    modpath = extract_single(single_zip, tmp_path / "Single Fallback" / "faapypatch")
    launcher = modpath / "system" / "bin" / "pypatch"
    wrapper_bin = tmp_path / "Mixed Python Bin"
    write_executable(
        wrapper_bin / "python3",
        "#!/bin/sh\n"
        "echo 'butuh Python 3.10+, ditemukan 3.8.0' >&2\n"
        "exit 3\n",
    )
    make_wrapper_python(wrapper_bin / "python")
    env = base_env(PATH=str(wrapper_bin) + os.pathsep + os.environ.get("PATH", ""))
    proc = run_launcher(launcher, ["--version"], shell=shell, env=env, cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "pypatch 2.0.2"
    assert "Peringatan: kandidat python3" in proc.stderr
    assert "3.8.0" in proc.stderr
    assert "ERROR:" not in proc.stderr


def test_single_launcher_without_any_python(shell: str, single_zip: Path, tmp_path: Path) -> None:
    modpath = extract_single(single_zip, tmp_path / "Single No Python" / "faapypatch")
    launcher = modpath / "system" / "bin" / "pypatch"
    empty_bin = tmp_path / "Empty Path Bin"
    empty_bin.mkdir()
    env = base_env(PATH=str(empty_bin))
    probe = subprocess.run(
        [shell, "--noprofile", "--norc", "-c", "command -v python3 >/dev/null 2>&1 || command -v python >/dev/null 2>&1"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0:
        pytest.skip("host shell tetap menemukan Python walau PATH dikosongkan")

    proc = run_launcher(launcher, ["--version"], shell=shell, env=env, cwd=tmp_path)
    assert proc.returncode == 127
    assert proc.stdout == ""
    assert "ERROR: Python 3.10+ dengan standard library lengkap tidak ditemukan" in proc.stderr
    assert "faapython" in proc.stderr
    assert "faapythn" in proc.stderr
    assert "Kandidat yang diperiksa" not in proc.stderr
    assert "Peringatan: kandidat" not in proc.stderr


def make_builtin_tree(root: Path) -> Path:
    (root / "system" / "bin").mkdir(parents=True)
    (root / "system" / "etc" / "faapypatch").mkdir(parents=True)
    (root / "system" / "lib64" / "faapypatch" / "lib" / "python3.14" / "lib-dynload").mkdir(
        parents=True
    )
    shutil.copyfile(
        MODULE_COMMON / "system" / "bin" / "pypatch",
        root / "system" / "bin" / "pypatch",
    )
    shutil.copyfile(
        PROJECT_ROOT / "pypatch.py",
        root / "system" / "etc" / "faapypatch" / "pypatch.py",
    )
    (root / "system" / "etc" / "faapypatch" / "variant").write_bytes(b"variant=built-in\n")

    home = root / "system" / "lib64" / "faapypatch"
    (home / "libpython3.14.so").write_bytes(b"placeholder")
    stdlib = home / "lib" / "python3.14"
    for rel in (
        "os.py",
        "hashlib.py",
        "hmac.py",
        "json/__init__.py",
        "zipfile/__init__.py",
        "pathlib/__init__.py",
        "encodings/__init__.py",
    ):
        target = stdlib / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"# placeholder\n")
    (stdlib / "lib-dynload" / "zlib.cpython-314-aarch64-linux-android.so").write_bytes(b"placeholder")

    interpreter = root / "system" / "bin" / "faapypatch-python3.14"
    write_executable(
        interpreter,
        "#!/bin/sh\n"
        "fail() { echo \"FAKE_PYTHON_FAIL: $1\" >&2; exit 90; }\n"
        "case \"${PYTHONHOME:-}\" in\n"
        "  */system/lib64/faapypatch) ;;\n"
        "  *) fail \"PYTHONHOME=${PYTHONHOME:-}\" ;;\n"
        "esac\n"
        "PREFIX=\"${PYTHONHOME%/lib64/faapypatch}\"\n"
        "EXPECTED_CLI=\"$PREFIX/etc/faapypatch/pypatch.py\"\n"
        "EXPECTED_DYN=\"$PYTHONHOME/lib/python3.14/lib-dynload\"\n"
        "if [ -n \"${FAKE_OLD_LD+x}\" ]; then\n"
        "  [ \"${LD_LIBRARY_PATH:-}\" = \"$EXPECTED_DYN:$PYTHONHOME:$FAKE_OLD_LD\" ] || fail \"LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-}\"\n"
        "else\n"
        "  [ \"${LD_LIBRARY_PATH:-}\" = \"$EXPECTED_DYN:$PYTHONHOME\" ] || fail \"LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-}\"\n"
        "fi\n"
        "[ \"${PYTHONNOUSERSITE:-}\" = \"1\" ] || fail \"PYTHONNOUSERSITE=${PYTHONNOUSERSITE:-}\"\n"
        "[ \"${PYTHONDONTWRITEBYTECODE:-}\" = \"1\" ] || fail \"PYTHONDONTWRITEBYTECODE=${PYTHONDONTWRITEBYTECODE:-}\"\n"
        "[ -z \"${PYTHONPATH+x}\" ] || fail \"PYTHONPATH=$PYTHONPATH\"\n"
        "[ -z \"${PYTHONSTARTUP+x}\" ] || fail \"PYTHONSTARTUP=$PYTHONSTARTUP\"\n"
        "[ \"$1\" = \"$EXPECTED_CLI\" ] || fail \"CLI=$1 expected=$EXPECTED_CLI\"\n"
        "unset PYTHONHOME LD_LIBRARY_PATH FAKE_OLD_LD\n"
        f"exec \"{REAL_PYTHON}\" \"$@\"\n",
    )
    return root


def test_builtin_launcher_uses_private_runtime_env_and_paths(
    shell: str,
    tmp_path: Path,
) -> None:
    root = make_builtin_tree(tmp_path / "Built In Module With Spaces")
    launcher = root / "system" / "bin" / "pypatch"
    other_cwd = tmp_path / "Another Working Directory"
    other_cwd.mkdir()
    trap_bin = tmp_path / "Trap External Python"
    marker = tmp_path / "external-python-used.marker"
    trap = "#!/bin/sh\necho used > \"$TRAP_MARKER\"\nexit 99\n"
    write_executable(trap_bin / "python3", trap)
    write_executable(trap_bin / "python", trap)

    env = base_env(
        PATH=str(trap_bin) + os.pathsep + os.environ.get("PATH", ""),
        TRAP_MARKER=marker.as_posix(),
        PYTHONPATH="/must/be/unset",
        PYTHONSTARTUP="/must/be/unset.py",
        PYTHONNOUSERSITE="0",
        PYTHONDONTWRITEBYTECODE="0",
    )

    proc = run_launcher(launcher, ["--version"], shell=shell, env=env, cwd=other_cwd)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "pypatch 2.0.2"
    assert proc.stderr == ""
    assert not marker.exists()

    relative = subprocess.run(
        [shell, "./system/bin/pypatch", "--help"],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert relative.returncode == 0, relative.stderr
    assert "usage: pypatch" in relative.stdout
    assert relative.stderr == ""
    assert not marker.exists()

    old_ld = "/existing/loader path"
    env_with_old = dict(env)
    env_with_old["LD_LIBRARY_PATH"] = old_ld
    env_with_old["FAKE_OLD_LD"] = old_ld
    appended = run_launcher(
        launcher,
        ["--version"],
        shell=shell,
        env=env_with_old,
        cwd=other_cwd,
    )
    assert appended.returncode == 0, appended.stderr
    assert appended.stdout.strip() == "pypatch 2.0.2"
    assert not marker.exists()


@pytest.mark.parametrize(
    "broken",
    [
        "no-interpreter",
        "no-libpython",
        "no-stdlib",
        "no-dynload",
        "no-os",
        "no-hashlib",
        "no-hmac",
        "no-json",
        "no-zipfile",
        "no-encodings",
        "no-zlib",
    ],
)
def test_builtin_launcher_fails_closed_without_external_fallback(
    shell: str,
    tmp_path: Path,
    broken: str,
) -> None:
    root = make_builtin_tree(tmp_path / f"Broken Built In {broken}")
    launcher = root / "system" / "bin" / "pypatch"
    stdlib = root / "system" / "lib64" / "faapypatch" / "lib" / "python3.14"
    targets = {
        "no-interpreter": root / "system" / "bin" / "faapypatch-python3.14",
        "no-libpython": root / "system" / "lib64" / "faapypatch" / "libpython3.14.so",
        "no-stdlib": stdlib,
        "no-dynload": stdlib / "lib-dynload",
        "no-os": stdlib / "os.py",
        "no-hashlib": stdlib / "hashlib.py",
        "no-hmac": stdlib / "hmac.py",
        "no-json": stdlib / "json" / "__init__.py",
        "no-zipfile": stdlib / "zipfile" / "__init__.py",
        "no-encodings": stdlib / "encodings" / "__init__.py",
        "no-zlib": stdlib / "lib-dynload" / "zlib.cpython-314-aarch64-linux-android.so",
    }
    target = targets[broken]
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()

    trap_bin = tmp_path / f"Trap Bin {broken}"
    marker = tmp_path / f"marker-{broken}.txt"
    trap = "#!/bin/sh\necho used > \"$TRAP_MARKER\"\nexit 99\n"
    write_executable(trap_bin / "python3", trap)
    write_executable(trap_bin / "python", trap)
    env = base_env(
        PATH=str(trap_bin) + os.pathsep + os.environ.get("PATH", ""),
        TRAP_MARKER=marker.as_posix(),
        PYTHONHOME="/must/be/ignored",
        LD_LIBRARY_PATH="/must/be/ignored",
    )
    cwd = tmp_path / f"CWD {broken}"
    cwd.mkdir()
    proc = run_launcher(launcher, ["--version"], shell=shell, env=env, cwd=cwd)
    assert proc.returncode == 127, proc.stdout + proc.stderr
    assert proc.stdout == ""
    assert "ERROR:" in proc.stderr
    assert "Reinstall ZIP faa-pypatch varian Built-in" in proc.stderr
    assert not marker.exists(), proc.stderr
    assert "pypatch 2.0.2" not in proc.stdout


def test_launcher_rejects_missing_files_and_invalid_variant(
    shell: str,
    single_zip: Path,
    tmp_path: Path,
) -> None:
    cases = {
        "missing-cli": lambda root: (root / "system" / "etc" / "faapypatch" / "pypatch.py").unlink(),
        "missing-variant": lambda root: (root / "system" / "etc" / "faapypatch" / "variant").unlink(),
        "unknown-variant": lambda root: (root / "system" / "etc" / "faapypatch" / "variant").write_bytes(
            b"variant=unknown\n"
        ),
        "empty-variant": lambda root: (root / "system" / "etc" / "faapypatch" / "variant").write_bytes(
            b"variant=\n"
        ),
    }
    for name, mutate in cases.items():
        root = extract_single(single_zip, tmp_path / name / "faapypatch")
        mutate(root)
        launcher = root / "system" / "bin" / "pypatch"
        proc = run_launcher(
            launcher,
            ["--version"],
            shell=shell,
            env=base_env(),
            cwd=tmp_path,
        )
        assert proc.returncode == 127, name + ": " + proc.stderr
        assert proc.stdout == ""
        if name in {"missing-cli", "missing-variant"}:
            assert "file modul Faa PyPatch tidak lengkap" in proc.stderr
        else:
            assert "varian modul tidak dikenal" in proc.stderr
