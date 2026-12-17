# Packaging and Distribution

This document records why pyshr stays on cffi and how to publish it on PyPI so that `pip install pyshr`
works with no compiler and no separate libshr install.

**Status:** the analysis and decision are done. The wheel build is a plan and has not been built yet.
The code and config in this document are a starting point that still needs testing. The static link in Step 2
has been tried locally against libshr v0.20.0 (see 2.1); cibuildwheel, auditwheel and the workflow have not.

---

## 1. Decision: keep cffi (API mode), do not switch to ctypes

### Question

Could pyshr drop the cffi dependency and call libshr through `ctypes`? That would make it pure Python, with no
build step, no compiler and no CFFI dependency.

### Findings

ctypes **can** do everything pyshr needs. This was checked with a prototype against the installed libshr on x86_64:

| Concern | Result |
|---|---|
| Struct layout | Compiled against `shared_q.h`: `sq_vec_s` is 24 bytes (`len` at offset 8), `sq_item_s` is 64 bytes (`vector` at offset 56), `time_t` is 8 bytes. ctypes `Structure` definitions, including the x86_64 `_zeroes_` pad, gave the same numbers. |
| Struct returned by value | `shr_q_remove*` returns the 64-byte `sq_item_s` by value. ctypes handles this through libffi: an add followed by a remove returned the data, and removing from an empty queue returned `SH_ERR_EMPTY`. |
| libatomic | The installed `libshr.so` has an unresolved `__atomic_compare_exchange_16` and no `NEEDED` entry for libatomic. ctypes would have to load `libatomic.so.1` with `RTLD_GLOBAL` before loading libshr. (The cffi build gets around this because it links `-latomic` itself. Since v0.19.0, libshr's `lib/Makefile` records `-latomic` in `libshr.so`, but older installed builds don't have it.) |
| GIL | `ctypes.CDLL` releases the GIL during calls, as cffi does, so blocking `*_wait` calls and the 0.1 s polling loop in `Queue` would behave the same. |
| Size of the rewrite | About 120 `ffi`/`lib` uses in `pyshr.py`, all mechanical (`ffi.new` → ctypes instances and `byref`, `ffi.cast`/`ffi.buffer` → `cast`/`string_at`, enum values → Python constants). Roughly 1–2 days including tests. |

### The deciding factor: speed

A loop of 200,000 single-byte add+remove pairs:

| Binding | µs per add+remove pair |
|---|---|
| cffi (API mode, current) | **0.66** |
| ctypes | **1.49** (about 2.3× slower) |

pyshr is meant for high-throughput IPC, so this cost is not acceptable. **Decision: stay on cffi API mode.**

### Why ctypes is slower than cffi API mode

People often expect the opposite, so here is the reason:

- **cffi API mode** (what `pyshr_build.py` uses) generates and compiles a real C extension (`_pyshr`). Each libshr
  function gets its own wrapper, specialized when the extension is compiled. Argument conversion is fixed code for known
  types, the call is an ordinary compiled C call, and a struct return is copied into an object of known size.
- **ctypes** sends every call through one generic routine. For each call it walks `argtypes` and converts each
  argument through the general `from_param` mechanism. It builds a libffi call description and lays out the arguments
  in temporary storage, and as far as I know CPython redoes this setup on every call. It then calls the function
  through libffi rather than directly, and builds the result through `restype`. For `sq_item_s` that means creating
  a new `Structure` object and copying 64 bytes into it.
- The idea that ctypes is fast usually comes from comparing it with cffi's **ABI mode** (`ffi.dlopen`, no
  compiler). ABI mode also goes through libffi and runs close to ctypes speed. On PyPy, cffi is much faster still.

### Options rejected

| Option | Why not |
|---|---|
| ctypes | About 2× slower per call. Struct and signature mismatches cause silent memory corruption instead of build errors. |
| cffi ABI mode (`ffi.dlopen`) | Same libffi overhead and the same loss of layout checking, and it still needs cffi. Worst of both. |
| cffi API mode, distributed only as source (today) | Fast, but every user needs a C compiler, libshr headers and libraries, and libatomic. |
| **cffi API mode + prebuilt binary wheels** | **Chosen.** Keeps the speed, and installing from PyPI needs no compiler. |

