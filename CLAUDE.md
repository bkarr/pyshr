# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

pyshr is a Python package that provides bindings to the libshr C library using CFFI (C Foreign Function Interface). It exposes libshr's shared memory queue (`SharedQueue`), key/value map (`SharedMap`) and ordered skiplist (`SharedSkiplist`) to Python, enabling inter-process communication.

## Branches

- **master**: targets libshr 0.21.12 (since v0.7.2), whose headers declare the same as in 0.20.0. v0.7.1 is the last release for libshr 0.21.10 and 0.21.11. v0.7.0 is the last release for libshr 0.21.3 to 0.21.9. v0.6.0 is the last release for libshr 0.20.0, which added `shared_skiplist` and read-only opens for maps and skiplists (`shr_map_open_mode`, `shr_sl_open_mode`); pyshr 0.6.0 does not build against libshr 0.19.0, and v0.5.0 is the last release for it. Earlier, libshr 0.19.0 added `shared_map` and changed shared types: `sq_vec_s` became `sh_vec_s` (in the new `shared.h`), `shr_q_addv*` take a `repr` argument, `sh_type_e` renamed `SH_VECTOR_T`/`SH_STRM_T` to `SH_TUPLE_T`/`SH_OBJ_T`, replaced `SH_UTF16_T` with `SH_DICT_T` and dropped `SH_STRUCT_T`, and `sh_status_e` gained `SH_ERR_BOUNDS`. pyshr 0.5.0 and later do not build against libshr 0.18.x or earlier; v0.4.0 is the last release for libshr 0.17.3 / 0.18.x (queue only)
- **future**: merged into master for v0.6.0; new work for libshr's `future` branch goes here

## Dependencies

