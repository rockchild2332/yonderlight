# Third-party notices / 第三方许可

Yonderlight project code uses MIT. The following separately licensed packages retain their own terms. Original license texts from the build environment are included in `third_party_licenses/`. The exact pystray source is retained in `third_party_source/` for downstream rebuilding. This is not a declaration that artwork or external services are MIT licensed.

|Component|Version|Declared license|Included files|
|---|---|---|---|
|Pillow|13.0.0|MIT-CMU|1|
|pystray|0.19.5|LGPLv3|2|
|pywin32|312|PSF|7|
|six|1.17.0|MIT|1|
|pyinstaller|6.22.3|GPLv2-or-later with a special exception which allows to use PyInstaller to build and distribute non-free programs (including commercial ones)|1|
|packaging|26.4|Apache-2.0 OR BSD-2-Clause|3|
|altgraph|0.17.5|MIT|1|

Python PSF license and available Tcl/Tk license terms are separately included. Please review the included license texts for the full conditions. Pillow binary wheels may include additional libraries covered by the Pillow notice. Artwork remains covered by its individual Commons license.

## Rebuilding with a modified pystray library

The complete Python application source and bundled pystray Python sources are provided. Use a Python 3.14 environment with the pinned build dependencies. Modify `third_party_source/pystray-0.19.5/pystray` as permitted by LGPLv3; set `PYTHONPATH` to the containing directory and rebuild using `python tools/verify_release.py --build`. The runtime package and build tools are not a restriction on user modification. The LGPL license texts accompany both source and binary.

Upstream source: https://github.com/moses-palmer/pystray (v0.19.5); Python: https://www.python.org/ ; Pillow: https://python-pillow.org/ ; pywin32: https://github.com/mhammond/pywin32 ; PyInstaller: https://pyinstaller.org/ .
