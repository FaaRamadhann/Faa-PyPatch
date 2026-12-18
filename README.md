# Faa PyPatch

[![Magisk](https://img.shields.io/badge/Magisk-Module-00b39f?style=flat-square&logo=magisk)](https://github.com/topjohnwu/Magisk)
[![KernelSU](https://img.shields.io/badge/KernelSU-Module-2b2b2b?style=flat-square)](https://kernelsu.org/)
[![APatch](https://img.shields.io/badge/APatch-Module-32de84?style=flat-square)](https://apatch.dev/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](LICENSE)

Modul **Magisk / KernelSU / APatch** untuk menjalankan **PyPatch CLI 2.0.2**
langsung dari terminal Android. Modul tersedia dalam dua varian:

| Varian | Artifact | Python | Cocok untuk |
| --- | --- | --- | --- |
| **Built-in** | `faa-pypatch_1.0.0_built-in.zip` | CPython 3.14.7 arm64 + standard library dibundel privat | Perangkat arm64 yang tidak ingin memasang modul Python terpisah |
| **Single** | `faa-pypatch_1.0.0_single.zip` | Tidak dibundel; memakai Python 3.10+ dari modul luar | Pengguna **Faa Magisk Python** (`faapython`) atau **Faa Python3** (`faapythn`) |

- **Versi modul:** `1.0.0` (`versionCode=100`)
- **Versi CLI di dalam modul:** `2.0.2`
- **Lisensi modul:** MIT © 2026 Faa Ramadhan
- **Dokumentasi situs:** <https://faaramadhann.github.io/Faa-PyPatch/> ([Indonesia](docs/index.html) · [English](docs/en/index.html))
- **README English:** [README_EN.md](README_EN.md)

Modul ini **tidak** melakukan patching otomatis, **tidak** menjalankan service
saat boot, dan **tidak** menimpa `vi`/`vim`/`python3` milik ROM. Semua file
berada di bawah mount systemless modul; CLI dipanggil manual dengan perintah
`pypatch`.

## Untuk pengguna yang hanya butuh file CLI

Jika tidak membutuhkan modul, salin satu file berikut ke proyek kamu:

```text
standalone_file/pypatch.py
```

File tersebut identik dengan `pypatch.py` di root repo, hanya membutuhkan
Python 3.10+ standard library (tanpa dependensi pihak ketiga), dan dijalankan
sebagai:

```text
python3 standalone_file/pypatch.py --help
```

Di perangkat Android tanpa modul, jalankan dengan Python yang tersedia:

```text
python3 pypatch.py --version
```

## Unduh dan instalasi

Unduh artifact rilis terbaru dari halaman
[GitHub Releases](https://github.com/FaaRamadhann/Faa-PyPatch/releases) atau
build sendiri dari source. Nama artifact mengikuti versi modul:

- `faa-pypatch_1.0.0_built-in.zip`
- `faa-pypatch_1.0.0_single.zip`

Langkah instalasi:

1. Pilih **salah satu** ZIP:
   - **Built-in** untuk pengalaman langsung tanpa modul Python tambahan
     (khusus perangkat **arm64-v8a** dengan linker Android `/system/bin/linker64`).
   - **Single** jika sudah memakai **salah satu** modul Python:
     **Faa Magisk Python** (`id: faapython`) **atau** **Faa Python3**
     (`id: faapythn`). Jangan pasang keduanya bersamaan karena keduanya
     memasang `/system/bin/python3`.
2. Pasang ZIP lewat aplikasi Magisk / KernelSU / APatch, lalu reboot bila
   installer meminta.
3. Buka terminal (root atau `adb shell`) dan jalankan:

```text
pypatch --version
pypatch --help
```

- Varian Built-in menyimpan runtime di `/system/lib64/faapypatch` dan
  interpreter privat di `/system/bin/faapypatch-python3.14`; tidak memasang
  `/system/bin/python3` global.
- Varian Single mencari `python3`/`python` dari modul Python luar, memvalidasi
  versi **3.10+** serta modul standard library yang dibutuhkan, dan menampilkan
  error jelas bila tidak ada interpreter yang cocok. Tidak ada fallback diam-diam.
- Uninstall bersih: hapus modul lewat manajer Magisk/KernelSU/APatch. Installer
  dan launcher tidak menulis file di luar mount systemless miliknya dan tidak
  memasang `service.sh`, `post-fs-data.sh`, atau hook boot lainnya. CLI hanya
  menulis file proyek/backup yang kamu tentukan saat menjalankan perintah patch.

### Persyaratan

- Magisk v20.4+ / KernelSU / APatch (arm64-v8a untuk varian Built-in)
- Android dengan `/system/bin/sh` (BusyBox/toybox/mksh)
- Varian Single: Python 3.10+ dari Faa Magisk Python atau Faa Python3
- Pengembangan: Python 3.10+, `pytest>=8`, `ruff>=0.6` (`requirements-dev.txt`)

## Penggunaan

Semua perintah CLI yang sama dengan PyPatch tersedia lewat `pypatch`:

```text
pypatch preview  PATCH
pypatch check    PATCH [-d DIR]
pypatch apply    PATCH [-d DIR] [--dry-run] [--no-backup]
                 [--stop-on-error] [--backup-dir DIR] [-i]
pypatch undo     [BACKUP|ID|latest] [--dry-run] [--force]
                 [--cleanup] [--target DIR] [--backup-dir DIR]
pypatch backup   [list|info|verify|remove|export|import|undo]
pypatch backup                          # menu interaktif di TTY
pypatch backup list
pypatch backup info <id> [--json]
pypatch backup verify <id>
pypatch backup remove <id|latest|--all> [--yes]
pypatch backup export <id> <output.zip> [--force]
pypatch backup import <arsip.zip>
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

Tanpa modul (standalone), ganti `pypatch` dengan
`python3 standalone_file/pypatch.py`.

Kode keluar:

| Kode | Arti |
| --- | --- |
| 0 | Sukses |
| 1 | Kegagalan operasional (file target hilang, patch tidak cocok, backup rusak) |
| 2 | Kesalahan sintaks patch atau argumen CLI |
| 130 | Dibatalkan dengan Ctrl+C |
| 127 | Launcher modul gagal menemukan/memvalidasi runtime Python (bukan kode CLI) |

Contoh alur aman:

```text
pypatch preview patch.pypatch
pypatch check patch.pypatch -d /sdcard/proyek
pypatch apply patch.pypatch -d /sdcard/proyek
pypatch undo latest -d /sdcard/proyek --dry-run
pypatch undo latest -d /sdcard/proyek
```

## Format patch v2

```text
# pypatch v2
--- path/relatif.c
+++ path/relatif.c
[replace 2]
- baris lama
+ baris baru
[insert-after 4]
+ baris tambahan setelah baris 4
[insert-before 1]
+ baris di awal file
[delete 6]
- baris yang dihapus
```

- Header wajib `# pypatch v2` di baris pertama. Versi format dideteksi dari
  header; header tidak dikenal atau versi lain (mis. `v3`) ditolak dengan pesan
  jelas.
- `[replace N]` mengganti baris `N..N+k-1` dengan baris-baris `+`; minimal satu
  baris `-` wajib ada, sedangkan `+` boleh kosong (berarti menghapus blok).
- `[insert-after N]` menyisipkan baris `+` setelah baris `N`; `N=0` berarti di
  awal file. `[insert-before N]` menyisipkan sebelum baris `N` (`N>=1`).
- `[delete N]` menghapus tepat satu baris `N` dengan satu baris `-` yang cocok.
- Nomor baris mengacu ke file asli (statis). Teks `-` diverifikasi persis;
  ketidakcocokan membatalkan seluruh apply (all-or-nothing).
- `new file` dan `delete file` tersedia seperti v1. File baru hanya boleh berisi
  `+`; file terhapus hanya boleh berisi `-` dan harus mencakup semua baris.
- Baris komentar `#` dan baris kosong di luar payload diabaikan. Baris payload
  kosong ditulis `-`/`+` tanpa teks.
- Blok file ganda, marker mode ganda, rename (`---` != `+++`), dan path tidak
  aman ditolak.

## Format patch v1 (kompatibel)

```text
# pypatch v1
--- path/relatif.txt
+++ path/relatif.txt
2- baris lama
2+ baris baru
3+ baris tambahan
0+ baris di awal file
```

- `N- teks` menghapus baris `N`; `N--` menghapus baris kosong.
- `N+ teks` menyisipkan setelah baris `N`; `N+` menyisipkan baris kosong.
- `N+` valid untuk `0..jumlah_baris`; beberapa operasi pada nomor sama mengikuti
  urutan kemunculan dan dapat membentuk penggantian.
- `new file` dan `delete file` menandai blok file baru/terhapus. `delete file`
  tanpa operasi menghapus file apa pun isinya.
- Patch v1 lama tetap diterima dengan semantik yang sama seperti rilis
  sebelumnya.

## Payload, whitespace, dan sintaks TAB

- Teks operasi dipertahankan byte-per-byte. Spasi awal/akhir, TAB, baris kosong,
  encoding (UTF-8, UTF-8 BOM, UTF-16 BOM), newline LF/CRLF, serta ada/tidaknya
  newline di akhir file dipertahankan.
- TAB native dapat ditulis langsung setelah penanda: v1 `N-<TAB>teks` /
  `N+<TAB>teks`, v2 `-<TAB>teks` / `+<TAB>teks`. TAB dan spasi sesudahnya
  adalah bagian payload, bukan pemisah.
- Escape TAB yang didukung: `\T`, `\T1`, `\T2`, `\T3`, dan `\T{n}` (n TAB).
- Jumlah TAB hasil escape per baris payload dibatasi `MAX_TAB_ESCAPE_COUNT`
  (256), berlaku sama untuk `\T`, `\T{n}`, `\e\t`, dan escape TAB lain. Nilai
  negatif, malformed, atau melebihi batas ditolak dengan `PatchSyntaxError`
  (kode keluar 2) sebelum alokasi string.
- Escape umum `\e` mendukung `\e\t` (TAB), `\e\s` (spasi), dan `\e\\`
  (backslash). Satu spasi pemisah sebelum `\T` atau `\e` diperbolehkan dan tidak
  ikut menjadi payload; bentuk langsung setelah penanda juga diterima. Semua
  bentuk ekuivalen menghasilkan byte yang sama.
- Payload yang dimulai `\e` atau `\T` selalu ditafsirkan sebagai escape. Untuk
  teks literal yang dimulai backslash, gunakan `\e\\...`; misalnya `\e\\T...`
  menghasilkan teks literal `\T...`. `\e\\e...` menghasilkan teks literal
  `\e...`.

## Generator `--custpatch`

```text
pypatch --custpatch drivers/example.c 100 120 contoh.pypatch
pypatch -cp drivers/example.c 100 120 contoh_v2.pypatch --version 2
pypatch -cp drivers/example.c 100 120 contoh.pypatch --context 3
```

- `TARGET START END OUTPUT` memakai nomor baris nyata file target.
- `--version 1|2` memilih format keluaran (default 1); `--patch-version` adalah
  alias. Nilai lain ditolak tanpa menulis output.
- Rentang `START..END` dihasilkan sebagai template replace; `--context N`
  menambahkan baris konteks sebagai komentar `# KEEP CONTEXT ...` yang
  diabaikan parser.
- Generator memilih encoding TAB/escape yang tidak ambigu sehingga whitespace
  dan TAB dipertahankan persis dan hasilnya lolos `preview`, `check`, dan
  `apply --dry-run`. Template yang belum diubah aman diterapkan tanpa mengubah
  isi target.
- `--force` menimpa output yang sudah ada; `--stdout` mengirim hasil ke stdout.

## Backup portabel

Setiap `apply` (kecuali `--no-backup`) membuat direktori backup unik:

```text
.pypatch-backup/
  backup_001/
    manifest.json
    original_files/
      path/relatif/file.txt
  backup_002/
    ...
```

- Lokasi default adalah `.pypatch-backup` di direktori kerja. Ubah dengan
  `--backup-dir DIR` atau variabel lingkungan `PYPATCH_BACKUP_DIR`.
- ID berbentuk `backup_NNN` dan tidak pernah ditimpa; apply berikutnya memakai
  ID baru. Tidak ada ketergantungan pada `/tmp`.
- `manifest.json` mencatat `format`, `version`, `layout`, `id`, `created`,
  `patch_file`, `patch_version`, `target`, `original_dir`, daftar file target
  beserta path asli, `sha256`, `size`, `mode`, metadata state setelah patch
  (`after_*`), dan bagian `undo`.
- Backup hanya dibuat setelah seluruh validasi lolos; apply yang gagal tidak
  meninggalkan backup atau perubahan file.
- `backup list` menampilkan ID, jumlah file, target, waktu, dan status.
- `backup info <id>` menampilkan detail manifest; `--json` menghasilkan output
  JSON yang stabil. `backup verify <id>` memeriksa manifest, keberadaan file,
  SHA-256, ukuran, dan kelengkapan tanpa mengubah file proyek maupun backup.
- `backup remove <id|latest>` dan `backup remove --all` meminta konfirmasi
  kecuali `--yes`; `--all` menampilkan jumlah backup yang akan dihapus. ID yang
  hilang ditolak dengan pesan jelas, traversal/absolut/symlink/escape di luar
  root backup ditolak, file proyek tidak pernah disentuh, dan jumlah sisa
  dilaporkan. Backup yang sudah dihapus tidak dapat di-undo.

## Undo

```text
pypatch undo                       # backup terbaru (latest)
pypatch undo latest
pypatch undo backup_001
pypatch undo .pypatch-backup/backup_001
pypatch undo backup_001 --dry-run
pypatch undo backup_001 --force
```

- Undo memverifikasi manifest dan integritas data asli (SHA-256/ukuran) sebelum
  menulis. Backup tidak dihapus otomatis setelah undo (kecuali `--cleanup`
  eksplisit).
- Sebelum memulihkan, undo menampilkan file yang akan dipulihkan dan
  membandingkan kondisi file saat ini dengan state pasca-patch. File yang
  berubah setelah apply dianggap konflik dan memblokir undo; `--force` menimpa
  perubahan tersebut secara eksplisit.
- `--dry-run` menampilkan file yang akan dipulihkan, status saat ini, konflik,
  file yang tidak dapat dipulihkan (data backup hilang/rusak), dan ringkasan,
  tanpa mengubah apa pun. Real undo tetap menolak data backup yang hilang/rusak
  kecuali dipaksa.
- File target yang dibuat oleh patch akan dihapus saat undo; file yang dihapus
  oleh patch dipulihkan bila isi aslinya tersedia.
- `--target DIR` mengikat undo ke target eksplisit bila dijalankan dari luar
  direktori target; target manifest harus sama dengan direktori kerja atau
  `--target`.

## Export dan import backup

```text
pypatch backup export backup_001 arsip.zip
pypatch backup import arsip.zip
```

- Export membuat ZIP portabel berisi `manifest.json` dan `original_files/...`
  dengan SHA-256 dan ukuran terverifikasi. Output yang sudah ada ditolak kecuali
  `--force`; output di dalam direktori backup sumber ditolak. Backup sumber dan
  arsip tidak diubah oleh import.
- Import memvalidasi seluruh entri ZIP sebelum menulis: path traversal,
  absolut/drive letter, backslash tidak aman, symlink, manifest ganda, manifest
  hilang, dan checksum/ukuran yang tidak cocok ditolak. Import bersifat atomik
  dan tidak menimpa backup yang ada; backup hasil impor mendapat ID baru
  (`backup_NNN`) dan dapat langsung dipakai untuk `undo`.
- Sumber daya impor dibatasi: jumlah entri `MAX_BACKUP_IMPORT_ENTRIES`
  (10.000), ukuran manifest `MAX_BACKUP_IMPORT_MANIFEST_BYTES` (16 MiB; selaras
  dengan `MAX_BACKUP_MANIFEST_BYTES`), ukuran satu file
  `MAX_BACKUP_IMPORT_FILE_BYTES` (64 MiB), total hasil dekompresi
  `MAX_BACKUP_IMPORT_TOTAL_BYTES` (256 MiB), dan ukuran arsip di disk
  `MAX_BACKUP_IMPORT_ARCHIVE_BYTES` (256 MiB). Semua metadata divalidasi
  sebelum ekstraksi; dekompresi dialirkan ke file sementara sambil menghitung
  byte aktual, dan direktori sementara dibersihkan bila impor gagal.

## Reverse dan info

```text
pypatch reverse asli.pypatch balik.pypatch
pypatch reverse asli.pypatch --stdout
pypatch info asli.pypatch
pypatch info asli.pypatch --json
```

- `reverse` mendukung patch v1 dan v2: operasi `-`/`+` ditukar,
  insert-after/insert-before dibalik menjadi delete dan sebaliknya, dan blok
  `delete file` dibalik menjadi `new file` bila isi aslinya tersedia. Operasi
  ambigu atau `delete file` tanpa isi ditolak dengan pesan jelas. Output harus
  lolos `preview`, `check`, dan `apply --dry-run`.
- `info` melaporkan versi format, status sintaks, jumlah file, target, jumlah
  operasi (total, sisipan, penghapusan, penggantian), jumlah file dibuat/
  dihapus/dimodifikasi, penggunaan TAB (native, `\e`, `\T`), dan karakter
  whitespace (TAB di awal, spasi/TAB di akhir, baris kosong, CRLF, newline
  akhir). `--json` menghasilkan struktur stabil untuk CI.

## Menu interaktif

`pypatch backup` tanpa subperintah membuka menu interaktif di TTY dengan pilihan:
list, inspect/info, verify, undo, export, import, remove satu backup, remove
semua backup, dan keluar. Di lingkungan non-TTY (mis. pipe/CI), perintah tidak
menggantung dan mencetak panduan subperintah backup yang setara.

## Jaminan keamanan dan integritas

- **Path aman**: path absolut, traversal (`..`), UNC, drive letter, alternate
  data stream (`:`), nama perangkat Windows (`CON`, `AUX`, ...), komponen
  berakhiran spasi/titik, dan symlink ditolak. Target selalu berada di dalam
  direktori `-d`.
- **All-or-nothing**: semua blok divalidasi dan direncanakan sebelum satu file
  pun diubah. Jika satu blok gagal, tidak ada file yang berubah.
- **Penulisan atomik**: file ditulis ke file sementara di direktori yang sama
  lalu di-`os.replace`. File baru dibuat dengan `O_EXCL`/hard-link atomik
  sehingga tidak pernah menimpa file yang sudah ada. File baru mengikuti umask
  proses (`0666 & ~umask`) tanpa memanggil `os.umask()` global; file yang sudah
  ada mempertahankan modenya, dan restore backup memakai mode asli eksplisit.
  Mode eksplisit diterapkan lewat descriptor (`os.fchmod()`) ke file sementara
  sebelum publikasi; kegagalan `chmod`/`fchmod` tidak pernah diabaikan, operasi
  dibatalkan, file sementara dihapus, dan pada penulisan atomik file tujuan
  lama dipertahankan. Fallback `O_EXCL` membersihkan target yang baru dibuat
  hanya jika masih file yang sama, sehingga pengganti eksternal tidak terhapus.
  Non-dirfd fallback dan Windows memakai aturan mode yang sama sesuai dukungan
  platform (lihat Keterbatasan yang diketahui).
- **Deteksi perubahan bersamaan**: sebelum commit, path divalidasi ulang
  (symlink parent/target, containment, tipe file) dan isi file dibandingkan
  dengan snapshot perencanaan; perubahan eksternal membatalkan transaksi.
- **Rollback**: kegagalan saat commit mengembalikan seluruh perubahan ke
  kondisi awal. File yang dihapus dipulihkan dengan create atomik no-clobber
  dan mode aslinya; file yang dimodifikasi ditulis ulang secara atomik dengan
  mode aslinya. Target eksternal yang muncul tidak ditimpa/dihapus dan symlink
  tidak diikuti. Kegagalan rollback, termasuk kegagalan pemulihan mode
  (`chmod`/`fchmod`), dilaporkan sebagai `rollback TIDAK lengkap` dan backup
  dipertahankan; rollback tidak pernah melaporkan sukses bila izin asli belum
  dipulihkan.
- **TOCTOU POSIX**: pada platform dengan dukungan `dir_fd`, root tepercaya
  dibuka lebih dulu lalu komponen parent ditelusuri satu per satu dengan
  `dir_fd` dan flag `O_DIRECTORY | O_NOFOLLOW`; operasi baca/tulis/hapus/rmdir
  dilakukan relatif terhadap descriptor parent. Fallback tanpa `dir_fd`
  (termasuk Windows) tetap memvalidasi path/lstat dan isi file, tetapi tidak
  memberi perlindungan penuh terhadap race komponen ancestor.
- **Batas kepercayaan backup**: direktori backup adalah input yang harus
  tepercaya. CLI `undo` secara default mewajibkan target manifest sama dengan
  direktori kerja; bila target berbeda, pengguna harus menyebutkannya eksplisit
  dengan `--target DIR`.
- **Konflik undo**: manifest menyimpan ukuran dan SHA-256 isi pasca-patch.
  Perubahan file setelah apply memblokir undo kecuali `--force`.
- **Preservasi byte**: encoding, newline per baris (LF/CRLF/campuran),
  ada/tidaknya newline akhir, dan mode file POSIX dipertahankan. File biner
  (NUL / UTF-32 / UTF-8 tidak valid) ditolak.
- **Keamanan modul**: launcher memvalidasi runtime bundled tanpa fallback
  diam-diam, varian Single memvalidasi interpreter eksternal (versi + modul),
  dan `customize.sh` hanya menulis izin/konteks di dalam `$MODPATH`. Tidak ada
  service boot, cron, atau patching otomatis.

## Perubahan perilaku (breaking) dibanding versi awal

- Header kini harus `# pypatch v1` atau `# pypatch v2`; header lain ditolak.
- Backup default memakai `.pypatch-backup/backup_NNN/` dengan `manifest.json`
  dan `original_files/`, bukan direktori temp sistem. Manifest lama format v3
  tetap dapat dibaca/di-undo dengan aturan kompatibilitas.
- `undo` tanpa argumen kini berarti `latest`; backup tidak dihapus otomatis
  setelah undo.
- `apply` mencetak `Backup:`, `ID:`, dan `Undo:` untuk memudahkan rollback.
- Perilaku lama yang dahulu diam-diam menerima input tidak aman (traversal,
  duplikat delete, `0+` diabaikan, menimpa file baru, rename) tetap ditolak
  seperti pada rilis 1.x.

## Keterbatasan yang diketahui

- File biner bukan target patch teks.
- Reverse tidak dapat memulihkan isi `delete file` bila patch tidak menyertakan
  baris asli (tanpa `-`); kasus ini ditolak, bukan ditebak.
- Representasi patch tidak menyimpan metadata newline-akhir-file untuk operasi
  yang tidak menyentuh baris terakhir; reverse patch dengan perubahan newline
  akhir dapat memerlukan penyesuaian manual. Operasi yang menyentuh baris akhir
  dipertahankan semantiknya.
- Pada platform tanpa dukungan `dir_fd`/`O_NOFOLLOW` (termasuk Windows),
  deteksi perubahan bersamaan tidak dapat menutup sepenuhnya celah TOCTOU pada
  komponen ancestor karena keterbatasan platform; validasi ulang path/lstat
  tetap dilakukan.
- Pada Windows atau filesystem tanpa mode bit POSIX lengkap, `chmod`/`fchmod`
  tidak dapat merepresentasikan izin POSIX secara persis (umumnya hanya
  atribut read-only); alat memakai semantik mode yang didukung platform dan
  tetap melaporkan kegagalan operasi mode, tetapi tidak mengklaim pemulihan
  izin POSIX eksak di luar POSIX.
- Diff zero-context hasil `convert` tidak memuat newline akhir file maupun
  jumlah baris aktual untuk `delete file` tanpa operasi; gunakan `-d`.
- Varian Built-in hanya untuk **arm64-v8a** (AArch64) dengan linker Android
  standar; arsitektur lain belum disediakan.
- Instalasi nyata lewat Magisk/KernelSU/APatch dan eksekusi runtime arm64 di
  perangkat Android belum dapat dijalankan di lingkungan build Windows; lihat
  bagian Verifikasi.

## Konversi ke unified diff

`convert` menghasilkan diff zero-context (cocok untuk `git apply
--unidiff-zero`). Dengan `-d DIR`, alat membaca file asli dan menghasilkan diff
berkonteks yang kompatibel dengan `git apply` biasa, termasuk penanda
`\ No newline at end of file`, CRLF, file baru, dan file kosong. Output selalu
ditulis sebagai byte LF.

## Struktur repositori

```text
Faa-PyPatch/
├── build/
│   ├── build.py              # satu source → dua ZIP di dist/
│   └── config/               # module.json + variants.json
├── module/
│   ├── common/               # module.prop dirender, customize.sh, launcher, META-INF
│   ├── built-in/             # runtime CPython 3.14.7 arm64 privat + variant marker
│   └── single/               # variant marker tanpa runtime
├── standalone_file/
│   └── pypatch.py            # salinan CLI untuk pengguna non-modul
├── pypatch.py                # source utama PyPatch CLI 2.0.2
├── patches/                  # contoh patch pengujian/manual
├── tests/                    # test suite CLI + modul/packaging
├── docs/                     # situs GitHub Pages ID/EN
├── README.md                 # dokumentasi Indonesia
├── README_EN.md              # dokumentasi English (parity)
├── LICENSE                   # MIT © 2026 Faa Ramadhan
├── requirements-dev.txt
├── .gitignore
└── .gitattributes
```

## Build dan verifikasi

```text
python build/build.py                 # build kedua varian ke dist/
python build/build.py --check         # validasi tanpa menulis ZIP
python build/build.py --variant built-in --output-dir dist
python build/build.py --variant single --output-dir dist
```

Build akan memvalidasi metadata `module.prop`, versi CLI vs `cliVersion`,
konsistensi nama artifact, line ending LF, permission executable di ZIP, file
terlarang/cache, integritas ZIP, serta ELF AArch64 + linker
`/system/bin/linker64` + versi Python pada runtime Built-in. Output deterministik
(fixed timestamp, urutan entry, kompresi tetap) dan `dist/SHA256SUMS.txt`
mencatat SHA-256 tiap artifact.

Menjalankan test:

```text
python -m pytest -q
python -m ruff check build tests
```

Status verifikasi saat ini:

- Build ZIP, validasi struktur, dan test otomatis dijalankan di host Windows
  dengan Git Bash/Python 3.15.
- Pengujian launcher/customize dilakukan dengan simulasi tree modul dan Python
  mock/nyata di host; **belum** diuji flash dan eksekusi pada perangkat Android
  fisik/emulator arm64. Sebelum rilis publik, lakukan uji asap di perangkat:
  `pypatch --version`, `pypatch preview/apply/undo` pada folder sementara, cek
  `customize.sh` di Magisk/KernelSU/APatch, dan uninstall bersih.

## Lisensi dan kredit

- Kode modul, build system, dokumentasi, dan CLI PyPatch: **MIT License**,
  Copyright (c) 2026 Faa Ramadhan. Lihat [LICENSE](LICENSE).
- Runtime Built-in: CPython 3.14.7 di bawah **PSF License Agreement** (salinan
  ada di `system/lib64/faapypatch/lib/python3.14/LICENSE.txt` di dalam ZIP);
  packaging metadata dari Faa Magisk Python (MIT, lihat
  `system/etc/faapypatch/runtime/LICENSE-Magisk-Python.txt`).
- Proyek terkait oleh Faa Ramadhan: Faa Magisk Python (`faapython`), Faa
  Python3 (`faapythn`), Faa PyVim (`faapyvim`).
