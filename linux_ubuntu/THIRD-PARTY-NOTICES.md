# Device Debug Tools · Third-party components (Python Qt)

The Python Qt edition of Device Debug Tools (设备联调工具) installs source-development dependencies through pip. Portable releases bundle the CPython interpreter and dynamically loaded Qt/Python libraries using PyInstaller; their notices are retained in `licenses/`. No HslCommunication, commercial PLC SDK or virtual serial driver is included.

| Component | Version / purpose | License and upstream |
| --- | --- | --- |
| PySide6 / Shiboken6 / Qt | 6.8.3, Qt Widgets desktop UI | LGPLv3/GPLv3/commercial alternatives; this application uses Qt Core/Gui/Widgets/Network through the official dynamic Python packages. [Qt for Python](https://doc.qt.io/qtforpython-6/), [licensing](https://doc.qt.io/qtforpython-6/licenses.html), [source](https://code.qt.io/cgit/pyside/pyside-setup.git/) |
| pySerial | 3.5, serial communication | BSD-3-Clause; [license/source](https://github.com/pyserial/pyserial/blob/v3.5/LICENSE.txt) |
| asyncua | 3.0.1 for Python 3.11+, 1.1.8 for Python 3.10, OPC UA client | LGPL-3.0-or-later, [source](https://github.com/FreeOpcUa/opcua-asyncio). Portable releases include the package sources and license. |
| Eclipse Paho MQTT Python | 2.1.0, MQTT | EPL-2.0 / EDL-1.0 alternatives; [license/source](https://github.com/eclipse-paho/paho.mqtt.python/tree/v2.1.0) |
| python-xlib | 0.33, Linux X11 shortcuts | LGPL-2.1-or-later; [license/source](https://github.com/python-xlib/python-xlib) |
| six | transitive dependency of python-xlib | MIT; [source](https://github.com/benjaminp/six) |
| CPython | Python 3.12 runtime in portable releases | PSF License; [license/source](https://docs.python.org/3.12/license.html) |
| PyInstaller | 6.22.3, build tool and executable bootloader | GPL-2.0-or-later with bootloader distribution exception; [license/source](https://github.com/pyinstaller/pyinstaller/tree/v6.22.3) |
| Tesseract | optional local executable; Windows DLL fallback | Apache-2.0; [engine source](https://github.com/tesseract-ocr/tesseract), [language models](https://github.com/tesseract-ocr/tessdata_fast) |

Ubuntu OCR libraries/language packages are installed by the user using the distribution package manager. When using the existing Windows engine/model fallback, retain that edition's [notices and licenses](../windows/THIRD-PARTY-NOTICES.md). Redistributing a runtime or a packaged binary requires retaining the applicable upstream notices and license terms; the combined source archive excludes `.venv` and other installed libraries.

The Windows Qt portable package includes the Windows edition's Tesseract/Leptonica DLLs, language models and notices. Qt remains dynamically linked in the portable directory; retain `_internal/` and `licenses/`, which also allow replacement of compatible LGPL libraries. Upstream Qt/PySide source is linked above; the corresponding Qt version is 6.8.3. Packages contain no modifications to Qt/PySide. The project's MIT license does not replace third-party license requirements.

PLC and Modbus framing is implemented independently in Python using the corresponding Windows source as the behavior reference. ZLAN configuration implements the [published UDP management protocol](https://www.zlmcu.com/download/UDP_port_protocol.pdf); the vendor's utility, DLLs, protocol PDF and embedded SDK credentials are not redistributed.