---

## 2. The plan: binary wheels with libshr linked statically

```
                 GitHub Actions (on tag vX.Y.Z)
 ┌────────────────────────────────────────────────────────────┐
 │ cibuildwheel, inside a manylinux container, per arch       │
 │   1. before-all: clone libshr @ pinned commit, build .a    │
 │   2. build pyshr: cffi compiles _pyshr, links libshr.a     │
 │   3. auditwheel repair → manylinux tag (vendor libatomic)  │
 │   4. test-command: run tests/ against installed wheel      │
 ├────────────────────────────────────────────────────────────┤
 │ build sdist (fallback for unsupported platforms)           │
 ├────────────────────────────────────────────────────────────┤
 │ publish wheels + sdist to PyPI (trusted publishing)        │
 └────────────────────────────────────────────────────────────┘
 User: pip install pyshr  → gets wheel, needs only cffi's binary backend
```

What the user ends up with:

- A wheel that contains `_pyshr.*.so` with libshr built into it. libatomic is linked statically or copied into the wheel by auditwheel.
- A runtime dependency on `cffi`, needed only for its `_cffi_backend` module. PyPI has prebuilt wheels for it, so users don't notice.
- On platforms with no wheel, pip falls back to the sdist, which needs libshr and a compiler as it does today.

### 2.1 Prerequisites checked

Checked on x86_64 against libshr v0.20.0, built with `make` from the tag:

- `lib/libshr.a` contains `shared_q.o`, `shared_map.o`, `shared_skiplist.o`, `shared.o` and `shared_int.o`. Outside the debug sections
  they have no absolute 32-bit relocations: they're **built with `-fPIC`**, so they can be linked into a Python
  extension. `src/Makefile` uses `-fPIC` in `CFLAGS`, so libshr built from source in CI will be too.
- A static `libatomic.a` exists in the local GCC (`/usr/lib/gcc/x86_64-linux-gnu/13/libatomic.a`). Whether the
  manylinux image's GCC toolset has one is **not yet checked** (see section 5).
- The static link in Step 2 works: `_pyshr.so` built that way has `libc.so.6` as its only `NEEDED` entry (no
  libshr, no libatomic), exports no `shr_*` symbols, and passes the full test suite, queue, map and skiplist, with no
  libshr on the library path.

---

## 3. Step by step

### Step 0: Clean up the package layout (needed before any PyPI release)

`setup.py` currently has `py_modules=['pyshr', '__init__', '__about__']`. That installs **top-level** modules
named `__init__` and `__about__` into `site-packages`, where they would clash with any other package that
does the same. Before publishing, choose one of these:

- Install only `pyshr` (and the `_pyshr` extension). Read the version from `__about__.py` at build time, as
  `setup.py` already does, and don't install `__about__.py` or `__init__.py`. If the version is needed at runtime,
  add `__version__` to `pyshr.py`. Or:
- Turn it into a real package directory (`pyshr/__init__.py`, `pyshr/__about__.py`, ...). This is a bigger change
  and needs care so that `import pyshr` and `from pyshr import SharedQueue` keep working (no breaking changes allowed).

Also check that the name `pyshr` is available on PyPI, and decide whether to reserve it early with an sdist upload.

### Step 1: Add `pyproject.toml` with build-system requirements

`setup_requires` is deprecated, and build isolation (used by pip and cibuildwheel) needs cffi declared here:

```toml
[build-system]
requires = ["setuptools>=61", "wheel", "cffi>=1.3.1"]
build-backend = "setuptools.build_meta"
```

`setup.py` keeps the metadata and `cffi_modules=["pyshr_build.py:ffi"]`. Remove `setup_requires`.
For the long description, add `long_description=open("README.md").read()` and
`long_description_content_type="text/markdown"` so the PyPI page shows the README.

### Step 2: Let `pyshr_build.py` link libshr statically

