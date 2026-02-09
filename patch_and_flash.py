import struct
import zlib
import subprocess
import sys
import os
import re

STEAMVR_BIN = r'C:\Program Files (x86)\Steam\steamapps\common\SteamVR\tools\lighthouse\bin\win32'
ORIG_EXE = os.path.join(STEAMVR_BIN, 'lighthouse_watchman_update.exe')
PATCHED_EXE = os.path.join(STEAMVR_BIN, 'lighthouse_watchman_update_patched.exe')
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ORIG_FW = os.path.join(SCRIPT_DIR, 'watchmanv3_app.fw')
PATCHED_FW = os.path.join(SCRIPT_DIR, 'watchmanv3_app_patched.fw')


def detect_trackers():
    console = os.path.join(STEAMVR_BIN, 'lighthouse_console.exe')
    result = subprocess.run(
        console, input='quit\n', capture_output=True, text=True, timeout=15
    )
    serials = re.findall(r'(LHR-[A-F0-9]+)', result.stdout)
    return list(dict.fromkeys(serials))  # dedupe, preserve order


def patch_exe():
    if os.path.exists(PATCHED_EXE):
        exe = open(PATCHED_EXE, 'rb').read()
        if exe[0xDF14:0xDF1A] == b'\x90' * 6:
            print("  Already patched, skipping")
            return

    exe = bytearray(open(ORIG_EXE, 'rb').read())

    # NOP out signing validation JE at VA 0x40EB14 (file offset 0xDF14)
    expected = bytes([0x0F, 0x84, 0x4F, 0x01, 0x00, 0x00])
    actual = bytes(exe[0xDF14:0xDF1A])
    assert actual == expected, (
        f"Signing check bytes mismatch: expected {expected.hex()}, got {actual.hex()}"
    )
    exe[0xDF14:0xDF1A] = b'\x90' * 6
    open(PATCHED_EXE, 'wb').write(exe)
    print("  Patched signing validation check")


def patch_firmware():
    if os.path.exists(PATCHED_FW):
        print("  Already exists, skipping")
        return

    orig_fw = open(ORIG_FW, 'rb').read()
    obj = zlib.decompressobj()
    data = bytearray(obj.decompress(orig_fw))
    trailer = bytearray(obj.unused_data)

    assert data[0xB558:0xB55A] == b'\x00\x21', "Patch 1 location mismatch"
    assert data[0x566A:0x566C] == b'\x26\xD1', "Patch 2 location mismatch"

    data[0xB558] = 0x01  # batt_auto_off_disable default: 0 -> 1
    data[0x566B] = 0xE0  # bne -> b (skip battery shutdown)

    new_zlib = zlib.compress(bytes(data), 9)
    new_crc = zlib.crc32(new_zlib) & 0xFFFFFFFF
    struct.pack_into('<I', trailer, 8, len(new_zlib))
    struct.pack_into('<I', trailer, 12, new_crc)

    patched = new_zlib + bytes(trailer)
    open(PATCHED_FW, 'wb').write(patched)
    print(f"  Created ({len(patched)} bytes)")


def flash(serial):
    cmd = [
        PATCHED_EXE, '-mw3', '-s', serial,
        '--force-update', '--target=application', PATCHED_FW,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=STEAMVR_BIN)
    print(result.stdout)
    if result.stderr:
        print(result.stderr)
    return result.returncode == 0


def main():
    print("=== Vive Tracker Firmware Patcher ===\n")

    print("[1/3] Patching updater exe...")
    patch_exe()

    print("[2/3] Patching firmware...")
    patch_firmware()

    print("[3/3] Detecting trackers...")
    trackers = detect_trackers()
    if not trackers:
        print("  No trackers found. Connect a tracker via USB and retry.")
        sys.exit(1)

    serial = sys.argv[1] if len(sys.argv) > 1 else None

    if serial:
        if serial not in trackers:
            print(f"  Serial {serial} not found. Detected: {', '.join(trackers)}")
            sys.exit(1)
        targets = [serial]
    elif len(trackers) == 1:
        targets = trackers
    else:
        print(f"  Multiple trackers detected: {', '.join(trackers)}")
        print("  Specify one: python patch_and_flash.py LHR-XXXXXXXX")
        print("  Or flash all: python patch_and_flash.py --all")
        if len(sys.argv) > 1 and sys.argv[1] == '--all':
            targets = trackers
        else:
            sys.exit(1)

    for s in targets:
        print(f"\n  Flashing {s}...")
        if flash(s):
            print(f"  {s}: OK")
        else:
            print(f"  {s}: FAILED")
            sys.exit(1)

    print("\nDone.")


if __name__ == '__main__':
    main()
