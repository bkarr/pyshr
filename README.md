# pyshr

Python bindings for [libshr](https://github.com/bkarr/libshr), a C library of
lock-free data structures in POSIX shared memory. pyshr exposes libshr's shared
queue, shared map and shared skiplist to Python through
[CFFI](https://cffi.readthedocs.io/). Processes can then pass messages to each
other through a named queue, or share key/value data through a named map or an
ordered skiplist, held in shared memory without a broker or sockets.

pyshr provides five parts:

- **`SharedQueue`**: a thin, close-to-the-metal wrapper around the libshr queue. It
  supports named queues, raw byte items, typed multi-part items, blocking and
  timed operations, events, signals, item expiration, adaptive LIFO and CoDel
  delay control.
- **`Queue` / `SimpleQueue`**: drop-in replacements for `multiprocessing.Queue`
  and `multiprocessing.SimpleQueue`, built on `SharedQueue`. They carry any
  picklable Python object.
- **`SharedMap`**: a wrapper around the libshr map, with add, put, get, remove
  and token-checked update and delete, plus `dict`-style access and atomic
  read-modify-write helpers (`modify`, `incr`, `append`).
- **`ObjectMap`**: a `dict`-like map of any picklable Python objects, built on
  `SharedMap`, with `Queue`'s ownership and cleanup and the same atomic helpers.
- **`SharedSkiplist`**: a wrapper around the libshr skiplist, an ordered
  key/value map that is also a priority queue: walks in key order over a range,
  and removal of the smallest or largest key.

## Requirements

- Linux (libshr uses POSIX shared memory and semaphores)
- Python 3.8 or later (`Queue` relies on `multiprocessing.resource_tracker`)
- [libshr](https://github.com/bkarr/libshr)'s `future` branch, newer than the
  0.19.0 release (it adds `shared_skiplist.h` and read-only opens), installed
  with `shared.h`, `shared_q.h`, `shared_map.h` and `shared_skiplist.h` on the
  include path and `libshr` on the library path. The 0.19.0 release builds
  pyshr 0.5.0, not this branch
- [cffi](https://pypi.org/project/cffi/) 1.3.1 or later
- libatomic (part of GCC's runtime). libshr uses 128-bit compare-and-swap, which
  is provided by libatomic, so the extension module links against it.

## Installation

    ~ $ git clone https://github.com/bkarr/pyshr.git
    ~ $ cd pyshr
    ~/pyshr $ python setup.py install

The build compiles a CFFI extension module, `_pyshr`, that links against
`libshr`, `rt` and `atomic`. The C struct layouts are selected automatically for
the platform (x86_64 or other).

To build against a libshr that is not installed system-wide, point the build at
its `include` and `lib` directories. The `lib` directory is also recorded as the
extension's runtime library path:

    ~/pyshr $ PYSHR_LIBSHR_INCLUDE=~/libshr/include PYSHR_LIBSHR_LIBDIR=~/libshr/lib python setup.py build

## Quick start

### Drop-in multiprocessing queue

```python
import multiprocessing as mp
from pyshr import Queue

def worker(inq, outq):
    for item in iter(inq.get, None):
        outq.put(item * 2)

if __name__ == '__main__':
    inq, outq = Queue(), Queue(maxsize=100)
    p = mp.Process(target=worker, args=(inq, outq))
    p.start()
    for i in range(5):
        inq.put(i)
    inq.put(None)
    print([outq.get(timeout=5) for _ in range(5)])   # [0, 2, 4, 6, 8]
    p.join()
```

To switch existing code, change `from multiprocessing import Queue` to
`from pyshr import Queue`.

### Named shared queue

Producer:

```python
from pyshr import SharedQueue, SQMode

q = SharedQueue('jobs', SQMode.READWRITE, 1000)   # create, max depth 1000
q.add('hello')                                    # str is sent as UTF-8
q.add(b'\x00\x01 raw bytes')
```

Consumer, in any other process:

```python
from pyshr import SharedQueue, SQMode

q = SharedQueue('jobs', SQMode.READWRITE)         # open existing queue
print(q.remove_wait())                            # [b'hello']
print(q.remove_timedwait(0.5))                    # [b'\x00\x01 raw bytes']
print(q.remove())                                 # [] when the queue is empty
q.close()
```

Remove the queue from the system once no process needs it:

```python
SharedQueue('jobs', SQMode.READWRITE).destroy()
```

### Typed multi-part items

```python
from pyshr import SharedQueue, SQMode, SHType

q = SharedQueue('typed', SQMode.READWRITE, 100)
q.addv([42, 3.14, 'text', b'bytes',
        (SHType.JSON_T, '{"key": "value"}'),
        (SHType.XML_T, '<doc/>')])
print(q.remove())
# [42, 3.14, 'text', b'bytes', (7, '{"key": "value"}'), (8, b'<doc/>')]
q.destroy()
```

## `Queue` and `SimpleQueue`

`Queue(maxsize=0, *, ctx=None)` has the same interface and behavior as
`multiprocessing.Queue`:

| Method | Behavior |
|---|---|
| `put(obj, block=True, timeout=None)` | Pickle `obj` and add it; raises `queue.Full` if no room becomes available |
| `get(block=True, timeout=None)` | Remove and unpickle the next object; raises `queue.Empty` if none arrives |
| `put_nowait(obj)`, `get_nowait()` | Same as `put(obj, False)`, `get(False)` |
| `qsize()`, `empty()`, `full()` | Approximate state, as in multiprocessing |
| `close()` | No more `put`/`get` from this object; later calls raise `ValueError` |
| `join_thread()`, `cancel_join_thread()` | No-ops (there is no feeder thread) |
| `name` | Name of the underlying libshr queue (pyshr-specific) |

`maxsize <= 0` means libshr's system maximum. `ctx` is accepted for
compatibility and ignored. `SimpleQueue()` provides `put(obj)`, `get()`,
`empty()` and `close()`.

How it differs from `multiprocessing.Queue`:

- **No feeder thread.** `put()` has written the item to shared memory when it
  returns. Items are never lost because a process exits before a background
  thread has flushed them, and joining a process that still has queued items
  cannot deadlock.
- **Lifetime.** The process that creates a queue owns it. The queue is removed
  from the system when the owner's `Queue` object is garbage-collected or the
  owner exits. If the owner is killed, the multiprocessing resource tracker
  removes it. Child processes only detach when they exit.
- **Passing to processes.** A queue can be passed to child processes with the
  `fork`, `spawn` and `forkserver` start methods. Under `spawn` and `forkserver`
  the child reopens the queue by name, so the owner must still be running when
  the child starts.
- **Threads.** `put` and `get` can be called from several threads at once.
  Blocking calls wake every 0.1 s internally so that Ctrl-C interrupts them
  promptly.
- **Not provided.** `JoinableQueue` (`task_done`/`join`) is not available, and
  `multiprocessing.Manager` and `Pool` still create their own queues internally.

## `SharedQueue` reference

### Creating, opening and removing

| Call | Description |
|---|---|
| `SharedQueue(name, mode, size=0)` | Open the queue `name` if it exists and `size` is 0; otherwise create it with maximum depth `size` (0 means system maximum). Creating a name that already exists raises `ShareException`. |
| `SharedQueue.is_valid(name)` | `True` if a queue with this name exists |
| `close()` | Detach this process; the queue stays available to others |
| `destroy()` | Detach and remove the queue from the system |

Queue names are POSIX shared memory names; a queue `name` appears as
`/dev/shm/name`. After `close()` or `destroy()`, any further call on the object
raises `ShareException`.

`mode` is one of:

| `SQMode` | Access |
|---|---|
| `IMMUTABLE` | No adds or removes |
| `READ_ONLY` | Remove items only |
| `WRITE_ONLY` | Add items only |
| `READWRITE` | Add and remove items |

### Adding items

| Method | Description |
|---|---|
| `add(data)` | Add one item; fails if the queue is at its depth limit |
| `add_wait(data)` | Add, blocking while the queue is full |
| `add_timedwait(data, time)` | Add, blocking up to `time` seconds (float) while full |
| `addv(items)` | Add one typed multi-part item; fails if at the depth limit |
| `addv_wait(items)` | Typed add, blocking while full |
| `addv_timedwait(items, time)` | Typed add, blocking up to `time` seconds |

`data` may be `str` (sent as UTF-8), `bytes`, `bytearray` or `memoryview`, and
must not be empty. A failed add raises `ShareException`.

`items` is a list or tuple. Each element is either a plain value whose type is
detected automatically, or a `(SHType.X, value)` tuple that sets the type:

| Python value | Stored as | Returned by `remove*` as |
|---|---|---|
| `int` | `INTEGER_T` (8 bytes) | `int` |
| `float` | `FLOAT_T` (8 bytes) | `float` |
| `str` | `ASCII_T` (UTF-8 encoded) | `str` |
| `bytes` | `OBJ_T` | `bytes` |
| `(SHType.UTF8_T, str)` | `UTF8_T` | `str` |
| `(SHType.JSON_T, str)` | `JSON_T` | `(SHType.JSON_T, str)` |
| `(SHType.XML_T, str or bytes)` | `XML_T` | `(SHType.XML_T, bytes)` |

`SHType` follows libshr 0.19's names: `TUPLE_T` (a multi-part value), `OBJ_T`
(a byte object) and `DICT_T` (key/value pairs). The older names `VECTOR_T` and
`STRM_T` remain as aliases. `UTF16_T` and `STRUCT_T` were removed, because
libshr no longer has them.

### Removing items

| Method | Description |
|---|---|
| `remove()` | Remove the next item without blocking |
| `remove_wait()` | Remove, blocking while the queue is empty |
| `remove_timedwait(time)` | Remove, blocking up to `time` seconds while empty |

Each returns the item as a list of its parts; an item added with `add()` comes
back as `[bytes]`. They return `[]` when no item is available (the queue is
empty, or the timeout expired). Several threads may remove from the same
`SharedQueue` object at once.

### Queue state

| Method | Description |
|---|---|
| `count()` | Number of items on the queue |
| `buffer()` | Size in bytes of the queue's shared memory buffer |
| `call_count()` | Number of blocked remove calls |
| `last_empty()` | `(seconds, nanoseconds)` timestamp of the last time the queue went from empty to non-empty |
| `exceeds_idle_time(time)` | `True` if no item has been added within `time` seconds |
| `head()` | `QueueHead(added, id)` for the oldest item, without removing it, or `None` if the queue is empty. `added` is the `(seconds, nanoseconds)` it was added |

`head()` shows how long the front item has waited and whether the queue is
moving. Its age is `time.time_ns()` less `added`, since both use the
`CLOCK_REALTIME` clock. The same `id` from two calls means nothing was removed
from the front in between, telling a stalled queue from a busy one. Ids are
unique but not consecutive, so their difference is not a count. In adaptive
LIFO mode it reports the front of the queue, or the top of the stack if every
item is stacked.

### Events and signals

libshr can report queue events, either polled or delivered as a POSIX signal.

| Method | Description |
|---|---|
| `subscribe(event)`, `unsubscribe(event)` | Enable or disable an event; `SQEvent.ALL` covers every event |
| `is_subscribed(event)` | `True` if the event is enabled |
| `event()` | Return the next pending event, or `SQEvent.NONE` |
| `event_timedwait(time)` | Wait up to `time` seconds for an event |
| `monitor(signo)` | Register this process to receive signal `signo` when events occur |
| `listen(signo)` | Register this process to receive `signo` when items arrive |
| `call(signo)` | Register this process to receive `signo` when a remove blocks on an empty queue |
| `prod()` | Wake at least one blocked caller |
| `level(depth)` | Set the depth that raises `SQEvent.LEVEL` (also the adaptive LIFO threshold) |
| `timelimit(time)` | Set how long an item may wait, in seconds, before `SQEvent.TIME` is raised |

| `SQEvent` | Raised when |
|---|---|
| `INIT` | The first item is added to the queue |
| `LIMIT` | The queue reaches its depth limit |
| `TIME` | An item exceeds the time limit |
| `LEVEL` | The queue reaches the depth set by `level()` |
| `EMPTY` | The last item is removed |
| `NONEMPTY` | An item is added to an empty queue |

### Flow control

| Method | Description |
|---|---|
| `discard(flag)`, `will_discard()` | When `True`, items older than the time limit are discarded instead of returned |
| `clean(time)` | Remove items at the front of the queue that have waited longer than `time` seconds |
| `limit_lifo(flag)`, `will_lifo()` | When `True`, the queue switches to LIFO order while its depth is above the `level()` threshold (adaptive LIFO) |
| `target_delay(time)` | Set a target queueing delay in seconds and enable the CoDel algorithm |

See the [libshr documentation](https://github.com/bkarr/libshr) for full details
of these behaviors.

### Errors

Failures raise `pyshr.ShareException`, with the operation name and libshr's
error text (for example `('add', 'depth limit reached')`).

## `SharedMap` reference

`SharedMap` holds key/value pairs in POSIX shared memory. Any number of
processes and threads can use one map at once, and all operations are
lock-free. Every value returned is a copy.

```python
from pyshr import SharedMap, ShareConflict

m = SharedMap('settings')          # open 'settings', or create it
m['mode'] = 'fast'                 # put
m['limits'] = [10, 2.5, b'raw']    # a list is stored as a multi-part value
print(m['mode'], m['limits'], len(m), 'mode' in m)

item = m.get('mode')               # MapItem(value=['fast'], token=..., type=SHType.ASCII_T)
try:
    m.update('mode', 'safe', item.token)   # succeeds only if nobody changed it
except ShareConflict as exc:
    print('changed by someone else:', exc.current)

m.close()                          # detach; the map stays for other processes
```

### Creating, opening and removing

| Call | Description |
|---|---|
| `SharedMap(name, max_size=0, when_full=SMFull.EVICT_WHEN_FULL)` | Open map `name` if it exists and `max_size` is 0; otherwise create it |
| `SharedMap(name, read_only=True)` | Open the existing map `name` read-only (never creates it) |
| `SharedMap.is_valid(name)` | `True` if map `name` exists |
| `read_only` | `True` if this handle was opened read-only |
| `when_full` | The map's `SMFull` mode, from any handle |
| `close()` | Detach from the map; it remains for other processes |
| `destroy()` | Remove the map from the system |

`max_size` is a memory limit in bytes and must be a multiple of 4096. What a map
does at its limit is set when it is created, by `when_full`:

- `SMFull.EVICT_WHEN_FULL` (the default): adding a value evicts the least
  recently written values to make room.
- `SMFull.FAIL_WHEN_FULL`: nothing is evicted. An add or put that needs memory
  the limit does not allow raises `ShareException` and changes nothing. A
  refusal can depend on the key, since a key whose part of the index is full
  can be refused while others still fit. Removing keys frees memory for later
  calls, but freed blocks are not merged, so a map full of small values may
  still refuse a large one.

Without a limit (0), the map grows as needed, and an add that cannot get memory
raises `ShareException`. As with `SharedQueue`, using a map after
`close()` or `destroy()` raises `ShareException`.

On a read-only handle, every call that would change the map (`add`, `put`,
`update`, `remove`, `delete`, their `*v` forms, `destroy`, and the
conveniences built on them) raises `ShareException`. Reads and iteration work
as usual, and see other processes' changes. The mode is advisory: it belongs to
the handle, the memory is still writable, and any process that can open the map
can open it read-write. It guards against mistakes, not hostile processes.

### Keys and values

Keys are `str` (stored as UTF-8) or `bytes`, `bytearray` or `memoryview`, and
must not be empty. A `str` key and its UTF-8 bytes name the same entry.

A value is stored in one of two ways:

- `bytes`, `bytearray` or `memoryview`: stored as one byte object (`OBJ_T`).
- Anything else that `SharedQueue.addv()` accepts as one part (`int`, `float`,
  `str` or an `(SHType.X, value)` tuple): stored as one typed part, so it comes
  back as the same Python type.

The `*v` methods take a list or tuple of parts, converted as for
`SharedQueue.addv()`. They also take an optional `repr`, the `SHType` the parts
represent together (default `TUPLE_T`; `DICT_T` for key/value pairs).

### Operations

| Method | Description |
|---|---|
| `add(key, value)` / `addv(key, items, repr)` | Add only if `key` is absent. Returns the new token. Raises `ShareConflict` if `key` exists |
| `put(key, value)` / `putv(key, items, repr)` | Add or replace. Returns a `MapItem` with the replaced value (`value` is `None` if `key` was new) and the new token |
| `update(key, value, token)` / `updatev(key, items, token, repr)` | Replace only if the stored token is still `token`. Returns a `MapItem` with the replaced value and the new token |
| `get(key, default=None)` | `MapItem` for `key`, or `default` if it is absent |
| `get_attr(key)` | `MapAttr(type, length, fields, token)` without copying the data. `fields` lists `(SHType, length)` for each part. Returns `None` if `key` is absent |
| `get_select(key, field=0, offset=0, length=None)` | Raw bytes of part `field`, starting at `offset`, at most `length` bytes (default: to the end of the part). Returns a `MapItem` whose `value` is `bytes` and whose `type` is the part's type, or `None` if `key` is absent |
| `remove(key)` | Remove `key`. Returns a `MapItem` with its value, or `None` if it was absent |
| `delete(key, token)` | Remove `key` only if the stored token is still `token`. Returns a `MapItem` with the removed value |
| `count()` | Number of keys |

`MapItem(value, token, type)`: `value` is the list of parts, as
`SharedQueue.remove()` returns them. `token` identifies this version of the value.
`type` is the value's `SHType`; for a multi-part value, this is the `repr` it was
stored with.

Tokens change whenever a value is written, and are never reused. To change a
value safely when other processes may write it too, `get()` it, then
`update()` or `delete()` with its token. If the value changed in between,
`update()` and `delete()` raise `ShareConflict`. Its `current` attribute holds a
`MapItem` with the value and token now stored, ready for a retry. `update()` and
`delete()` raise `KeyError` if `key` is absent. `get_select()` raises
`IndexError` for a part that does not exist.

### `dict`-style access

| Expression | Same as |
|---|---|
| `m[key]` | `get(key)`, returning the single part itself, or the list of parts for a multi-part value. Raises `KeyError` if `key` is absent |
| `m[key] = value` | `put(key, value)` |
| `del m[key]` | `remove(key)`, raising `KeyError` if `key` is absent |
| `key in m` | `get_attr(key) is not None` |
| `len(m)` | `count()` |

A multi-part value with one part reads back from `m[key]` the same as a single
value.

### Iteration

| Method | Description |
|---|---|
| `keys(prefix=None)` / `for k in m` | Each key once, or each key beginning with `prefix` (`str` or bytes-like) |
| `items(prefix=None)` | `(key, value)` pairs, with values as `m[key]` returns them. `dict(m)` also works |
| `values(prefix=None)` | Values as `m[key]` returns them |
| `scan(prefix=None, after_token=0, keys_only=False)` | `(key, MapItem)` for every entry, with the key as `bytes`. `after_token` limits it to entries written after that token. With `keys_only`, values are not copied and `MapItem.value` is `None` |

Keys come back as `str` if they are valid UTF-8, otherwise as `bytes`; either
form names the same entry. Order is arbitrary. These return iterators, not
views, so `len(m.keys())` does not work: use `len(m)`.

Iterating does not lock the map, so other processes and threads carry on
writing. A key present for the whole iteration is returned, with a value it had
during it; a key added or removed meanwhile may or may not be. `scan()` may
return a key twice if the map grows while it runs; `keys()`, `items()` and
`values()` drop the repeats, keeping a set of the keys seen so far.

### Change notification

`watch()` follows a map as it changes: it returns each entry added or replaced,
then sleeps until something else changes, for as long as you iterate.

```python
import threading
from pyshr import SharedMap

stop = threading.Event()
m = SharedMap('settings', read_only=True)   # a watcher needs no write access
for key, item in m.watch(stop=stop):
    print(key, item.value)                  # b'mode' ['fast'] ...
```

| Method | Description |
|---|---|
| `watch(prefix=None, after_token=None, timeout=None, stop=None, keys_only=False)` | `(key, MapItem)` for every add or replace, as `scan()` returns them, waiting when there are none. Ends after `timeout` seconds with no change, or when `stop` is set |
| `wait(seen, timeout=None, stop=None)` | Sleep until `changes()` differs from `seen`. `True` if it did, `False` on timeout or `stop` |
| `changes()` | Count of changes: every add, put, update, delete, remove, eviction and `wake()`. It wraps, so compare it only for equality |
| `mark()` | A token below every entry not yet written, for building your own feed from `changes()`, `mark()`, `scan(after_token=...)` and `wait()` |
| `wake()` | Count a change without making one, so every `wait()` and `watch()` on the map, in any process, returns at once |

`after_token=None` starts from now, `0` first returns every entry already
present, and a token resumes after it. `stop` is anything with `is_set()`, such
as a `threading.Event` or `multiprocessing.Event`. It is checked every 0.1 s, so
set it and call `wake()` to end a watch at once. Waits run in 0.1 s slices so
Ctrl-C interrupts them.

A watch misses no add or replace. It may return a key more than once, and a key
written twice between looks comes back once with its latest value: compare
`MapItem.token` to tell versions apart. Removed keys wake a watch but are not
returned, since there is no entry left to return.

### Conveniences

| Method | Description |
|---|---|
| `get_value(key, default=None)` | The value as `m[key]` returns it, or `default` if `key` is absent |
| `pop(key[, default])` | Remove `key` and return its value. Returns `default` if `key` is absent, or raises `KeyError` if no default was given |
| `setdefault(key, default)` | Return the value of `key`, first adding `default` if `key` is absent. Atomic |
| `put_many(other=(), **kwargs)` | `put` each pair of a mapping or iterable of pairs, like `dict.update()` (named differently because `update()` is the token-checked replace) |
| `modify(key, fn[, default])` | Atomically replace the value with `fn(value)` and return the new value. If `key` is absent, add `fn(default)`, or raise `KeyError` if no default was given |
| `incr(key, n=1, default=0)` | Atomically add `n` to a number and return the result |
| `append(key, part)` | Atomically add `part` to the end of the value, which becomes a multi-part value |
| `with SharedMap(...) as m:` | Closes the map at the end of the block, unless it was already closed or destroyed |

`modify()` reads the value and its token, calls `fn`, and writes the result with
`update()`. If another process or thread wrote the key in between, it reads
again and calls `fn` again, so `fn` may run more than once and should have no
side effects. A list returned by `fn` is stored as a multi-part value, keeping
the `repr` of the value it replaces. `SharedQueue` also supports `with`.

## `ObjectMap`

`ObjectMap` is a `dict`-like map whose values are any picklable Python objects.
Each value is pickled with `ForkingPickler`, as `Queue` does, and stored as one
byte object in a `SharedMap`.

```python
import multiprocessing as mp
from pyshr import ObjectMap

def worker(results, n):
    results[f'square{n}'] = {'n': n, 'square': n * n}
    results.incr('done')

if __name__ == '__main__':
    results = ObjectMap()
    procs = [mp.Process(target=worker, args=(results, n)) for n in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    print(results['done'], results['square3'])
```

| Call | Description |
|---|---|
| `ObjectMap(max_size=0)` | Create a private map owned by this process |
| `ObjectMap(max_size, when_full=SMFull.FAIL_WHEN_FULL)` | At the size limit, raise `ShareException` instead of evicting, as for `SharedMap`. Set when the map is created |
| `ObjectMap(max_size=0, name=name)` | Open or create the named map `name`, which persists until `destroy()` |
| `ObjectMap(name=name, read_only=True)` | Open the existing named map `name` read-only, as for `SharedMap`. A read-only `ObjectMap` passed to another process stays read-only |
| `m[key]`, `m[key] = v`, `del m[key]`, `key in m`, `len(m)` | As for `dict` |
| `keys(prefix=None)`, `items(prefix=None)`, `values(prefix=None)`, `for k in m` | As for `SharedMap`, with values unpickled |
| `watch(prefix=None, after_token=None, timeout=None, stop=None)` | `(key, value)` for every add or replace, waiting when there are none, as for `SharedMap.watch()`, with keys as `keys()` returns them and values unpickled. `close()` from another thread ends it with `ValueError` |
| `wake()` | Make every `watch()` on the map, in any process, return at once |
| `get(key, default=None)`, `pop(key[, default])`, `setdefault(key, default=None)`, `update(other=(), **kwargs)` | As for `dict`. `setdefault` is atomic |
| `modify(key, fn[, default])`, `incr(key, n=1, default=0)` | Atomic read-modify-write, as for `SharedMap` |
| `append(key, item)` | Atomically append `item` to the list at `key` and return the new list. An absent key gets `[item]` |
| `close()` | No further use from this process. A non-owner detaches now. The owner keeps the map for others until its `ObjectMap` is collected |
| `destroy()` | Remove the map from the system now |
| `name` | Name of the underlying map |
| `read_only` | `True` if opened read-only |
| `when_full` | The map's `SMFull` mode |

Keys are `str` or bytes-like, as for `SharedMap`. A private map follows
`Queue`'s lifecycle: the creating process owns it and destroys it when its
`ObjectMap` is garbage collected or the process exits, and the multiprocessing
resource tracker removes it if the owner is killed. Children inherit it with
`fork`. With `spawn` or `forkserver`, only its name is pickled and the child
reopens it, so the owner must still be alive. A `with` block calls `close()`.
Use after `close()` raises `ValueError`.

Unpickling can run arbitrary code, so share an `ObjectMap` only with processes
you trust, as for `multiprocessing.Queue`.

## `SharedSkiplist` reference

`SharedSkiplist` holds key/value pairs in shared memory, ordered by key. Use it
for range queries, ordered walks, or as a shared priority queue.

```python
from pyshr import SharedSkiplist, SLFull

jobs = SharedSkiplist('jobs')              # open 'jobs', or create it
for priority, job in [(5, b'backup'), (1, b'page oncall'), (3, b'reindex')]:
    jobs[priority.to_bytes(4, 'big')] = job  # big-endian: numeric order

print(list(jobs.values()))                 # [b'page oncall', b'reindex', b'backup']
item = jobs.pop_low()                      # most urgent first
print(int.from_bytes(item.key, 'big'), item.value)   # 1 b'page oncall'
jobs.destroy()
```

Keys are `str` (stored as UTF-8) or bytes-like and must not be empty. They are
ordered by their bytes, a shorter key before a longer one that starts with it,
so store integers big-endian (`n.to_bytes(8, 'big')`) to order them
numerically. Keys always come back as `bytes`. Values are bytes-like, not empty,
and come back as `bytes`.

### Creating, opening and removing

| Call | Description |
|---|---|
| `SharedSkiplist(name, max_size=0, when_full=SLFull.FAIL_WHEN_FULL)` | Open skiplist `name` if it exists and `max_size` is 0; otherwise create it |
| `SharedSkiplist(name, read_only=True)` | Open the existing skiplist read-only, with the same advisory rules as `SharedMap` |
| `SharedSkiplist.is_valid(name)` | `True` if skiplist `name` exists |
| `read_only`, `when_full` | The handle's mode, and what the skiplist does when full |
| `close()`, `destroy()` | Detach, or remove the skiplist from the system |

`max_size` is a memory limit in bytes, a multiple of 4096. At the limit, an add
or put raises `ShareException` (`SLFull.FAIL_WHEN_FULL`), or evicts the
smallest key (`SLFull.EVICT_LOW`) or the largest (`SLFull.EVICT_HIGH`). With
eviction, adding a key that would itself be evicted first raises
`ShareException`.

### Operations

| Method | Description |
|---|---|
| `add(key, value)` | Add only if `key` is absent. Raises `ShareConflict` (with `current` `None`) if it is present |
| `put(key, value)` | Add or replace. Returns a `SkipItem` with the replaced value, or `None` if `key` was new |
| `get(key, default=None)` | `SkipItem` for `key`, or `default` if it is absent |
| `remove(key)` | Remove `key`. Returns its `SkipItem`, or `None` if it was absent |
| `next(key=None, inclusive=False, keys_only=False)` | `SkipItem` of the first key after `key` (or the first of all), or `None` at the end. `inclusive` includes `key` itself; `keys_only` skips copying the value |
| `pop_low()`, `pop_high()` | Remove and return the `SkipItem` of the smallest or largest key, or `None` if empty |
| `count()` | Number of keys |

`SkipItem(key, value, token)`: the key and value as `bytes`, and a token that
changes whenever the key's value is replaced. There is no token-checked update.

### Ordered iteration and `dict`-style access

| Call | Description |
|---|---|
| `walk(start=None, stop=None, keys_only=False)` | `SkipItem`s in key order, from `start` (included) to `stop` (excluded), like `range` |
| `keys(start, stop)`, `items(start, stop)`, `values(start, stop)`, `for k in sl` | The same range, as keys, `(key, value)` pairs or values. `dict(sl)` also works |
| `sl[key]`, `sl[key] = value`, `del sl[key]`, `key in sl`, `len(sl)`, `pop(key[, default])` | As for `dict`, with values as `bytes` |

Walks hold nothing between keys, so other processes and threads carry on
writing. A key present for the whole walk is returned, in order, with a value it
had during the walk; a key added or removed meanwhile may or may not be.

## Running the tests

Build the extension in place, then run the tests with the build directory on
the path:

    ~/pyshr $ python setup.py build
    ~/pyshr $ PYTHONPATH=.:build/lib.linux-x86_64-cpython-312 python3 -m unittest discover -s tests

Adjust the `build/lib...` directory name for your Python version.

## License

MIT. See [LICENSE](LICENSE).