Keep the current behavior (dynamic `-lshr`) as the default for source builds. `pyshr_build.py` already reads
`PYSHR_LIBSHR_INCLUDE` and `PYSHR_LIBSHR_LIBDIR` to build against a libshr that is not installed. Add
`PYSHR_LIBSHR_STATIC` to link a `libshr.a` into the extension instead:

```python
import os

SOURCE = """
    #include <shared.h>
    #include <shared_q.h>
    #include <shared_map.h>
    #include <shared_skiplist.h>
    #include <time.h>
    #include <stdlib.h>
"""

include_dir = os.environ.get("PYSHR_LIBSHR_INCLUDE")   # e.g. /tmp/libshr/include
lib_dir = os.environ.get("PYSHR_LIBSHR_LIBDIR")        # dynamic builds only
static_lib = os.environ.get("PYSHR_LIBSHR_STATIC")     # e.g. /tmp/libshr/lib/libshr.a
include_dirs = [include_dir] if include_dir else []

if static_lib:
    ffi.set_source("_pyshr", SOURCE,
        include_dirs=include_dirs,
        extra_objects=[static_lib],
        libraries=["rt", "pthread"],     # manylinux_2_28 has glibc 2.28: pthread is still a separate library
        extra_link_args=[
            "-Wl,--exclude-libs,ALL",    # do not export libshr symbols from _pyshr.so
            "-l:libatomic.a",            # static libatomic; drop this and use "-latomic" if the toolset lacks it
        ],
    )
else:
    ffi.set_source("_pyshr", SOURCE,
        libraries=["shr", "rt", "atomic"],
        include_dirs=include_dirs,
        library_dirs=[lib_dir] if lib_dir else [],
        runtime_library_dirs=[lib_dir] if lib_dir else [],
    )
```

Notes:

- `extra_objects` passes the `.a` path directly, so the linker can't pick up a `libshr.so` installed on the build machine by mistake.
- setuptools puts `extra_link_args` at the end of the link command, after `libshr.a`, which is the order static
  libraries need.
- `--exclude-libs,ALL` hides the bundled libshr symbols. Python loads extensions with `RTLD_LOCAL` anyway, but this
  also stops them from interposing on a system `libshr.so` that the same process might load.
- The `sh_vec_s` platform detection (`platform.machine()`) stays as it is. In API mode, cffi compares the cdef
  with the real headers when it compiles the extension, so a mismatch is a build error (or, for a struct
  such as `sm_item_s`, an error on first use).

### Step 3: Script to build libshr in CI (`ci/build_libshr.sh`)

Build from the release tag. The script checks the tag against its expected commit so a moved tag can't silently
change the bundled library:

```bash
#!/bin/bash
set -euo pipefail
LIBSHR_TAG="v0.20.0"
LIBSHR_COMMIT="5ff49318c10a0f7fe7bd83a996811a7cf3b47ccb"   # commit that v0.20.0 points to
git clone --branch "$LIBSHR_TAG" --depth 1 https://github.com/bkarr/libshr.git /tmp/libshr
cd /tmp/libshr
test "$(git rev-parse HEAD)" = "$LIBSHR_COMMIT"
make -C src all64     # compiles with -fPIC -O3 and arch flags (-mcx16 on x86_64,
                      # -march=armv8-a -moutline-atomics on aarch64)
make -C lib all64     # produces lib/libshr.a (and libshr.so, unused)
```

Only `src` and `lib` are built. The harnesses and the `sharedq`, `sharedmap` and `sharedsl` tools aren't needed. Don't use `make install`,
which copies into `/usr/lib`. Within the manylinux image, `/usr/lib` isn't always on the 64-bit linker search
path, and the environment variables above make installing unnecessary.

Use the generic `all64` target. **Don't use the Graviton targets** (`GRAVITON=2..5`): they tune for specific CPUs,
and a wheel has to run on any CPU of its architecture.

### Step 4: Configure cibuildwheel (in `pyproject.toml`)

