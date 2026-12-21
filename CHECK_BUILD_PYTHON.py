import sys, struct
if sys.platform != "win32" or struct.calcsize("P") != 8 or sys.version_info[:2] != (3, 12):
    raise SystemExit("Python 3.12 x64 para Windows necessario.")
print("Python 3.12 x64 OK")
