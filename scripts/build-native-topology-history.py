#!/usr/bin/env python3
"""Build the fixed OCCT history method without changing the installed OCP wheel."""
import argparse
import ast
import hashlib
import importlib.metadata
import json
import mmap
import os
import platform
import re
import shlex
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OCP_VERSION = "7.9.3.1.1"
SOURCES = {
    "occt": ("https://codeload.github.com/Open-Cascade-SAS/OCCT/tar.gz/refs/tags/V7_9_3",
             "5ecf094ec6b12d5413dfb851d8c3590c354058aee556e32e408bdfbf8c357d57"),
    "pybind11": ("https://codeload.github.com/pybind/pybind11/tar.gz/refs/tags/v2.13.6",
                 "e08cb87f4773da97fa7b5f035de8763abc656d87d5773e62f6da0587d1f0ec20"),
}
MODULES = ("TKOffset", "TKFillet", "TKBool", "TKBO", "TKShHealing", "TKPrim", "TKTopAlgo",
           "TKGeomAlgo", "TKBRep", "TKGeomBase", "TKG3d", "TKG2d", "TKMath", "TKernel", "TKXSBase", "TKDESTEP")


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(data)
    return value.hexdigest()


def source_archive(cache, name):
    url, expected = SOURCES[name]
    path = cache / (name + ".tar.gz")
    if not path.exists():
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as stream:
            while data := response.read(1024 * 1024):
                stream.write(data)
        if digest(partial) != expected:
            raise ValueError(f"Downloaded {name} checksum mismatch: {partial}")
        partial.replace(path)
    if digest(path) != expected:
        raise ValueError(f"Cached {name} checksum mismatch; remove {path} and rebuild")
    return path


def extract_headers(archive, output, name):
    output.mkdir(parents=True, exist_ok=True)
    written = {}
    version_template = None
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            if not member.isfile():
                continue
            parts = Path(member.name).parts
            if ".." in parts or Path(member.name).is_absolute():
                raise ValueError("Unsafe native source archive path: " + member.name)
            if name == "occt":
                if member.name.endswith("/Standard_Version.hxx.in"):
                    version_template = source.extractfile(member).read().decode()
                if "/src/" not in member.name or Path(member.name).suffix not in (".hxx", ".lxx", ".gxx", ".pxx", ".ixx"):
                    continue
                relative = Path(member.name).name
            else:
                if "/include/" not in member.name:
                    continue
                relative = member.name.split("/include/", 1)[1]
            data = source.extractfile(member).read()
            if relative in written and written[relative] != data:
                raise ValueError("Conflicting native source headers: " + relative)
            written[relative] = data
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    if name == "occt":
        if version_template is None:
            raise ValueError("Official OCCT version template is missing")
        values = {"OCC_VERSION_MAJOR": "7", "OCC_VERSION_MINOR": "9", "OCC_VERSION_MAINTENANCE": "3",
                  "SET_OCC_VERSION_DEVELOPMENT": "// Official V7_9_3 release.", "OCCT_VERSION_DATE": ""}
        for key, value in values.items():
            version_template = version_template.replace("@" + key + "@", value)
        if re.search(r"@[A-Z_]+@", version_template):
            raise ValueError("Unresolved official OCCT version template variable")
        (output / "Standard_Version.hxx").write_text(version_template)


def wheel_files(distribution, system):
    if distribution.version != OCP_VERSION:
        raise ValueError(f"Requires cadquery-ocp=={OCP_VERSION}; found {distribution.version}")
    files = [Path(distribution.locate_file(file)).resolve() for file in distribution.files]
    suffix = ".dylib" if system == "Darwin" else ".so"
    libraries = []
    for module in MODULES:
        matches = [path for path in files if re.match(r"^lib" + module + r"[.\-]", path.name)
                   and suffix in path.name]
        if len(matches) != 1:
            raise ValueError(f"Fixed OCP wheel must contain exactly one {module} library: {matches}")
        libraries.append(matches[0])
    binaries = [path for path in files if path.parent.name == "OCP" and path.name.startswith("OCP.")
                and ".so" in path.name]
    if len(binaries) != 1:
        raise ValueError("Cannot identify the fixed OCP extension binary")
    return libraries, binaries[0]