```toml
[tool.cibuildwheel]
build = "cp38-* cp39-* cp310-* cp311-* cp312-* cp313-*"   # or a single abi3 build, see 4.1
skip = "*-musllinux_*"                                    # add musllinux later if Alpine users need it
before-all = "bash {project}/ci/build_libshr.sh"
environment = { PYSHR_LIBSHR_STATIC = "/tmp/libshr/lib/libshr.a", PYSHR_LIBSHR_INCLUDE = "/tmp/libshr/include" }
test-command = "python -m unittest discover -s {project}/tests"

[tool.cibuildwheel.linux]
archs = ["native"]                 # each runner builds its own architecture (see Step 5)
manylinux-x86_64-image = "manylinux_2_28"
manylinux-aarch64-image = "manylinux_2_28"
```

- `before-all` runs once per container, before any wheels are built.
- `test-command` installs the built wheel in a clean environment and runs the existing unittest suite. This checks
  that the wheel works without a system libshr. The tests use `/dev/shm` and fork/spawn/forkserver. The default
  Docker `/dev/shm` (64 MB) should be enough, but if tests fail with `SH_ERR_NOMEM` or `SH_ERR_SYS`, check this first.
- After building, cibuildwheel runs `auditwheel repair`. That adds the `manylinux_2_28` tag and copies in any shared
  libraries left over, such as `libatomic.so.1` if the static link was dropped.

#### 4.1 Optional: one wheel per architecture (abi3)

cffi API-mode extensions can be built against Python's stable ABI. With
`options={"bdist_wheel": {"py_limited_api": "cp38"}}` in `setup.py` (or `--py-limited-api=cp38`), a single
`cp38-abi3` wheel per architecture covers Python 3.8 and later. Then set `build = "cp38-*"` in cibuildwheel.
**Not yet tried with pyshr:** confirm the module imports and the tests pass on the oldest and newest supported Python.

### Step 5: GitHub Actions workflow (`.github/workflows/wheels.yml`)

```yaml
name: wheels
on:
  push:
    tags: ["v*"]
  workflow_dispatch:

jobs:
  wheels:
    strategy:
      matrix:
        os: [ubuntu-latest, ubuntu-24.04-arm]   # native x86_64 and aarch64; avoids slow QEMU emulation
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - uses: pypa/cibuildwheel@v2      # pin an exact release
      - uses: actions/upload-artifact@v4
        with:
          name: wheels-${{ matrix.os }}
          path: wheelhouse/*.whl

  sdist:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: pipx run build --sdist
      - uses: actions/upload-artifact@v4
        with:
          name: sdist
          path: dist/*.tar.gz

  publish:
    needs: [wheels, sdist]
    runs-on: ubuntu-latest
    if: startsWith(github.ref, 'refs/tags/v')
    environment: pypi
    permissions:
      id-token: write                   # PyPI trusted publishing; no API token stored
    steps:
      - uses: actions/download-artifact@v4
        with:
          path: dist
          merge-multiple: true
      - uses: pypa/gh-action-pypi-publish@release/v1
```

Action versions above are illustrative; pin to the current releases when creating the workflow.

**One-time setup on PyPI:** in the project's settings (or as a "pending publisher" before the first
upload), add a trusted publisher for repo `bkarr/pyshr`, workflow `wheels.yml`, environment `pypi`. Create
the `pypi` environment in the GitHub repo settings. Add a required reviewer if releases should need manual
approval.

**Dry run on TestPyPI first:** add a second publish job (or temporarily change this one) with
`repository-url: https://test.pypi.org/legacy/`, then in a clean container:

```bash
docker run --rm -it python:3.12-slim bash -c \
  "pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ pyshr && \
   python -c 'import pyshr; q = pyshr.Queue(); q.put(1); print(q.get()); m = pyshr.ObjectMap(); m[\"k\"] = 2; print(dict(m)); s = pyshr.SharedSkiplist(\"sl\"); s[\"a\"] = b\"1\"; print(dict(s)); s.destroy()'"
```

`--extra-index-url` is needed because cffi comes from the real PyPI. `python:3.12-slim` has no compiler and no
libshr, so this proves the wheel is self-contained.

### Step 6: Build locally before relying on CI

