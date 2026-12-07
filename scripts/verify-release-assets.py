"""Require all four binaries and write checksums before publishing a release."""
import hashlib
from pathlib import Path
import sys
import tarfile
import zipfile


def main():
    folder, tag = Path(sys.argv[1]), sys.argv[2]
    version = tag.removeprefix("V")
    names = [f"LinkLab-{version}-windows-x64-wpf.zip", f"LinkLab-{version}-windows-x64-qt.zip", f"LinkLab-{version}-linux-amd64-qt.tar.gz", f"LinkLab-{version}-linux-arm64-qt.tar.gz"]
    for name in names:
        path = folder / name
        if not path.is_file():
            raise RuntimeError(f"Missing release package: {name}")
        if name.endswith(".zip"):
            with zipfile.ZipFile(path) as stream:
                expected = "LinkLab.exe" if "wpf" in name else "LinkLabQt.exe"
                executable = next((item for item in stream.namelist() if item.endswith("/" + expected)), None)
                data = stream.read(executable) if executable else b""
                pe_offset = int.from_bytes(data[60:64], "little")
                if data[:2] != b"MZ" or data[pe_offset:pe_offset + 6] != b"PE\x00\x00\x64\x86":
                    raise RuntimeError(f"Missing Windows executable: {name}")
        else:
            with tarfile.open(path) as stream:
                executable = next(item for item in stream.getmembers() if item.name.endswith("/LinkLabQt"))
                header = stream.extractfile(executable).read(20)
                architecture = int.from_bytes(header[18:20], "little")
                if not executable.mode & 0o111 or header[:4] != b"\x7fELF" or architecture != (183 if "arm64" in name else 62):
                    raise RuntimeError("Linux asset is not an executable ELF")
    checksums = []
    for name in names:
        with (folder / name).open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
            checksums.append(f"{digest.hexdigest()}  {name}\n")
    (folder / "SHA256SUMS.txt").write_text("".join(checksums), encoding="utf-8")
    print("Verified all four native executables/architectures and generated SHA256SUMS.txt")


if __name__ == "__main__":
    main()