- **libshr**: Version 0.21.12 or later (https://github.com/bkarr/libshr)
- **cffi**: Version 1.3.1 or later
- **Python**: 3.8 or later, enforced by `python_requires` in `setup.py` (`Queue` relies on `multiprocessing.resource_tracker`, added in 3.8). Python 2 is not supported; the codebase was converted from Python 2

## Building and Installation

```bash
# Install from source
python setup.py install
```

To build against a libshr that is not installed system-wide (for example a local build of libshr), set `PYSHR_LIBSHR_INCLUDE` and `PYSHR_LIBSHR_LIBDIR` to its `include/` and `lib/` directories. `pyshr_build.py` adds them to the include and library paths, and records the lib directory as the extension's runtime library path:

```bash
PYSHR_LIBSHR_INCLUDE=~/libshr/include PYSHR_LIBSHR_LIBDIR=~/libshr/lib python setup.py build
```

The build process:
1. `setup.py` reads metadata from `__about__.py`
2. Uses `pyshr_build.py:ffi` via the `cffi_modules` parameter
3. `pyshr_build.py` compiles the CFFI bindings by:
   - Defining C function signatures and types via `ffi.cdef()`
   - Setting source to include `<shared.h>`, `<shared_q.h>`, `<shared_map.h>` and `<shared_skiplist.h>` and link against the `libshr` and `rt` libraries
   - When run directly, calling `ffi.compile()` generates the `_pyshr` extension module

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
  - `Queue` / `SimpleQueue`: drop-in replacements for `multiprocessing.Queue` / `multiprocessing.SimpleQueue`, built on `SharedQueue`
  - `ObjectMap`: `dict`-like map of pickled objects on `SharedMap`, with `Queue`'s ownership/cleanup model
  - `SharedSkiplist`: wrapper for libshr's `shared_skiplist`, returning `SkipItem(key, value, token)`; `SLFull` gives its full modes (`SMFull` does for `SharedMap`)
  - `SharedMap`: wrapper for libshr's `shared_map`, returning `MapItem(value, token, type)` / `MapAttr(type, length, fields, token)`; `ShareConflict` (a `ShareException`) carries the current `MapItem` when a token-checked operation fails
- Module-level `_to_vector()` / `_to_list()` convert between Python values and `sh_vec_s` parts; `SharedQueue` and `SharedMap` share them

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

- Remove operations use a receive buffer that libshr allocates and grows with `realloc`
- Each thread gets its own buffer (`_RecvBuffer`, held in a `threading.local`), so concurrent removes from one `SharedQueue` are safe; `self.buff` / `self.buff_sz` are properties returning the calling thread's buffer
- `close()` and `destroy()` free the calling thread's buffer and set the queue pointer to NULL; other threads' buffers are freed when the thread or the object goes away
- All libshr calls go through `self._handle()`, which raises `ShareException` instead of passing a NULL queue pointer to C after close/destroy
- Uses CFFI's `ffi.new()` for C memory allocation and automatic cleanup

### Queue Lifecycle

1. **Create new queue**: `SharedQueue(name, mode, size)` with size > 0
2. **Open existing queue**: `SharedQueue(name, mode)` with size=0 (default)
3. **Check existence**: `SharedQueue.is_valid(name)` static method
4. **Close**: `close()` - detaches from queue, preserves it for other processes
5. **Destroy**: `destroy()` - removes queue from system

`head()` wraps `shr_q_head` (added in libshr 0.19.0): `QueueHead(added, id)` with `added` as `(tv_sec, tv_nsec)`, the same form as `last_empty()`, or `None` on `SH_ERR_EMPTY`

### SharedMap

- `SharedMap(name, max_size=0, when_full=SMFull.EVICT_WHEN_FULL)` opens `name` if it exists and `max_size` is 0, otherwise creates it with `shr_map_create_mode` (same rule as `SharedQueue`; `when_full` is ignored when opening). `max_size` must be 0 or a multiple of 4096. `SMFull` mirrors `sm_full_e`: a limited map evicts least recently written values (`EVICT_WHEN_FULL`) or refuses with `SH_ERR_NOMEM` -> `ShareException` (`FAIL_WHEN_FULL`). The refusal is per key (a full bucket that cannot grow refuses its keys while other buckets have room), so tests must not assume the first refusal means the map is full, nor that a key refused earlier, or a smaller value, is refused later (the index can grow in between); only an immediate retry of the same key and value is sure to be refused. `when_full` property wraps `shr_map_when_full`
- `SharedMap(name, read_only=True)` calls `shr_map_open_mode(SM_READ_ONLY)`: it never creates, and `max_size` must be 0. libshr refuses changing calls with `SH_ERR_ACCESS`, which the existing status paths raise as `ShareException`; the `read_only` property calls `shr_map_is_read_only`. The mode is advisory (libshr keeps the memory writable)
- Bytes-like values go through `shr_map_add/put/update`; any other single value goes through the `*v` form as one typed part, so it round-trips as its Python type. The `*v` methods take a list of parts and a `repr` (default `SH_TUPLE_T`)
- libshr returns the replaced or removed value from put/update/remove/delete and the conflicting value on `SH_ERR_CONFLICT`; the wrapper returns these as `MapItem`. `put` of a new key returns `MapItem(None, token, None)`
- Status mapping: `SH_ERR_NO_MATCH`/`SH_ERR_EMPTY` -> `None` from get/get_attr/get_select/remove and `KeyError` from update/delete; `SH_ERR_CONFLICT` -> `ShareConflict`; `SH_ERR_BOUNDS` -> `IndexError`
- Per-thread receive buffers and close/destroy handling work as for `SharedQueue` (`self.pm` is the `shr_map_s *[1]`)
- Conveniences: `get_value`, `pop`, `setdefault` (atomic via add), `put_many` (dict-style bulk put; `update` is taken by libshr's token-checked update), `modify`/`incr`/`append`, and `with` (closes unless already closed). `SharedQueue` also has `with`
- `modify` is the module-level `_modify()` compare-and-swap loop: `get`, `fn(value)`, then `_store('update', ..., token)`, retrying on `ShareConflict` or `KeyError`, or `_store('add', ...)` with `fn(default)` for an absent key. Encoding and decoding go through `_encode(value, item)` / `_decode(item)`, which `ObjectMap` replaces with pickling. A list result is stored as parts, keeping the replaced value's `repr`
- Iteration: `scan(prefix=None, after_token=0, keys_only=False)` wraps `shr_map_scan` and yields `(key bytes, MapItem)`, with `MapItem.value` None when `keys_only` (libshr leaves `vector` NULL then, so it must not go through `_item()`). It may repeat keys if the index grows. `keys()`/`items()`/`values()`/`__iter__` take an optional prefix, drop repeats with a set of seen keys, return keys as str when valid UTF-8 (else bytes) and values as `m[key]` does; they are iterators, not views. The shared repeat-dropping loop is `SharedMap._unique()`
- Change notification: `changes()`/`mark()`/`wake()` wrap `shr_map_changes`/`mark`/`wake`. `wait(seen, timeout, stop)` calls `shr_map_wait` in `_POLL_INTERVAL` slices, since libshr's wait ignores signals, checking `stop.is_set()` between slices. `watch()` is libshr's documented feed loop: `seen = changes()`, `mark = mark()`, `scan(after_token=last)`, `last = mark`, `wait(seen)`; `after_token=None` starts from `mark()`. It yields what `scan()` yields, may repeat keys (the mark lags) and never reports removals
- `sm_item_s` must match libshr's header exactly (it gained `key`/`klength` for scan); a mismatch makes every map call fail with cffi's "wrong total size" error
- `get_select(length=None)` calls `get_attr` first to find the field length (libshr allocates `length` bytes up front), so it is two lookups

### ObjectMap

- `ObjectMap(max_size=0, *, name=None, read_only=False, when_full=SMFull.EVICT_WHEN_FULL)`: `when_full` passes to `SharedMap` (it lives in the map, so pickling needs nothing more; the `when_full` property asks the map); values pickled with `ForkingPickler` and stored as one OBJ part via `SharedMap.put/add/update`; values not stored this way raise `ShareException` on read
- `name=None` creates `pyshr_map_<pid>_<uuid>` owned like `Queue` (`weakref.finalize` destroys in the owner only; registered with `resource_tracker` as `shared_memory`; pickles as `(name, max_size, read_only)` and reopens in `__setstate__`). A given `name` opens or creates a persistent, unowned map; `read_only=True` needs a `name` and opens `SharedMap(name, read_only=True)`
- Dict methods (`get`, `pop`, `setdefault`, `update`) follow `dict`; `modify`/`incr`/`append` use `_modify()` with pickling encode/decode. `close()` matches `Queue.close()`; `destroy()` removes the map now and detaches the finalizer (it marks the `ObjectMap` closed only after libshr's destroy succeeds, so a refused destroy leaves it usable); use after close/destroy raises `ValueError`. `keys()`/`items()`/`values()`/`__iter__` go through `SharedMap._unique()` and unpickle values; they check for close before each entry, since the owner's `close()` leaves the underlying map open. `watch()` wraps `SharedMap.watch()` the same way, passing a `_Stop` (an `is_set()` over a function) that is set by the caller's `stop` or by `close()`, so a close during a wait ends the watch with `ValueError`; `wake()` passes through

### SharedSkiplist

- `SharedSkiplist(name, max_size=0, when_full=SLFull.FAIL_WHEN_FULL, *, read_only=False)`: same open/create rule and read-only handling as `SharedMap` (`self.psl` is the `shr_sl_s *[1]`). `SLFull` mirrors `sl_full_e`: `FAIL_WHEN_FULL`, `EVICT_LOW`, `EVICT_HIGH`
- Values are a single byte string (no typed parts, unlike the map): bytes-like in, `bytes` out. Keys go through `SharedMap._key` (str as UTF-8 or bytes-like) and always come back as `bytes`, never decoded: ordered binary keys (big-endian integers) are the main use, and decoding valid UTF-8 would mix str and bytes in one walk
- libshr's `sl_item_s` carries `key`/`klength` only from `next` and `pop`; `_skip_item(item, key)` fills the key from the argument for get/put/remove. `put` returns the replaced value (libshr gives its old token, not the new one) or `None` for a new key. `add` returns nothing and raises `ShareConflict` with `current=None` on `SH_ERR_CONFLICT`
- Status mapping: `SH_ERR_NO_MATCH`/`SH_ERR_EMPTY` -> `None` from get/remove/next/pop_low/pop_high; `SH_ERR_LIMIT` (full, and the key would be evicted first) and everything else -> `ShareException`
- Ordered iteration: `walk(start, stop, keys_only)` is a loop of `next()`, inclusive for the first call only, with `start` included and `stop` excluded as for `range`; `keys`/`items`/`values`/`__iter__` build on it. `__contains__` is `next(key, inclusive=True, keys_only=True)` and a key comparison, so it copies no value. No reverse walk: libshr has no `prev`

### multiprocessing-compatible Queue

`Queue(maxsize=0, *, ctx=None)` and `SimpleQueue()` mirror `multiprocessing.Queue` / `SimpleQueue`:

- Objects are pickled with `ForkingPickler` and stored as a single OBJ (byte object) item; `put()` writes directly to shared memory (no feeder thread), so `join_thread()` / `cancel_join_thread()` are no-ops
- Status mapping: `SH_ERR_LIMIT` -> `queue.Full`, `SH_ERR_EMPTY` -> `queue.Empty`; use after `close()` raises `ValueError`
- Blocking calls wait in `_POLL_INTERVAL` (0.1 s) slices of the `*_timedwait` functions so signals such as Ctrl-C are handled promptly (libshr timeouts are relative)
- Each queue gets a unique name `pyshr_<pid>_<uuid>`; the creating process is the owner
- Ownership/cleanup: a `weakref.finalize` destroys the queue in the owner process only (forked children inherit the finalizer but just detach). The name is registered with `multiprocessing.resource_tracker` as `shared_memory`, so the queue is unlinked even if the owner is killed
- Passing to child processes: `fork` inherits the mapping; `spawn`/`forkserver` pickle only `(name, maxsize)` and reopen by name in `__setstate__`, so the owner must still be alive when the child unpickles it
- `full()` uses the stored `maxsize`, since libshr has no getter for max depth on an opened queue
- Not provided: `JoinableQueue`; `Manager`/`Pool` still use their own queues internally

## Version Information

When updating versions, modify `__about__.py`:
- `__version__`: pyshr package version (current: 0.7.2)
- `__libshr_version__`: minimum required libshr version (current: 0.21.12)

## Platform Compatibility

The `sh_vec_s` struct (`sq_vec_s` before libshr 0.19) has platform-specific layout:
- **x86_64**: Includes `uint32_t _zeroes_` padding field before the `type` field
- **Other platforms**: No padding field

The build script (`pyshr_build.py`) automatically detects the platform using `platform.machine()` and generates the correct struct definition. This ensures binary compatibility with the compiled libshr library on each platform.

## Testing

Tests use `unittest` (pytest is not required) and need the built `_pyshr` extension on the path:

```bash
PYTHONPATH=.:build/lib.linux-x86_64-cpython-312 python3 -m unittest discover -s tests
```

`tests/test_queue.py` covers the SharedQueue fixes, `head()`, and `Queue` (threads, fork/spawn/forkserver, owner-crash cleanup, Ctrl-C while blocked). `tests/test_map.py` covers `SharedMap` (typed and multi-part values, tokens and conflicts, select/attr, scan and iteration, change notification and `watch()` (including missing nothing under a concurrent writer, and Ctrl-C while blocked), eviction, threads, processes, conveniences and exact `incr` under thread and process contention), `ObjectMap` (dict methods, iteration, `watch()` including close while waiting and a spawned child's write, ownership, named maps, read-only, fork/spawn, owner-crash cleanup), `SharedMap` read-only, and the renamed `SHType` values. `tests/test_skiplist.py` covers `SharedSkiplist` (order, `next`, ranges, `pop_low`/`pop_high`, dict access, read-only, the three full modes, threads popping and walking, processes). Tests should leave nothing behind in `/dev/shm`. The two owner-crash tests (queue and `ObjectMap`) each print a resource_tracker "leaked shared_memory" warning; that is expected.

## Line Endings

All files in this repository use LF line endings. Keep it that way: do not introduce CRLF.

## Changes in v0.7.2

Requires libshr 0.21.12. The memory layouts have not changed, so existing queues, maps and skiplists still open, but every program that shares one should be rebuilt: a C program that is not can still damage a map or skiplist for the others. The wrapper needed no change: it copies keys to `bytes` before each call, so libshr's faults with a key in the receive buffer (0.21.11) could not start from Python.

1. **Remove without memory** - A remove that has no memory for the item now raises `ShareException` and leaves the item on the queue. Before 0.21.11 `SharedQueue.remove()` returned `[]`, as for an empty queue, `Queue.get()` raised "item was not added by pyshr.Queue", and the item was lost
2. **Full `/dev/shm`** - Creating a queue, map or skiplist there now raises `ShareException`; before 0.21.11 it ended the program with SIGBUS
3. **Other libshr fixes** - Two calls of `SharedQueue.event()` at once could end the program (0.21.11); a `SharedSkiplist` with `SLFull.EVICT_LOW` or `EVICT_HIGH` could refuse a key that it should have taken (0.21.12)

## Changes in v0.7.1

Requires libshr 0.21.10. The memory layouts are those of 0.21.3, so existing queues, maps and skiplists still open, but every program that shares one should be rebuilt: one that is not can still damage a map or skiplist for the others. libshr's `CHANGELOG.md` also says which objects to create again.

1. **libshr fixes** - Among others: lost or damaged entries in maps and skiplists (0.21.7, 0.21.9, 0.21.10); waits that returned at once after one `SharedQueue.prod()` (0.21.5); `exceeds_idle_time()` returning `True` up to a second early (0.21.6)
2. **Error text** - An empty part in a multi-part map value is now refused with "invalid argument", as for queues, not "not enough memory"; it is still a `ShareException`

## Changes in v0.7.0

Requires libshr 0.21.3.

1. **Build** - The extension links only against `libshr` and `rt`
2. **Queue layout** - libshr 0.21.0 changed the memory layout of queues, so queues made with an earlier libshr are refused and must be created again; maps and skiplists are not affected

## Changes in v0.6.0

Requires libshr 0.20.0.

1. **`SharedSkiplist`** - Wrapper for libshr's `shared_skiplist`: an ordered key/value map and priority queue (`add`/`put`/`get`/`remove`, `next`, `pop_low`/`pop_high`, `walk`/`keys`/`items`/`values` over a start/stop range, `dict`-style access, `SLFull` modes). Keys and values come back as `bytes`
2. **Read-only maps** - `SharedMap(name, read_only=True)` and `ObjectMap(name=..., read_only=True)`; changing calls raise `ShareException`
3. **Change notification** - `SharedMap.watch()` / `ObjectMap.watch()`, plus `changes()`, `mark()`, `wait()` and `wake()`
4. **Fail-when-full maps** - `when_full=SMFull.FAIL_WHEN_FULL` for `SharedMap` and `ObjectMap`, and a `when_full` property
5. **`SharedQueue.head()`** - Time added and id of the oldest item, without removing it
6. **Fix** - `ObjectMap.destroy()` marked the map closed before libshr's destroy, so a refused destroy (read-only) left it unusable

## Changes in v0.5.0

Requires libshr 0.19.0.

1. **`SharedMap`** - Wrapper for libshr's `shared_map`: add/put/update/get/get_attr/get_select/remove/delete with state tokens and `ShareConflict`, `dict`-style access, `modify`/`incr`/`append`, and iteration (`keys`/`items`/`values`/`scan`)
2. **`ObjectMap`** - `dict`-like map of pickled objects on `SharedMap`, with `Queue`'s ownership and cleanup, and iteration
3. **libshr 0.19 types** - the cdef uses `sh_vec_s` and passes the new `repr` argument to libshr's `shr_q_addv*` (`SharedQueue.addv*` always passes `SH_TUPLE_T`; their Python signatures are unchanged), adds `SH_ERR_BOUNDS`, and `SHType` follows libshr's names: `TUPLE_T`/`OBJ_T` (with `VECTOR_T`/`STRM_T` kept as aliases), `DICT_T` replacing `UTF16_T`, and `STRUCT_T` removed
4. **`with`** - `SharedQueue` and `SharedMap` are context managers
5. **Build** - `PYSHR_LIBSHR_INCLUDE` / `PYSHR_LIBSHR_LIBDIR` point the build at a libshr that is not installed system-wide

## Changes in v0.4.0

1. **`Queue` / `SimpleQueue`** - Added multiprocessing-compatible queue classes
2. **`add()` / `add_wait()` / `add_timedwait()`** - Accept `bytes`, `bytearray` and `memoryview` (previously raised `AttributeError` on bytes)
3. **`close()` / `destroy()`** - Clear the queue pointer and receive buffer, so repeated calls or use after close raise `ShareException` instead of double-freeing or crashing
4. **Receive buffers** - Made per-thread, so concurrent removes from one `SharedQueue` no longer share a buffer
5. **`ShareError.text`** - Added messages for `SH_ERR_CONFLICT` and `SH_ERR_NO_MATCH` (previously `IndexError`)

## Bug Fixes in v0.3.2

The following bugs were fixed to ensure compatibility with libshr 0.17.3:

1. **`unsubscribe()`** - Fixed to call `shr_q_unsubscribe` instead of `shr_q_subscribe`
2. **`exceeds_idle_time()`** - Fixed to pass `(tv_sec, tv_nsec)` instead of `struct timespec*`
3. **`timelimit()`** - Fixed to pass `(tv_sec, tv_nsec)` instead of `struct timespec*`
4. **`target_delay()`** - Fixed to pass `(tv_sec, tv_nsec)` instead of `struct timespec*`
5. **`buffer()`** - Added missing wrapper method for `shr_q_buffer()`
6. **`event_timedwait()`** - Added missing wrapper method for `shr_q_event_timedwait()`
7. **`sq_vec_s` struct** - Fixed platform-specific definition to match C header conditionals
