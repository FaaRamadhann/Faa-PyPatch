#!/system/bin/sh
# Faa PyPatch - customize.sh (Magisk / KernelSU / APatch)
#
# Modul tidak melakukan patching otomatis dan tidak memasang service boot.
# Seluruh file hanya berada di dalam $MODPATH (mount systemless /system);
# CLI dipanggil manual lewat: pypatch <perintah>
#
# Dua varian:
#   Built-in : membawa CPython 3.14.7 arm64 + standard library secara privat
#              di /system/lib64/faapypatch (tidak memasang /system/bin/python3).
#   Single   : tanpa Python; memakai Python 3.10+ dari modul Python luar
#              Faa Magisk Python (faapython) ATAU Faa Python3 (faapythn).
#              Pasang salah satu saja.

SKIPUNZIP=0

if [ -z "$MODPATH" ]; then
  MODPATH="/data/adb/modules/faapypatch"
fi

if ! command -v ui_print >/dev/null 2>&1; then
  ui_print() { echo "$1"; }
fi
if ! command -v abort >/dev/null 2>&1; then
  abort() { echo "$1" >&2; exit 1; }
fi

MODVER="1.0.0"
if [ -f "$MODPATH/module.prop" ]; then
  MODVER=$(grep '^version=' "$MODPATH/module.prop" 2>/dev/null | cut -d= -f2)
  [ -z "$MODVER" ] && MODVER="1.0.0"
fi

CLI="$MODPATH/system/etc/faapypatch/pypatch.py"
PYTHON="$MODPATH/system/bin/faapypatch-python3.14"
PYHOME="$MODPATH/system/lib64/faapypatch"
STDLIB="$PYHOME/lib/python3.14"
PYDYN="$STDLIB/lib-dynload"
VARIANT_FILE="$MODPATH/system/etc/faapypatch/variant"

VARIANT=""
if [ -f "$VARIANT_FILE" ]; then
  while IFS='=' read -r KEY VALUE; do
    if [ "$KEY" = "variant" ]; then
      VARIANT="$VALUE"
    fi
  done < "$VARIANT_FILE"
fi
case "$VARIANT" in
  built-in|single) ;;
  *)
    if [ -f "$PYTHON" ]; then
      VARIANT="built-in"
    else
      VARIANT="single"
    fi
    ;;
esac

ui_print " "
ui_print "   =========================================="
ui_print "      Faa PyPatch v$MODVER"
ui_print "      alat patch teks baris-perintah"
ui_print "      varian: $VARIANT"
ui_print "      oleh Faa Ramadhan"
ui_print "   =========================================="
ui_print " "

ui_print "- Mengatur izin (permission)..."
if command -v set_perm_recursive >/dev/null 2>&1; then
  set_perm_recursive "$MODPATH" 0 0 0755 0644
  if [ -d "$MODPATH/system/bin" ]; then
    set_perm_recursive "$MODPATH/system/bin" 0 0 0755 0755
  fi
  if [ -d "$MODPATH/system/lib64" ]; then
    set_perm_recursive "$MODPATH/system/lib64" 0 0 0755 0644
  fi
else
  chmod 0755 "$MODPATH" 2>/dev/null || true
  if [ -d "$MODPATH/system/bin" ]; then
    chmod -R 0755 "$MODPATH/system/bin" 2>/dev/null || true
  fi
  if [ -d "$MODPATH/system/lib64" ]; then
    chmod -R u+rwX,go+rX,go-w "$MODPATH/system/lib64" 2>/dev/null || true
  fi
fi

for EXEEX in "$MODPATH/customize.sh" \
               "$MODPATH/META-INF/com/google/android/update-binary" \
               "$MODPATH/system/bin/pypatch" \
               "$PYTHON"
do
  [ -f "$EXEEX" ] || continue
  if command -v set_perm >/dev/null 2>&1; then
    set_perm "$EXEEX" 0 0 0755 2>/dev/null || chmod 0755 "$EXEEX" 2>/dev/null || true
  else
    chmod 0755 "$EXEEX" 2>/dev/null || true
  fi
done

if command -v chcon >/dev/null 2>&1; then
  chcon -R u:object_r:shell_exec:s0 "$MODPATH/system/bin" 2>/dev/null || true
  chcon -R u:object_r:system_file:s0 "$MODPATH/system/etc/faapypatch" 2>/dev/null || true
  if [ -d "$MODPATH/system/lib64" ]; then
    chcon -R u:object_r:system_file:s0 "$MODPATH/system/lib64" 2>/dev/null || true
  fi
fi

