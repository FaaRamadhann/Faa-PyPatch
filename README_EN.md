# Faa PyPatch

[![Magisk](https://img.shields.io/badge/Magisk-Module-00b39f?style=flat-square&logo=magisk)](https://github.com/topjohnwu/Magisk)
[![KernelSU](https://img.shields.io/badge/KernelSU-Module-2b2b2b?style=flat-square)](https://kernelsu.org/)
[![APatch](https://img.shields.io/badge/APatch-Module-32de84?style=flat-square)](https://apatch.dev/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

A **Magisk / KernelSU / APatch** module for running **PyPatch CLI 2.0.2**
directly from an Android terminal. The module ships in two variants:

| Variant | Artifact | Python | Best for |
| --- | --- | --- | --- |
| **Built-in** | `faa-pypatch_1.0.0_built-in.zip` | Private bundled CPython 3.14.7 arm64 + standard library | arm64 devices that do not want a separate Python module |
| **Single** | `faa-pypatch_1.0.0_single.zip` | Not bundled; uses Python 3.10+ from an external module | Users of **Faa Magisk Python** (`faapython`) or **Faa Python3** (`faapythn`) |

- **Module version:** `1.0.0` (`versionCode=100`)
- **CLI version inside the module:** `2.0.2`
- **Module license:** MIT © 2026 Faa Ramadhan
- **Documentation site:** <https://faaramadhann.github.io/Faa-PyPatch/> ([Indonesian](docs/index.html) · [English](docs/en/index.html))
- **Indonesian README:** [README.md](README.md)

The module **does not** patch anything automatically, **does not** run a boot
service, and **does not** overwrite the ROM's `vi`/`vim`/`python3`. All files
live under the module's systemless mount; invoke the CLI manually with the
`pypatch` command.

## For users who only need the CLI file

If you do not need the module, copy this single file into your project:

```text
standalone_file/pypatch.py
```

It is identical to the root `pypatch.py`, needs only Python 3.10+ standard
library (no third-party dependencies), and runs as:

```text
python3 standalone_file/pypatch.py --help
```

On Android without the module, run it with an available Python:

```text
python3 pypatch.py --version
```

## Download and installation

Download the latest release artifacts from
[GitHub Releases](https://github.com/FaaRamadhann/Faa-PyPatch/releases) or
build them from source. Artifact names follow the module version:

- `faa-pypatch_1.0.0_built-in.zip`
- `faa-pypatch_1.0.0_single.zip`

Installation steps:

1. Pick **one** ZIP:
   - **Built-in** for a self-contained experience without an extra Python
     module (**arm64-v8a** devices with the Android `/system/bin/linker64` only).
   - **Single** if you already run **one** Python module: **Faa Magisk Python**
     (`id: faapython`) **or** **Faa Python3** (`id: faapythn`). Do not install
     both at once because both provide `/system/bin/python3`.
2. Flash the ZIP in the Magisk / KernelSU / APatch app, then reboot if the
   installer asks you to.
3. Open a terminal (root or `adb shell`) and run:

```text
pypatch --version
pypatch --help
```

- The Built-in variant keeps its runtime in `/system/lib64/faapypatch` and a
  private interpreter at `/system/bin/faapypatch-python3.14`; it does not
  install a global `/system/bin/python3`.
- The Single variant searches for `python3`/`python` from an external Python
  module, validates **Python 3.10+** plus the required standard library modules,
  and prints clear errors when no compatible interpreter is found. There is no
  silent fallback.
- Clean uninstall: remove the module in Magisk/KernelSU/APatch. The installer
  and launcher do not write outside the module's own systemless mount and install
  no `service.sh`, `post-fs-data.sh`, or other boot hooks. The CLI only writes
  project files/backups that you choose when running patch commands.

### Requirements

- Magisk v20.4+ / KernelSU / APatch (arm64-v8a for the Built-in variant)
- Android with `/system/bin/sh` (BusyBox/toybox/mksh)
- Single variant: Python 3.10+ from Faa Magisk Python or Faa Python3
- Development: Python 3.10+, `pytest>=8`, `ruff>=0.6` (`requirements-dev.txt`)

## Usage

Every PyPatch CLI command is available through `pypatch`:

```text
pypatch preview  PATCH
pypatch check    PATCH [-d DIR]
pypatch apply    PATCH [-d DIR] [--dry-run] [--no-backup]
                 [--stop-on-error] [--backup-dir DIR] [-i]
pypatch undo     [BACKUP|ID|latest] [--dry-run] [--force]
                 [--cleanup] [--target DIR] [--backup-dir DIR]
pypatch backup   [list|info|verify|remove|export|import|undo]
pypatch backup                          # interactive menu on a TTY
pypatch backup list
pypatch backup info <id> [--json]
pypatch backup verify <id>
pypatch backup remove <id|latest|--all> [--yes]
pypatch backup export <id> <output.zip> [--force]
pypatch backup import <archive.zip>
pypatch backup undo [<id|latest>] [--dry-run] [--force]
pypatch reverse  INPUT [OUTPUT] [--force] [--stdout]
pypatch info     PATCH [--json]
pypatch convert  PATCH [-d DIR] [--to unified]
pypatch json     PATCH
pypatch --custpatch TARGET START END OUTPUT
                 [--version 1|2] [--patch-version 1|2]
                 [--context N] [--force] [--stdout]
pypatch --version
```

Without the module (standalone), replace `pypatch` with
`python3 standalone_file/pypatch.py`.

Exit codes:

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Operational failure (missing target, patch mismatch, corrupt backup) |
| 2 | Patch syntax error or invalid CLI argument |
| 130 | Cancelled with Ctrl+C |
| 127 | Module launcher could not find/validate a Python runtime (not a CLI code) |

Safe workflow example:

```text
pypatch preview patch.pypatch
pypatch check patch.pypatch -d /sdcard/project
pypatch apply patch.pypatch -d /sdcard/project
pypatch undo latest -d /sdcard/project --dry-run
pypatch undo latest -d /sdcard/project
```

## Patch format v2

```text
# pypatch v2
--- path/relative.c
+++ path/relative.c
[replace 2]
- old line
+ new line
[insert-after 4]
+ extra line after line 4
[insert-before 1]
+ line at the start of the file
[delete 6]
- deleted line
```

- The header must be `# pypatch v2` on the first line. The format version is
  detected from the header; unknown headers or other versions (e.g. `v3`) are
  rejected with a clear message.
- `[replace N]` replaces lines `N..N+k-1` with `+` lines; at least one `-` line
  is required, while `+` may be empty (meaning delete the block).
- `[insert-after N]` inserts `+` lines after line `N`; `N=0` means at the start
  of the file. `[insert-before N]` inserts before line `N` (`N>=1`).
- `[delete N]` deletes exactly one line `N` with one matching `-` line.
- Line numbers refer to the original (static) file. `-` text is verified
  exactly; a mismatch aborts the whole apply (all-or-nothing).
- `new file` and `delete file` are available as in v1. A new file may contain
  only `+` lines; a deleted file may contain only `-` lines and must cover all
  lines.
- `#` comment lines and blank lines outside payloads are ignored. Empty payload
  lines are written as `-`/`+` without text.
- Duplicate file blocks, duplicate mode markers, renames (`---` != `+++`), and
  unsafe paths are rejected.

## Patch format v1 (compatible)

```text
# pypatch v1
--- path/relative.txt
+++ path/relative.txt
2- old line
2+ new line
3+ extra line
0+ line at the start of the file
```

- `N- text` deletes line `N`; `N--` deletes an empty line.
- `N+ text` inserts after line `N`; `N+` inserts an empty line.
- `N+` is valid for `0..number_of_lines`; multiple operations on the same
  number follow occurrence order and can form a replacement.
- `new file` and `delete file` mark new/deleted file blocks. `delete file`
  without operations deletes a file regardless of its content.
- Legacy v1 patches remain accepted with the same semantics as previous releases.

## Payload, whitespace, and TAB syntax

- Operation text is preserved byte-for-byte. Leading/trailing spaces, TABs,
  blank lines, encoding (UTF-8, UTF-8 BOM, UTF-16 BOM), LF/CRLF newlines, and
  presence/absence of a final newline are preserved.
- Native TABs can follow the marker directly: v1 `N-<TAB>text` /
  `N+<TAB>text`, v2 `-<TAB>text` / `+<TAB>text`. The TAB and following spaces
  are payload, not separators.
- Supported TAB escapes: `\T`, `\T1`, `\T2`, `\T3`, and `\T{n}` (n TABs).
- The number of TABs produced by escapes per payload line is limited by
  `MAX_TAB_ESCAPE_COUNT` (256) for `\T`, `\T{n}`, `\e\t`, and all other TAB
  escapes. Negative, malformed, or over-limit values are rejected with
  `PatchSyntaxError` (exit code 2) before allocating strings.
- The general `\e` escape supports `\e\t` (TAB), `\e\s` (space), and `\e\\`
  (backslash). One separator space before `\T` or `\e` is allowed and is not
  part of the payload; direct forms right after the marker are accepted too.
  All equivalent forms produce identical bytes.
- Payloads starting with `\e` or `\T` are always interpreted as escapes. For
  literal text starting with a backslash, use `\e\\...`; for example `\e\\T...`
  produces literal text `\T...`, and `\e\\e...` produces literal `\e...`.

## `--custpatch` generator

```text
pypatch --custpatch drivers/example.c 100 120 sample.pypatch
pypatch -cp drivers/example.c 100 120 sample_v2.pypatch --version 2
pypatch -cp drivers/example.c 100 120 sample.pypatch --context 3
```

- `TARGET START END OUTPUT` uses real line numbers in the target file.
- `--version 1|2` selects the output format (default 1); `--patch-version` is
  an alias. Other values are rejected without writing output.
- The range `START..END` is emitted as a replace template; `--context N` adds
  context lines as `# KEEP CONTEXT ...` comments ignored by the parser.
- The generator picks unambiguous TAB/escape encoding so whitespace and TABs
  are preserved exactly and the result passes `preview`, `check`, and
  `apply --dry-run`. An unedited template applies safely without changing the
  target contents.
- `--force` overwrites an existing output; `--stdout` sends the result to stdout.

## Portable backups

Every `apply` (unless `--no-backup`) creates a unique backup directory:

```text
.pypatch-backup/
  backup_001/
    manifest.json
    original_files/
      relative/path/file.txt
  backup_002/
    ...
```

- The default location is `.pypatch-backup` in the working directory. Override
  it with `--backup-dir DIR` or the `PYPATCH_BACKUP_DIR` environment variable.
- IDs use the form `backup_NNN` and are never overwritten; the next apply uses
  a new ID. There is no dependency on `/tmp`.
- `manifest.json` records `format`, `version`, `layout`, `id`, `created`,
  `patch_file`, `patch_version`, `target`, `original_dir`, target file list with
  original paths, `sha256`, `size`, `mode`, post-patch state metadata
  (`after_*`), and the `undo` section.
- A backup is created only after all validation passes; a failed apply leaves
  no backup and no file changes.
- `backup list` shows IDs, file counts, targets, times, and status.
- `backup info <id>` shows manifest details; `--json` produces stable JSON.
  `backup verify <id>` checks the manifest, file existence, SHA-256, sizes, and
  completeness without modifying project files or backups.
- `backup remove <id|latest>` and `backup remove --all` ask for confirmation
  unless `--yes` is given; `--all` reports how many backups will be removed.
  Missing IDs are rejected with a clear message; traversal/absolute/symlink/
  escape outside the backup root is rejected; project files are never touched;
  the remaining count is reported. A deleted backup cannot be undone.

## Undo

```text
pypatch undo                       # latest backup
pypatch undo latest
pypatch undo backup_001
pypatch undo .pypatch-backup/backup_001
pypatch undo backup_001 --dry-run
pypatch undo backup_001 --force
```

- Undo verifies the manifest and original data integrity (SHA-256/size) before
  writing. Backups are not deleted automatically after undo (unless `--cleanup`
  is requested explicitly).
- Before restoring, undo lists files to restore and compares current file
  state with the post-patch state. Files changed after apply are conflicts and
  block undo; `--force` explicitly overwrites those changes.
- `--dry-run` lists files to restore, current status, conflicts, unrecoverable
  files (missing/corrupt backup data), and a summary without changing anything.
  Real undo still refuses missing/corrupt backup data unless forced.
- Targets created by the patch are deleted by undo; files deleted by the patch
  are restored when their original contents are available.
- `--target DIR` binds undo to an explicit target when run outside the target
  directory; the manifest target must match the working directory or `--target`.

## Backup export and import

```text
pypatch backup export backup_001 archive.zip
pypatch backup import archive.zip
```

- Export creates a portable ZIP containing `manifest.json` and
  `original_files/...` with verified SHA-256 and sizes. Existing output is
  rejected unless `--force` is used; output inside the source backup directory
  is rejected. Import never modifies the source backup or archive.
- Import validates every ZIP entry before writing: path traversal, absolute/
  drive-letter paths, unsafe backslashes, symlinks, duplicate manifests,
  missing manifests, and checksum/size mismatches are rejected. Import is
  atomic and never overwrites an existing backup; the imported backup gets a
  new ID (`backup_NNN`) and can be used immediately for `undo`.
- Import resource limits: entry count `MAX_BACKUP_IMPORT_ENTRIES` (10,000),
  manifest size `MAX_BACKUP_IMPORT_MANIFEST_BYTES` (16 MiB, aligned with
  `MAX_BACKUP_MANIFEST_BYTES`), single file size
  `MAX_BACKUP_IMPORT_FILE_BYTES` (64 MiB), total decompressed size
  `MAX_BACKUP_IMPORT_TOTAL_BYTES` (256 MiB), and on-disk archive size
  `MAX_BACKUP_IMPORT_ARCHIVE_BYTES` (256 MiB). All metadata is validated before
  extraction; decompression streams to temporary files while counting actual
  bytes, and temporary directories are cleaned up if import fails.

## Reverse and info

```text
pypatch reverse original.pypatch reversed.pypatch
pypatch reverse original.pypatch --stdout
pypatch info original.pypatch
pypatch info original.pypatch --json
```

- `reverse` supports v1 and v2 patches: `-`/`+` operations are swapped,
  insert-after/insert-before become delete and vice versa, and `delete file`
  blocks become `new file` when their original contents are available.
  Ambiguous operations or `delete file` without contents are rejected with a
  clear message. Output must pass `preview`, `check`, and `apply --dry-run`.
- `info` reports format version, syntax status, file count, targets, operation
  counts (total, insertions, deletions, replacements), created/deleted/modified
  file counts, TAB usage (native, `\e`, `\T`), and whitespace characteristics
  (leading TABs, trailing spaces/TABs, blank lines, CRLF, final newline).
  `--json` produces a stable structure for CI.

## Interactive menu

`pypatch backup` without a subcommand opens an interactive TTY menu with:
list, inspect/info, verify, undo, export, import, remove one backup, remove all
backups, and exit. In non-TTY environments (e.g. pipes/CI), the command does not
hang and prints the equivalent backup subcommand guide.

## Security and integrity guarantees

- **Safe paths**: absolute paths, traversal (`..`), UNC paths, drive letters,
  alternate data streams (`:`), Windows device names (`CON`, `AUX`, ...),
  components ending with spaces/dots, and symlinks are rejected. Targets always
  stay inside the `-d` directory.
- **All-or-nothing**: every block is validated and planned before any file is
  changed. If one block fails, no file changes.
- **Atomic writes**: files are written to a temporary file in the same
  directory and then `os.replace`d. New files use `O_EXCL`/atomic hard-link so
  existing files are never overwritten. New files follow the process umask
  (`0666 & ~umask`) without calling global `os.umask()`; existing files keep
  their mode, and backup restore uses the explicit original mode. Explicit
  modes are applied through a descriptor (`os.fchmod()`) to the temporary file
  before publication; `chmod`/`fchmod` failures are never ignored, the operation
  is aborted, temporary files are removed, and on atomic writes the old target
  is preserved. The `O_EXCL` fallback cleans up a newly created target only if
  it is still the same file, so an external replacement is not deleted.
  Non-dirfd fallbacks and Windows use the same mode rules according to platform
  support (see Known limitations).
- **Concurrent change detection**: before commit, paths are revalidated
  (parent/target symlinks, containment, file type) and file contents are
  compared with the planning snapshot; external changes abort the transaction.
- **Rollback**: a commit failure restores every change to the initial state.
  Deleted files are restored with atomic no-clobber creation and their original
  mode; modified files are rewritten atomically with their original mode.
  External targets that appear are not overwritten/deleted and symlinks are not
  followed. Rollback failures, including mode restoration failures
  (`chmod`/`fchmod`), are reported as `rollback TIDAK lengkap` and the backup is
  kept; rollback never reports success if original permissions were not
  restored.
- **POSIX TOCTOU**: on platforms with `dir_fd` support, the trusted root is
  opened first and parent components are walked one by one with `dir_fd` and
  `O_DIRECTORY | O_NOFOLLOW`; read/write/unlink/rmdir operations are performed
  relative to the parent descriptor. Fallbacks without `dir_fd` (including
  Windows) still validate paths/lstat and file contents, but do not provide
  full protection against ancestor races.
- **Backup trust boundary**: the backup directory is trusted input. The CLI
  `undo` requires the manifest target to match the working directory by
  default; for a different target, the user must specify it explicitly with
  `--target DIR`.
- **Undo conflicts**: the manifest stores post-patch size and SHA-256. File
  changes after apply block undo unless `--force` is used.
- **Byte preservation**: encoding, per-line newline style (LF/CRLF/mixed),
  presence/absence of a final newline, and POSIX file modes are preserved.
  Binary files (NUL / UTF-32 / invalid UTF-8) are rejected.
- **Module security**: the launcher validates the bundled runtime without
  silent fallback; the Single variant validates the external interpreter
  (version + modules); and `customize.sh` only sets permissions/contexts inside
  `$MODPATH`. There are no boot services, cron jobs, or automatic patching.

## Breaking behavior changes from early versions

- Headers must now be `# pypatch v1` or `# pypatch v2`; other headers are rejected.
- The default backup layout is `.pypatch-backup/backup_NNN/` with
  `manifest.json` and `original_files/`, not a system temp directory. Legacy
  format v3 manifests remain readable/undoable under compatibility rules.
- `undo` without arguments now means `latest`; backups are not deleted
  automatically after undo.
- `apply` prints `Backup:`, `ID:`, and `Undo:` to make rollback easy.
- Legacy behavior that silently accepted unsafe input (traversal, duplicate
  deletes, ignored `0+`, overwriting new files, renames) remains rejected as in
  1.x releases.

## Known limitations

- Binary files are not text patch targets.
- Reverse cannot restore the contents of `delete file` when the patch does not
  include original lines (no `-`); that case is rejected, not guessed.
- The patch representation does not store final-newline metadata for operations
  that do not touch the last line; reversing patches that change the final
  newline may require manual adjustment. Operations that touch the last line
  preserve their semantics.
- On platforms without `dir_fd`/`O_NOFOLLOW` support (including Windows),
  concurrent change detection cannot fully close ancestor TOCTOU gaps due to
  platform limits; path/lstat revalidation is still performed.
- On Windows or filesystems without full POSIX mode bits, `chmod`/`fchmod`
  cannot represent POSIX permissions exactly (usually only the read-only
  attribute); the tool uses platform-supported mode semantics and still reports
  mode operation failures, but does not claim exact POSIX permission restoration
  outside POSIX.
- Zero-context output from `convert` does not include final newline information
  or actual line counts for `delete file` without operations; use `-d`.
- The Built-in variant is **arm64-v8a** (AArch64) only with the standard Android
  linker; other architectures are not provided yet.
- A real Magisk/KernelSU/APatch flash and execution of the arm64 runtime on an
  Android device cannot be run from the Windows build environment; see
  Verification.

## Unified diff conversion

`convert` produces zero-context diffs (compatible with `git apply
--unidiff-zero`). With `-d DIR`, it reads the original files and produces
contextual diffs compatible with regular `git apply`, including `\ No newline
at end of file` markers, CRLF, new files, and empty files. Output is always
written as LF bytes.

## Repository structure

```text
Faa-PyPatch/
├── build/
│   ├── build.py              # one source → two ZIPs in dist/
│   └── config/               # module.json + variants.json
├── module/
│   ├── common/               # rendered module.prop, customize.sh, launcher, META-INF
│   ├── built-in/             # private CPython 3.14.7 arm64 runtime + variant marker
│   └── single/               # variant marker without runtime
├── standalone_file/
│   └── pypatch.py            # CLI copy for non-module users
├── pypatch.py                # main PyPatch CLI 2.0.2 source
├── patches/                  # sample patches for testing/manual use
├── tests/                    # CLI + module/packaging test suite
├── docs/                     # ID/EN GitHub Pages site
├── README.md                 # Indonesian documentation
├── README_EN.md              # English documentation (full parity)
├── LICENSE                   # MIT © 2026 Faa Ramadhan
├── requirements-dev.txt
├── .gitignore
└── .gitattributes
```

## Build and verification

```text
python build/build.py                 # build both variants into dist/
python build/build.py --check         # validate without writing ZIPs
python build/build.py --variant built-in --output-dir dist
python build/build.py --variant single --output-dir dist
```

The build validates `module.prop` metadata, CLI version vs `cliVersion`,
artifact name consistency, LF line endings, executable permissions stored in
the ZIP, forbidden/cache files, ZIP integrity, and AArch64 ELF + Android linker
`/system/bin/linker64` + Python version of the Built-in runtime. Output is
deterministic (fixed timestamps, entry order, fixed compression) and
`dist/SHA256SUMS.txt` records each artifact's SHA-256.

Running tests:

```text
python -m pytest -q
python -m ruff check build tests
```

Current verification status:

- ZIP builds, structure validation, and automated tests run on a Windows host
  with Git Bash/Python 3.15.
- Launcher/customize tests use simulated module trees and mock/real Python on
  the host; they have **not** been tested by flashing and executing on a
  physical/emulator arm64 Android device. Before a public release, smoke-test
  on a device: `pypatch --version`, `pypatch preview/apply/undo` in a temporary
  folder, `customize.sh` under Magisk/KernelSU/APatch, and clean uninstall.

## License and credits

- Module code, build system, documentation, and the PyPatch CLI: **MIT
  License**, Copyright (c) 2026 Faa Ramadhan. See [LICENSE](LICENSE).
- Built-in runtime: CPython 3.14.7 under the **PSF License Agreement** (copy at
  `system/lib64/faapypatch/lib/python3.14/LICENSE.txt` inside the ZIP);
  packaging metadata from Faa Magisk Python (MIT, see
  `system/etc/faapypatch/runtime/LICENSE-Magisk-Python.txt`).
- Related projects by Faa Ramadhan: Faa Magisk Python (`faapython`), Faa Python3
  (`faapythn`), Faa PyVim (`faapyvim`).
