"""Package the x64 CPython used by CI, isolated from PATH and site packages."""
from pathlib import Path
import sys
import struct
import zipfile
import io


def bundle(archive):
    base = Path(sys.base_prefix)
    if sys.platform != "win32" or struct.calcsize("P") != 8 or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Build Windows releases with x64 CPython 3.12 on Windows")
    prefix = "KnowledgeSync/runtime/"
    files = ["python.exe", "pythonw.exe", "python312.dll", "python3.dll",
             "vcruntime140.dll", "LICENSE.txt"]
    if (base/"vcruntime140_1.dll").is_file():
        files.append("vcruntime140_1.dll")
    for name in files:
        archive.write(base/name, prefix+name)
    for path in sorted((base/"DLLs").iterdir()):
        if path.suffix.lower() in {".dll", ".pyd"} and not path.name.startswith(
                ("tk", "tcl", "_tkinter", "_test", "xxlimited")):
            archive.write(path, prefix+path.name)
    # Keep the Python sources in one file to avoid long paths on extraction.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as lib:
        for path in sorted((base/"Lib").rglob("*.py")):
            rel = path.relative_to(base/"Lib")
            if not set(rel.parts).intersection({"site-packages", "test", "tests", "idlelib",
                                                "tkinter", "turtledemo", "ensurepip"}):
                lib.write(path, rel.as_posix())
    archive.writestr(prefix+"python312.zip", buf.getvalue())
    archive.writestr(prefix+"python312._pth", "python312.zip\n.\n..\n")