```bash
pipx run cibuildwheel --platform linux --archs x86_64    # needs Docker; output goes to wheelhouse/
unzip -l wheelhouse/*.whl                                # expect _pyshr*.so, pyshr.py, no __init__.py/__about__.py at top level
auditwheel show wheelhouse/*.whl                         # platform tag and any copied-in libraries
```

To confirm libshr is built in and not a dependency:

```bash
unzip -o wheelhouse/<wheel>.whl -d /tmp/w && readelf -d /tmp/w/_pyshr*.so | grep NEEDED   # no libshr.so
```

### Step 7: Update the docs

- README "Installation": `pip install pyshr` (Linux x86_64/aarch64), state that libshr v0.20.0 is bundled, and keep the
  build-from-source instructions for other platforms.
- CLAUDE.md "Building and Installation": add the static-link environment variables and the cibuildwheel command.
- Mark `IMPROVEMENT_PLAN.md` §4.2 "Add automatic PyPI publishing on tag" done once Step 5 works.

---

## 4. Release checklist (once set up)

1. Update `__version__` in `__about__.py`. If the bundled libshr changes, update `LIBSHR_TAG` and
   `LIBSHR_COMMIT` in `ci/build_libshr.sh` together (and `__libshr_version__` if the minimum for source builds
   changes). Get the commit with `git ls-remote --tags https://github.com/bkarr/libshr.git <tag>`.
2. Run tests locally: `PYTHONPATH=.:build/lib.linux-x86_64-cpython-312 python3 -m unittest discover -s tests`.
3. Commit, tag `vX.Y.Z`, push the tag.
4. Watch the `wheels` workflow. Approve the `pypi` environment if a reviewer is required.
5. Check the PyPI page lists the x86_64 and aarch64 wheels and the sdist, then run the clean-container install from Step 5.

---

## 5. Caveats and open questions

- **Shared-memory compatibility between libshr versions.** A wheel freezes one libshr version. Every process
  attached to a queue or map must agree on its layout in shared memory. If a C program uses the system
  `libshr.so` and Python uses the bundled copy, their versions must be compatible. libshr stamps each object with
  a layout version and refuses to open one with a different version (`is_valid` is false and open fails), so a
  mismatch fails cleanly rather than corrupting data. The queue layout version is 3 in every release from
  v0.17.4 to v0.20.0. Maps first appear in v0.19.0, at layout version 4, unchanged in v0.20.0, so maps made with
  either release open with the other; maps created by earlier builds of libshr's `future` branch have older
  versions and won't open. Skiplists first appear in v0.20.0, at layout version 1. **Still open:** whether queues are interchangeable
  in practice between 0.18.x and 0.20.0 programs, which the matching version number suggests but which hasn't
  been tested. Document the answer in the README next to the bundled version.
- **Bundled libshr version: v0.20.0 (decided).** pyshr 0.6.0 needs it: `SharedSkiplist` uses
  `shared_skiplist.h`, and read-only maps use `shr_map_open_mode`, so pyshr no longer builds against 0.19.0.
  `__libshr_version__ = 0.20.0` is the minimum for source builds. Wheels bundle v0.20.0 (tag commit
  `5ff49318c10a0f7fe7bd83a996811a7cf3b47ccb`). This follows the earlier decisions to bundle v0.18.3 (pyshr
  queue only) and v0.19.0 (pyshr 0.5.0, which added maps).
- **x86_64 CPU baseline.** libshr builds with `-mcx16`. GCC still sends 16-byte CAS through libatomic, which picks
  `cmpxchg16b` at runtime. Practically every x86_64 CPU since about 2006 has it, but very early x86_64 CPUs don't.
  This is acceptable; note it in the README.
- **Static libatomic in manylinux_2_28.** Not yet checked whether the image's GCC toolset has `libatomic.a`. If it
  doesn't, link `-latomic` and let auditwheel copy `libatomic.so.1` into the wheel. Both give a working wheel.
- **Linux only.** libshr depends on POSIX shared memory and Linux behavior. No macOS or Windows wheels.
- **musllinux (Alpine):** skipped at first. Add it if anyone asks. libshr would need to build against musl.
- **sdist users** still need libshr installed system-wide plus a compiler, exactly as today.