if [ "$VARIANT" = "built-in" ]; then
  if [ ! -f "$PYTHON" ] || [ ! -x "$PYTHON" ] || \
     [ ! -f "$PYHOME/libpython3.14.so" ] || \
     [ ! -d "$STDLIB" ] || [ ! -d "$PYDYN" ]; then
    ui_print "! ERROR: runtime Python 3.14.7 bundled tidak lengkap."
    abort "! Reinstall ZIP faa-pypatch varian Built-in."
  fi

  ui_print "- Memeriksa runtime Python bundled..."
  RUNTIME_OUT=$(PYTHONHOME="$PYHOME" \
    LD_LIBRARY_PATH="$PYDYN:$PYHOME" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
      "$PYTHON" -c 'import sys; print(sys.version.split()[0])' 2>&1)
  RUNTIME_RC=$?
  if [ "$RUNTIME_RC" -eq 0 ]; then
    ui_print "- Runtime: Python $RUNTIME_OUT (arm64, privat di /system/lib64/faapypatch)"
  else
    ui_print "! Peringatan: runtime Python belum bisa dieksekusi saat instalasi:"
    ui_print "! $RUNTIME_OUT"
    ui_print "! Modul tetap dipasang; coba reboot lalu jalankan: pypatch --version"
  fi

  if [ -f "$CLI" ]; then
    CLI_OUT=$(PYTHONHOME="$PYHOME" \
      LD_LIBRARY_PATH="$PYDYN:$PYHOME" \
      PYTHONDONTWRITEBYTECODE=1 \
      PYTHONNOUSERSITE=1 \
        "$PYTHON" "$CLI" --version 2>&1)
    CLI_RC=$?
    if [ "$CLI_RC" -eq 0 ]; then
      ui_print "- PyPatch CLI: $CLI_OUT"
      ui_print "- OK: modul siap dipakai."
    else
      ui_print "! Peringatan: tes PyPatch CLI gagal (kode $CLI_RC):"
      ui_print "! $CLI_OUT"
      ui_print "! Coba reboot lalu jalankan: pypatch --version"
    fi
  else
    ui_print "! Peringatan: $CLI tidak ditemukan."
  fi
else
  ui_print "- Varian Single: mencari modul Python luar yang aktif..."
  FOUND_MODULES=""
  for BASE in /data/adb/modules /data/adb/modules_update; do
    [ -d "$BASE" ] || continue
    for DIR in "$BASE"/*; do
      [ -d "$DIR" ] || continue
      ID="${DIR##*/}"
      [ "$ID" = "faapypatch" ] && continue
      [ -e "$DIR/disable" ] && continue
      [ -e "$DIR/remove" ] && continue
      [ -f "$DIR/system/bin/python3" ] || continue
      case " $FOUND_MODULES " in
        *" $ID "*) continue ;;
      esac
      FOUND_MODULES="${FOUND_MODULES}${FOUND_MODULES:+ }$ID"
    done
  done

  MOD_COUNT=0
  for ID in $FOUND_MODULES; do
    MOD_COUNT=$((MOD_COUNT + 1))
  done
  if [ "$MOD_COUNT" -eq 0 ]; then
    ui_print "! Peringatan: belum ada modul Python luar yang terdeteksi saat instalasi."
  elif [ "$MOD_COUNT" -eq 1 ]; then
    ui_print "- Modul Python terdeteksi: $FOUND_MODULES"
  else
    ui_print "! Peringatan: ada $MOD_COUNT modul Python terpasang: $FOUND_MODULES"
    ui_print "! Gunakan SALAH SATU saja (faapython ATAU faapythn); keduanya"
    ui_print "! memasang /system/bin/python3 sehingga bisa saling bentrok."
  fi

  PYBIN=""
  for CANDIDATE in python3 python; do
    if command -v "$CANDIDATE" >/dev/null 2>&1; then
      PYBIN=$(command -v "$CANDIDATE")
      break
    fi
  done

  if [ -n "$PYBIN" ] && [ -f "$CLI" ]; then
    PY_OUT=$("$PYBIN" "$CLI" --version 2>&1)
    PY_RC=$?
    if [ "$PY_RC" -eq 0 ]; then
      ui_print "- Python eksternal: $PYBIN"
      ui_print "- PyPatch CLI: $PY_OUT"
      ui_print "- OK: PyPatch siap dipakai."
    else
      ui_print "! Peringatan: $PYBIN gagal menjalankan PyPatch (kode $PY_RC):"
      ui_print "! $PY_OUT"
      ui_print "! Pastikan Python 3.10+ dan modul Python aktif setelah reboot."
    fi
  else
    ui_print "! Peringatan: python3/python belum aktif saat instalasi."
    ui_print "! Varian Single butuh salah satu modul Python:"
    ui_print "!   - Faa Magisk Python (id: faapython)"
    ui_print "!   - Faa Python3 (id: faapythn)"
    ui_print "! Pasang satu modul saja, reboot, lalu jalankan: pypatch --version"
  fi
fi

ui_print " "
ui_print "- Instalasi selesai. Tidak ada patching otomatis atau service boot."
ui_print "- Reboot bila perlu, lalu jalankan manual: pypatch --help"
if [ "$VARIANT" = "single" ]; then
  ui_print "- Ingat: varian Single memakai salah satu modul Python luar saja."
fi
ui_print " "
