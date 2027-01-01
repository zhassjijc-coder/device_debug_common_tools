"""Build and verify a portable Qt folder on the target OS; no cross-compilation."""
from __future__ import annotations

import argparse
import ast
import importlib.metadata
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
import tomllib
import xml.etree.ElementTree as ET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocr-from", type=Path, help="Windows WPF publish folder containing x64/ and tessdata/")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    project = root / "linux_ubuntu"
    machine = platform.machine().lower()
    if sys.platform not in ("win32", "linux") or machine not in ("amd64", "x86_64", "arm64", "aarch64") or (sys.platform == "win32" and machine not in ("amd64", "x86_64")):
        raise SystemExit("Release builds require Windows x64 or Linux AMD64/ARM64")
    tree = ast.parse((project / "src/linklab/__init__.py").read_text(encoding="utf-8"))
    version = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "__version__" for t in node.targets))
    metadata_version = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    wpf_version = ET.parse(root / "windows/src/LinkLab.App/LinkLab.App.csproj").findtext("PropertyGroup/Version")
    if not version == metadata_version == wpf_version:
        raise RuntimeError("WPF, Qt and pyproject versions must match")
    target = "windows" if sys.platform == "win32" else "linux"
    architecture = "x64" if target == "windows" else "arm64" if machine in ("arm64", "aarch64") else "amd64"
    name = f"LinkLab-{version}-{target}-{architecture}-qt"
    artifacts = project / "artifacts"
    artifacts.mkdir(exist_ok=True)
    output = artifacts / "release-assets"
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="qt-build-", dir=artifacts) as temporary:
        work = Path(temporary)
        command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
                   "--name", "LinkLabQt", "--distpath", str(work / "dist"), "--workpath", str(work / "build"),
                   "--specpath", str(work), "--paths", str(project / "src"),
                   "--collect-all", "asyncua", "--collect-submodules", "linklab", "--hidden-import", "PySide6.QtSvg",
                   "--add-data", f"{project / 'src/linklab/assets'}:linklab/assets"]
        if target == "windows":
            command += ["--icon", str(root / "windows/src/LinkLab.App/Assets/LinkLab.ico")]
        command.append(str(project / "main.py"))
        subprocess.run(command, check=True, cwd=root)
        bundle = work / name
        shutil.move(str(work / "dist/LinkLabQt"), bundle)
        for filename in ("LICENSE", "THIRD-PARTY-NOTICES.md", "README.md", "README.en.md"):
            shutil.copy2(project / filename, bundle / filename)
        shutil.copytree(project / "docs", bundle / "docs")
        licenses = bundle / "licenses"
        licenses.mkdir()
        for distribution in importlib.metadata.distributions():
            for item in distribution.files or ():
                parts = item.as_posix().lower()
                if ".dist-info/" in parts and any(word in parts for word in ("license", "copying", "notice")):
                    source = Path(distribution.locate_file(item))
                    if source.is_file():
                        destination = licenses / distribution.metadata["Name"] / Path(*item.parts[1:])
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, destination)
        for filename in ("LICENSE.txt", "LICENSE"):
            source = Path(sys.base_prefix) / filename
            if source.is_file():
                shutil.copy2(source, licenses / "Python-LICENSE.txt")
                break
        if target == "windows" and args.ocr_from:
            for folder in ("x64", "tessdata", "licenses"):
                source = args.ocr_from / folder
                if not source.is_dir():
                    raise RuntimeError(f"Missing OCR redistributable folder: {source}")
                shutil.copytree(source, bundle / folder, dirs_exist_ok=True)
            shutil.copy2(root / "windows/THIRD-PARTY-NOTICES.md", licenses / "Windows-OCR-NOTICES.md")
        executable = bundle / ("LinkLabQt.exe" if target == "windows" else "LinkLabQt")
        report = artifacts / f"packaged-smoke-{target}-{architecture}"
        report.mkdir(exist_ok=True)
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        # Launch away from the checkout; frozen imports/assets must be self-contained.
        subprocess.run([str(executable), "--smoke-test", str(report)], cwd=bundle, env=env, check=True, timeout=180)
        text = (report / "result.txt").read_text(encoding="utf-8")
        if "FAIL" in text or "PASS" not in text:
            raise RuntimeError(text)
        print(text)
        if target == "windows":
            archive = output / f"{name}.zip"
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as stream:
                for path in sorted(bundle.rglob("*")):
                    if path.is_file():
                        stream.write(path, path.relative_to(work))
        else:
            archive = output / f"{name}.tar.gz"
            with tarfile.open(archive, "w:gz") as stream:
                stream.add(bundle, arcname=name)
        print(archive)


if __name__ == "__main__":
    main()
