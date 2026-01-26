# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

pyshr is a Python package that provides bindings to the libshr C library using CFFI (C Foreign Function Interface). It exposes shared memory queue functionality from libshr to Python, enabling inter-process communication through SharedQueue objects.

## Dependencies

- **libshr**: Version 0.17.3 or later (https://github.com/bkarr/libshr)
- **cffi**: Version 1.3.1 or later
- **Python**: Python 3 (codebase was converted from Python 2)
- **libatomic**: Required for 128-bit atomic operations on x86_64

## Building and Installation

```bash
# Install from source
python setup.py install
```

The build process:
1. `setup.py` reads metadata from `__about__.py`
2. Uses `pyshr_build.py:ffi` via the `cffi_modules` parameter
3. `pyshr_build.py` compiles the CFFI bindings by:
   - Defining C function signatures and types via `ffi.cdef()`
   - Setting source to include `<shared_q.h>` and link against `libshr`, `rt`, and `atomic` libraries
   - When run directly, calling `ffi.compile()` generates the `_pyshr` extension module
   - The `atomic` library is required for 128-bit compare-and-swap operations used by libshr

## Architecture

### Core Components

**pyshr_build.py**: CFFI build script that generates Python bindings
- Defines all C structs, enums, and function signatures from libshr
- Links against `libshr` and `rt` (POSIX realtime extensions)
- Creates the `_pyshr` compiled extension module

**pyshr.py**: Main Python wrapper module
- Imports compiled CFFI bindings from `_pyshr`
- Provides Pythonic interface to libshr C functions
- Core classes:
  - `SharedQueue`: Main queue interface for inter-process communication
  - `SQMode`: Queue access modes (IMMUTABLE, READ_ONLY, WRITE_ONLY, READWRITE)
  - `SQEvent`: Event types for queue monitoring
  - `SHType`: Data type identifiers for typed vectors
  - `ShareException`: Exception class for queue errors

**__about__.py**: Package metadata
- Contains version info, both for pyshr (`__version__`) and required libshr (`__libshr_version__`)

### Data Type System

SharedQueue supports two paradigms:

1. **Simple byte streams**: via `add()`, `remove()` methods
2. **Typed vectors**: via `addv()`, `remove()` methods that return lists
   - Supports multiple data types: INTEGER, FLOAT, ASCII, UTF8, JSON, XML, STRM (byte stream), etc.
   - Items can be tuples of `(SHType.TYPE, data)` for explicit typing
   - Python types (int, float, str, bytes) are auto-detected if not explicitly typed

### Memory Management

- `SharedQueue.__init__()` allocates internal buffers (`self.buff`, `self.buff_sz`) for remove operations
- Buffers are freed in `close()` and `destroy()` methods
- Uses CFFI's `ffi.new()` for C memory allocation and automatic cleanup
- Direct `lib.free()` calls for manually allocated buffers

### Queue Lifecycle

1. **Create new queue**: `SharedQueue(name, mode, size)` with size > 0
2. **Open existing queue**: `SharedQueue(name, mode)` with size=0 (default)
3. **Check existence**: `SharedQueue.is_valid(name)` static method
4. **Close**: `close()` - detaches from queue, preserves it for other processes
5. **Destroy**: `destroy()` - removes queue from system

## Version Information

When updating versions, modify `__about__.py`:
- `__version__`: pyshr package version (current: 0.3.2)
- `__libshr_version__`: minimum required libshr version (current: 0.17.3)

## Platform Compatibility

The `sq_vec_s` struct has platform-specific layout:
- **x86_64**: Includes `uint32_t _zeroes_` padding field before the `type` field
- **Other platforms**: No padding field

The build script (`pyshr_build.py`) automatically detects the platform using `platform.machine()` and generates the correct struct definition. This ensures binary compatibility with the compiled libshr library on each platform.

## Recent Bug Fixes (v0.3.2)

The following bugs were fixed to ensure compatibility with libshr 0.17.3:

1. **`unsubscribe()`** - Fixed to call `shr_q_unsubscribe` instead of `shr_q_subscribe`
2. **`exceeds_idle_time()`** - Fixed to pass `(tv_sec, tv_nsec)` instead of `struct timespec*`
3. **`timelimit()`** - Fixed to pass `(tv_sec, tv_nsec)` instead of `struct timespec*`
4. **`target_delay()`** - Fixed to pass `(tv_sec, tv_nsec)` instead of `struct timespec*`
5. **`buffer()`** - Added missing wrapper method for `shr_q_buffer()`
6. **`event_timedwait()`** - Added missing wrapper method for `shr_q_event_timedwait()`
7. **`sq_vec_s` struct** - Fixed platform-specific definition to match C header conditionals
