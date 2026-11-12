import importlib.util
import io
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/build-native-topology-history.py"
spec = importlib.util.spec_from_file_location("native_history_build", SCRIPT)
build_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_script)


def test_cached_archive_checksum_failure_never_downloads_or_replaces_it(tmp_path, monkeypatch):
    path = tmp_path / "occt.tar.gz"
    path.write_bytes(b"corrupt cached native source")
    monkeypatch.setattr(build_script.urllib.request, "urlopen", lambda *args, **kwargs: pytest.fail("must reject cached corruption"))
    with pytest.raises(ValueError, match="Cached occt checksum mismatch"):
        build_script.source_archive(tmp_path, "occt")
    assert path.read_bytes() == b"corrupt cached native source"


def test_native_archive_rejects_path_traversal_without_writing_outside_headers(tmp_path):
    archive = tmp_path / "unsafe.tar.gz"
    with tarfile.open(archive, "w:gz") as source:
        member = tarfile.TarInfo("OCCT/src/../outside.hxx")
        data = b"invalid source path"
        member.size = len(data)
        source.addfile(member, io.BytesIO(data))
    with pytest.raises(ValueError, match="Unsafe native source archive path"):
        build_script.extract_headers(archive, tmp_path / "headers", "occt")
    assert not (tmp_path / "outside.hxx").exists()


@pytest.mark.parametrize("system,suffix", [("Darwin", ".7.9.3.dylib"), ("Linux", "-abcdef.so.7.9.3")])
def test_fixed_wheel_library_lookup_handles_platform_soname_filenames(tmp_path, system, suffix):
    files = [Path("OCP/.libs") / ("lib" + name + suffix) for name in build_script.MODULES]
    files.append(Path("OCP/OCP.cpython-313-platform.so"))
    dist = SimpleNamespace(version=build_script.OCP_VERSION, files=files, locate_file=lambda path: tmp_path / path)
    libraries, binary = build_script.wheel_files(dist, system)
    assert len(libraries) == len(build_script.MODULES)
    assert libraries[0].name == "libTKOffset" + suffix
    assert binary.name == "OCP.cpython-313-platform.so"


def test_build_refuses_another_OCP_version_before_resolving_runtime_paths():
    with pytest.raises(ValueError, match="Requires cadquery-ocp==7.9.3.1.1"):
        build_script.wheel_files(SimpleNamespace(version="7.8.1", files=[]), "Linux")


def test_build_refuses_ambiguous_native_binding_ABI(tmp_path):
    binary = tmp_path / "OCP.so"
    binary.write_bytes(b"__pybind11_internals_v4_gcc_libstdcpp_cxxabi1014__\0"
                       b"__pybind11_internals_v5_clang_libcpp_cxxabi1002__\0")
    with pytest.raises(ValueError, match="one OCP pybind11 internals ABI"):
        build_script.native_internals(binary)


def test_compiler_ABI_mismatch_keeps_previously_built_module(tmp_path, monkeypatch):
    output = tmp_path / "output"
    output.mkdir()
    existing = output / "_native_topology_history.so"
    existing.write_bytes(b"previous validated native module")
    library = tmp_path / "libTKOffset.so.7.9.3"
    library.write_bytes(b"fixed library")
    binary = tmp_path / "OCP.so"
    binary.write_bytes(b"__pybind11_internals_v5_clang_libcpp_cxxabi1002__\0")
    monkeypatch.setattr(build_script.platform, "system", lambda: "Linux")
    monkeypatch.setattr(build_script.importlib.metadata, "distribution", lambda *args: object())
    monkeypatch.setattr(build_script, "wheel_files", lambda *args: ([library], binary))
    monkeypatch.setattr(build_script, "source_archive", lambda *args: None)
    monkeypatch.setattr(build_script, "extract_headers", lambda *args: None)
    calls = []

    def preprocess(argv, *args, **kwargs):
        calls.append(argv)
        return 'const char* build_internals = "__pybind11_internals_v5_gcc_libstdcpp_cxxabi1014__";'

    monkeypatch.setattr(build_script, "run", preprocess)
    with pytest.raises(ValueError, match="use a matching CXX toolchain"):
        build_script.build(tmp_path / "cache", output, "c++")
    assert len(calls) == 1 and calls[0][-1] == "-"
    assert existing.read_bytes() == b"previous validated native module"


@pytest.mark.parametrize("system,environment,arguments,expected", [
    ("Linux", None, [], "c++ -fabi-version=13 -D_GLIBCXX_USE_CXX11_ABI=0"),
    ("Darwin", None, [], "clang++"),
    ("Linux", "g++-custom", [], "g++-custom"),
    ("Linux", "g++-custom", ["--cxx", "c++-override"], "c++-override"),
])
def test_build_entrypoint_selects_real_platform_ABI_and_explicit_compiler(monkeypatch, system, environment, arguments, expected):
    monkeypatch.setattr(build_script.platform, "system", lambda: system)
    monkeypatch.setattr(build_script.sys, "argv", [str(SCRIPT), *arguments])
    if environment is None:
        monkeypatch.delenv("CXX", raising=False)
    else:
        monkeypatch.setenv("CXX", environment)
    calls = []
    monkeypatch.setattr(build_script, "build", lambda cache, output, compiler, sdk: calls.append(compiler))
    build_script.main()
    assert calls == [expected]