def native_internals(binary):
    with binary.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        values = set(re.findall(rb"__pybind11_internals_[^\x00\r\n ]+?__", data))
    if len(values) != 1:
        raise ValueError(f"Cannot identify one OCP pybind11 internals ABI: {values}")
    return values.pop().decode()


def run(argv, receipt, stage, *, input_text=None):
    started = datetime.now(timezone.utc).isoformat()
    result = subprocess.run(argv, text=True, input=input_text, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=120)
    entry = {"argv": argv, "started_utc": started, "exit_code": result.returncode,
             "stdout": result.stdout[-4000:], "stdout_truncated": len(result.stdout) > 4000,
             "stderr": result.stderr}
    receipt["commands"].append(entry)
    (stage / "build-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    if result.returncode:
        raise ValueError(f"Native build command failed ({result.returncode}): {shlex.join(argv)}\n{result.stderr}")
    return result.stdout


def build(cache, output, compiler, sdk=None):
    system = platform.system()
    if system not in ("Darwin", "Linux"):
        raise ValueError("Native topology history supports builds on Darwin/Linux only")
    libraries, ocp_binary = wheel_files(importlib.metadata.distribution("cadquery-ocp"), system)
    expected_abi = native_internals(ocp_binary)
    cache.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="build-", dir=cache))
    receipt = {"protocol_version": 1, "occt_version": "7.9.3", "ocp_version": OCP_VERSION,
               "system": system, "machine": platform.machine(), "python": sys.version,
               "python_executable": sys.executable, "internals_id": expected_abi, "commands": [],
               "runtime_hashes_open": {str(path): digest(path) for path in [*libraries, ocp_binary]}}
    (stage / "build-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    for name in SOURCES:
        archive = source_archive(cache, name)
        extract_headers(archive, cache / name / "include", name)
    includes = ["-I" + str(cache / name / "include") for name in SOURCES] + ["-I" + sysconfig.get_path("include")]
    command = [*shlex.split(compiler), "-std=c++17", *includes]
    if system == "Darwin":
        if sdk is None:
            developer = subprocess.check_output(["xcode-select", "-p"], text=True).strip()
            sdk = str(Path(developer) / "Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk")
            if not Path(sdk).is_dir():
                sdk = subprocess.check_output(["xcrun", "--sdk", "macosx", "--show-sdk-path"], text=True).strip()
        command.extend(["-isysroot", sdk])
    abi_output = run([*command, "-E", "-P", "-x", "c++", "-"], receipt, stage,
                     input_text="#include <pybind11/detail/internals.h>\nconst char* build_internals = PYBIND11_INTERNALS_ID;\n")
    match = re.search(r"const char\s*\*\s*build_internals\s*=\s*(.*?);", abi_output, re.S)
    actual_abi = "".join(ast.literal_eval(value) for value in re.findall(r'"[^"\\]*(?:\\.[^"\\]*)*"', match[1])) if match else None
    if actual_abi != expected_abi:
        raise ValueError(f"Compiler/stdlib ABI {actual_abi!r} differs from fixed OCP {expected_abi!r}; use a matching CXX toolchain")
    sources = [ROOT / "backend/native" / name for name in ("generated.cxx", "module.cxx", "step_entities.cxx")]
    mapping_test = ROOT / "backend/native/step_entities_test.cxx"
    receipt["source_hashes"] = {str(path.relative_to(ROOT)): digest(path) for path in [*sources, mapping_test]}
    receipt["source_archives"] = {name: {"url": url, "sha256": sha} for name, (url, sha) in SOURCES.items()}
    binary = stage / ("_native_topology_history" + sysconfig.get_config_var("EXT_SUFFIX"))
    parents = {str(path.parent) for path in libraries}
    if system == "Darwin":
        vtk = importlib.metadata.distribution("vtk")
        parents.update(str(Path(vtk.locate_file(file)).parent) for file in vtk.files if str(file).endswith(".dylib"))
    flags = ["-bundle", "-undefined", "dynamic_lookup"] if system == "Darwin" else ["-shared"]
    run([*command, "-O1", "-fPIC", "-fvisibility=hidden", *flags, *map(str, sources), *map(str, libraries),
         *["-Wl,-rpath," + path for path in sorted(parents)], "-o", str(binary)], receipt, stage)
    mapping_check = stage / "step-entities-test"
    run([*command, "-O1", str(sources[-1]), str(mapping_test), *map(str, libraries),
         *["-Wl,-rpath," + path for path in sorted(parents)], "-o", str(mapping_check)], receipt, stage)
    if system == "Darwin":
        changes = []
        for path in libraries:
            identity = run(["otool", "-D", str(path)], receipt, stage).splitlines()[1].strip()
            changes.extend(["-change", identity, "@rpath/" + path.name])
        run(["install_name_tool", *changes, str(binary)], receipt, stage)
        run(["install_name_tool", *changes, str(mapping_check)], receipt, stage)
    run([str(mapping_check)], receipt, stage)
    check = (
        "import importlib.util; from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape; "
        "from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox; from OCP.GeomAbs import GeomAbs_Intersection; "
        "from OCP.TopAbs import TopAbs_VERTEX; from OCP.TopExp import TopExp_Explorer; "
        "from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs; from OCP.IFSelect import IFSelect_RetDone; "
        f"s=importlib.util.spec_from_file_location('_native_topology_history',{str(binary)!r}); "
        "m=importlib.util.module_from_spec(s); s.loader.exec_module(m); "
        f"assert m.protocol_version==1 and m.occt_version=='7.9.3' and m.internals_id=={expected_abi!r}; "
        "shape=BRepPrimAPI_MakeBox(10,10,10).Shape(); op=BRepOffsetAPI_MakeOffsetShape(); "
        "op.PerformByJoin(shape,.5,1e-7,Intersection=True,Join=GeomAbs_Intersection); "
        "v=TopExp_Explorer(shape,TopAbs_VERTEX).Current(); assert len(m.generated(op.MakeOffset(),v))==1; "
        "writer=STEPControl_Writer(); assert writer.Transfer(shape,STEPControl_AsIs)==IFSelect_RetDone; "
        "ids=m.step_entity_ids(writer,[v]); assert len(ids)==1 and ids[0]>0"
    )
    run([sys.executable, "-c", check], receipt, stage)
    receipt["runtime_hashes_close"] = {str(path): digest(path) for path in [*libraries, ocp_binary]}
    if receipt["runtime_hashes_open"] != receipt["runtime_hashes_close"]:
        raise ValueError("Installed OCP runtime changed during native build")
    receipt["binary_sha256"] = digest(binary)
    output.mkdir(parents=True, exist_ok=True)
    target = output / binary.name
    os.replace(binary, target)
    metadata = output / "_native_topology_history.build.json"
    metadata.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({"binary": str(target), "metadata": str(metadata), "protocol_version": 1, "internals_id": expected_abi}))
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / ".artifacts/native-topology-history-cache")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "backend/app")
    compiler = "clang++" if platform.system() == "Darwin" else "c++"
    if platform.system() == "Linux":
        # Fixed OCP wheels use GCC ABI 13 and libstdc++'s pre-C++11 string layout.
        compiler += " -fabi-version=13 -D_GLIBCXX_USE_CXX11_ABI=0"
    parser.add_argument("--cxx", default=os.environ.get("CXX", compiler))
    parser.add_argument("--sdk", help="Darwin SDK path; Linux builds use their compiler/sysroot")
    args = parser.parse_args()
    try:
        build(args.cache_dir.resolve(), args.output_dir.resolve(), args.cxx, args.sdk)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
