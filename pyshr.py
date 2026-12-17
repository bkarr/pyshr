"""
    Package is wrapper for the libshr C library implemented using CFFI
"""
from __future__ import print_function
from builtins import int
import math
import os
import queue as _queue
import signal
import sys
import threading
import uuid
import weakref
from collections import namedtuple
from multiprocessing import resource_tracker
from multiprocessing.reduction import ForkingPickler
from time import monotonic as _monotonic

from __about__ import (__author__, __email__, __libshr_version__, __license__,
                       __summary__, __title__, __uri__, __version__)
from _pyshr import ffi, lib

__all__ = [
    "__title__", "__summary__", "__uri__", "__version__", "__author__",
    "__email__", "__license__", "__libshr_version__", 'ShareException',
    'ShareConflict', 'SHType', 'SQMode', 'SQEvent', 'SharedQueue', 'Queue',
    'SimpleQueue', 'SharedMap', 'MapItem', 'MapAttr', 'ObjectMap',
    'SharedSkiplist', 'SkipItem', 'SLFull', 'QueueHead', 'SMFull'
]



class ShareException(Exception):
    pass


class ShareConflict(ShareException):
    ''' a conditional map operation found a different state

        current - MapItem holding the value and state token in the map
    '''
    def __init__(self, op, current):
        super().__init__(op, ShareError.text[SHStatus.SH_ERR_CONFLICT])
        self.current = current


class ShareError():
    text = [
        "success",
        "retry",
        "no items on queue",
        "depth limit reached",
        "invalid argument",
        "not enough memory to satisfy request",
        "permission error",
        "existence error",
        "invalid state",
        "problem with path name",
        "required operation not supported",
        "system error",
        "update conflict",
        "no match found for key",
        "exceeds data bounds"
    ]


class SHStatus():
    SH_OK = 0                  # success
    SH_RETRY = 1               # retry previous
    SH_ERR_EMPTY = 2           # no items available
    SH_ERR_LIMIT = 3           # depth limit reached
    SH_ERR_ARG = 4             # invalid argument
    SH_ERR_NOMEM = 5           # not enough memory to satisfy request
    SH_ERR_ACCESS = 6          # permission error
    SH_ERR_EXIST = 7           # existence error
    SH_ERR_STATE = 8           # invalid state
    SH_ERR_PATH = 9            # problem with path name
    SH_ERR_NOSUPPORT = 10      # required operation not supported
    SH_ERR_SYS = 11            # system error
    SH_ERR_CONFLICT = 12       # update conflict
    SH_ERR_NO_MATCH = 13       # no match found for key
    SH_ERR_BOUNDS = 14         # exceeds data bounds
    SH_ERR_MAX = 15

    @staticmethod
    def is_valid(status):
        if status is None:
            return False
        if not isinstance(status, int):
            return False
        if status >= SHStatus.SH_OK and status < SHStatus.SH_ERR_MAX:
            return True
        return False


class SQMode():
    IMMUTABLE = 0
    READ_ONLY = 1
    WRITE_ONLY = 2
    READWRITE = 3

    @staticmethod
    def is_valid(mode):
        if mode is None:
            return False
        if not isinstance(mode, int):
            return False
        if mode >= SQMode.IMMUTABLE and mode <= SQMode.READWRITE:
            return True
        return False


class SQEvent():
    ALL = 0         # not an event, used to simplify subscription
    NONE = 0        # non-event
    INIT = 1        # first item added to queue
    LIMIT = 2       # queue limit reached
    TIME = 3        # max time limit reached
    LEVEL = 4       # depth level reached
    EMPTY = 5       # last item on queue removed
    NONEMPTY = 6    # item added to empty queue

    @staticmethod
    def is_valid(event):
        if event is None:
            return False
        if not isinstance(event, int):
            return False
        if event >= SQEvent.NONE and event <= SQEvent.NONEMPTY:
            return True
        return False


class SHType():
    TUPLE_T = 0             # tuple of multiple types
    OBJ_T = 1               # unspecified byte object
    INTEGER_T = 2           # integer data type determined by length
    FLOAT_T = 3             # floating point type determined by length
    ASCII_T = 4             # ascii string (char values 0-127)
    UTF8_T = 5              # utf-8 string
    DICT_T = 6              # key/value pairs
    JSON_T = 7              # json string
    XML_T = 8               # xml string

    # names used before libshr 0.19
    VECTOR_T = TUPLE_T
    STRM_T = OBJ_T

    @staticmethod
    def is_valid(sqtype):
        if sqtype is None:
            return False
        if not isinstance(sqtype, int):
            return False
        if sqtype >= SHType.TUPLE_T and sqtype <= SHType.XML_T:
            return True
        return False


def _timespec(seconds):
    ''' convert float seconds to a new struct timespec '''
    ts = ffi.new('struct timespec *')
    ts.tv_sec = math.trunc(seconds)
    ts.tv_nsec = int(math.modf(seconds)[0] * 1000000000)
    return ts


def _to_vector(items, vector, vcnt, buffers):
    ''' fill vector with the parts of items, keeping their data in buffers '''
    for i in range(vcnt):
        d_type = type(items[i])
        data = items[i]
        if d_type == tuple:
            d_type = items[i][0]
            if not SHType.is_valid(d_type) or len(items[i]) != 2:
                raise ShareException('_to_vector',
                                     ShareError.text[lib.SH_ERR_ARG], items[i])
            data = items[i][1]

        if d_type == int or (d_type == SHType.INTEGER_T and isinstance(data, int)):
            vector[i].type = lib.SH_INTEGER_T
            vector[i].len = 8
            buffers.append(ffi.new("long long *", data))
            vector[i].base = buffers[i]
        elif d_type == float or d_type == SHType.FLOAT_T:
            vector[i].type = lib.SH_FLOAT_T
            vector[i].len = 8
            buffers.append(ffi.new("double *", data))
            vector[i].base = buffers[i]
        elif d_type == str or d_type == SHType.ASCII_T:
            vector[i].type = lib.SH_ASCII_T
            data = data.encode(encoding = 'utf-8')
            vector[i].len = len(data)
            buffers.append(ffi.new('char[]', data))
            vector[i].base = buffers[i]
        elif d_type == SHType.XML_T:
            if isinstance(data, str):
                data = data.encode(encoding = 'utf-8')
            vector[i].type = lib.SH_XML_T
            vector[i].len = len(data)
            buffers.append(ffi.new('char[]', data))
            vector[i].base = buffers[i]
        elif d_type == str or d_type == SHType.UTF8_T:
            vector[i].type = lib.SH_UTF8_T
            data = data.encode()
            vector[i].len = len(data)
            buffers.append(ffi.new('char[]', data))
            vector[i].base = buffers[i]
        elif d_type == SHType.JSON_T:
            vector[i].type = lib.SH_JSON_T
            data = data.encode()
            vector[i].len = len(data)
            buffers.append(ffi.new('char[]', data))
            vector[i].base = buffers[i]
        elif d_type == bytes or d_type == SHType.OBJ_T:
            vector[i].type = lib.SH_OBJ_T
            vector[i].len = len(data)
            buffers.append(ffi.new('char[]', data))
            vector[i].base = buffers[i]
        elif '__len__' in dir(data):
            vector[i].type = lib.SH_OBJ_T
            vector[i].len = len(data)
            buffers.append(ffi.new('char[]', data))
            vector[i].base = buffers[i]
        else:
            raise ShareException('_to_vector', ShareError.text[lib.SH_ERR_ARG],
                                 data)


def _to_list(item):
    ''' convert the parts of a returned item to a list of Python values '''
    result = []
    for i in range(item.vcount):
        d_type = item.vector[i].type
        d_base = item.vector[i].base
        d_len = item.vector[i].len
        if d_type == lib.SH_INTEGER_T:
            if d_len == 4:
                result.append(int(ffi.cast('int *', d_base)[0]))
            else:
                result.append(int(ffi.cast('long *', d_base)[0]))
        elif d_type == lib.SH_FLOAT_T:
            if d_len == 8:
                result.append(float(ffi.cast('double *', d_base)[0]))
            else:
                raise ShareException('_to_list', 'incompatible float type')
        elif d_type == lib.SH_ASCII_T:
            result.append(bytes.decode(bytes(ffi.buffer(d_base, d_len))))
        elif d_type == lib.SH_OBJ_T:
            result.append(bytes(ffi.buffer(d_base, d_len)))
        elif d_type == lib.SH_XML_T:
            result.append((d_type, bytes(ffi.buffer(d_base, d_len))))
        elif d_type == lib.SH_UTF8_T:
            result.append(bytes.decode(bytes(ffi.buffer(d_base, d_len))))
        elif d_type == lib.SH_JSON_T:
            result.append((d_type, bytes.decode(bytes(ffi.buffer(d_base, d_len)))))
        else:
            raise ShareException('_to_list', 'incompatible data type')
    return result


class _RecvBuffer:
    ''' receive buffer that libshr grows with realloc as needed
        one exists per thread so concurrent removes do not share memory
    '''
    __slots__ = ('buff', 'size')

    def __init__(self):
        self.buff = ffi.new('void *[1]')
        self.size = ffi.new('size_t *')

    def free(self, _free=lib.free, _null=ffi.NULL):
        if self.buff[0] != _null:
            _free(self.buff[0])
            self.buff[0] = _null
            self.size[0] = 0

    __del__ = free


QueueHead = namedtuple('QueueHead', ['added', 'id'])
QueueHead.__doc__ = ''' the oldest item of a SharedQueue, from SharedQueue.head()

    added - (tv_sec, tv_nsec) when the item was added (CLOCK_REALTIME)
    id    - unique id of the item
'''


class SharedQueue:

    @staticmethod
    def is_valid(name):
        ''' checks that name matches an existing = 1 valid queue '''
        if name is None or not isinstance(name, str):
            raise ShareException('is_valid', ShareError.text[lib.SH_ERR_ARG])
        return lib.shr_q_is_valid(name.encode(encoding = 'utf-8'))

    def __init__(self, name, mode, size=0):
        ''' constructor for queue object
            name - string name of queue
            mode - SQMode instance for access
            size - max size if creating new queue, 0 defaults to system max
        '''
        if not SQMode.is_valid(mode):
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG],
                                 mode)
        if name is None or not isinstance(name, str):
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG],
                                 name)
        if not isinstance(size, int):
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG],
                                 size)

        self._local = threading.local()
        name = name.encode(encoding = 'utf-8')
        self.pq = ffi.new("shr_q_s *[1]")
        if lib.shr_q_is_valid(name) and size == 0:
            status = lib.shr_q_open(self.pq, name, mode)
            if status:
                raise ShareException('open', ShareError.text[status])
        else:
            status = lib.shr_q_create(self.pq, name, size, mode)
            if status:
                raise ShareException('create', ShareError.text[status])

    @property
    def _recv(self):
        ''' receive buffer for the calling thread '''
        rb = getattr(self._local, 'rb', None)
        if rb is None:
            rb = self._local.rb = _RecvBuffer()
        return rb

    @property
    def buff(self):
        return self._recv.buff

    @property
    def buff_sz(self):
        return self._recv.size

    def _handle(self):
        ''' queue pointer, raises if queue was closed or destroyed '''
        handle = self.pq[0]
        if handle == ffi.NULL:
            raise ShareException('queue', 'queue is closed')
        return handle

    def _release(self):
        self.pq[0] = ffi.NULL
        rb = getattr(self._local, 'rb', None)
        if rb is not None:
            rb.free()

    @staticmethod
    def _as_bytes(op, data):
        if isinstance(data, str):
            return data.encode(encoding = 'utf-8')
        if isinstance(data, (bytes, bytearray, memoryview)):
            return bytes(data)
        raise ShareException(op, 'incompatible data type', data)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.pq[0] != ffi.NULL:
            self.close()

    def destroy(self):
        ''' destroy queue
        '''
        if self.pq[0] == ffi.NULL:
            raise ShareException('destroy', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_q_destroy(self.pq)
        if status:
            raise ShareException('destroy', ShareError.text[status])
        self._release()

    def close(self):
        ''' close queue instance, preserves queue
        '''
        if self.pq[0] == ffi.NULL:
            raise ShareException('close', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_q_close(self.pq)
        if status:
            raise ShareException('close', ShareError.text[status])
        self._release()

    def add(self, data):
        ''' add data stream to queue
        '''
        data = self._as_bytes('add', data)
        status = lib.shr_q_add(self._handle(), data, len(data))
        if status:
            raise ShareException('add', ShareError.text[status])

    def add_wait(self, data):
        ''' add data stream to queue, block if full
        '''
        data = self._as_bytes('add_wait', data)
        status = lib.shr_q_add_wait(self._handle(), data, len(data))
        if status:
            raise ShareException('add_wait', ShareError.text[status])

    def add_timedwait(self, data, time):
        '''
        add data stream to queue, block for time if full
        data - string or bytes to put on queue
        time - float of time to wait
        '''
        data = self._as_bytes('add_timedwait', data)
        ts = ffi.new('struct timespec *')
        split = math.modf(time)
        ts.tv_sec = int(split[1])
        ts.tv_nsec = int(split[0] * 1000000000)
        status = lib.shr_q_add_timedwait(self._handle(), data, len(data), ts)
        if status:
            raise ShareException('add_timedwait', ShareError.text[status])

    def __to_vector(self, items, vector, vcnt, buffers):
        _to_vector(items, vector, vcnt, buffers)

    def addv(self, items):
        ''' add list to queue
        '''
        if not isinstance(items, (list, tuple)):
            raise ShareException('add', 'incompatible data type', items)
        vcnt = len(items)
        vector = ffi.new('sh_vec_s[]', vcnt)
        buffers = []
        self.__to_vector(items, vector, vcnt, buffers)
        status = lib.shr_q_addv(self._handle(), vector, vcnt, lib.SH_TUPLE_T)
        if status:
            raise ShareException('add', ShareError.text[status])

    def addv_wait(self, items):
        ''' add arbitrary data to queue, block if full
        '''
        if not isinstance(items, (list, tuple)):
            raise ShareException('add', 'incompatible data type', items)
        vcnt = len(items)
        vector = ffi.new('sh_vec_s[]', vcnt)
        buffers = []
        self.__to_vector(items, vector, vcnt, buffers)
        status = lib.shr_q_addv_wait(self._handle(), vector, vcnt,
                                      lib.SH_TUPLE_T)
        if status:
            raise ShareException('add_wait', ShareError.text[status])

    def addv_timedwait(self, items, time):
        ''' add arbitrary data to queue, block for time if full
            items - list of items to put on queue
            time - float of time to wait
        '''
        if not isinstance(items, (list, tuple)):
            raise ShareException('add', 'incompatible data type', items)
        ts = ffi.new('struct timespec *')
        split = math.modf(time)
        ts.tv_sec = int(split[1])
        ts.tv_nsec = int(split[0] * 1000000000)
        vcnt = len(items)
        vector = ffi.new('sh_vec_s[]', vcnt)
        buffers = []
        self.__to_vector(items, vector, vcnt, buffers)
        status = lib.shr_q_addv_timedwait(self._handle(), vector, vcnt,
                                           lib.SH_TUPLE_T, ts)
        if status:
            raise ShareException('add_timedwait', ShareError.text[status])

    def _to_list(self, item):
        return _to_list(item)

    def remove(self):
        ''' remove item from queue without blocking
        '''
        item = ffi.new('sq_item_s *')
        item = lib.shr_q_remove(self._handle(), self.buff, self.buff_sz)
        if item.status == lib.SH_ERR_EMPTY:
            return []
        if item.status:
            raise ShareException('remove', ShareError.text[item.status])
        return self._to_list(item)

    def remove_wait(self):
        ''' remove item from queue, block if empty
        '''
        item = ffi.new('sq_item_s *')
        item = lib.shr_q_remove_wait(self._handle(), self.buff, self.buff_sz)
        if item.status == lib.SH_ERR_EMPTY:
            return []
        if item.status:
            raise ShareException('remove_wait', ShareError.text[item.status])
        return self._to_list(item)

    def remove_timedwait(self, time):
        ''' remove item from queue, block for time if empty
            time - float of time to wait
        '''
        item = ffi.new('sq_item_s *')
        ts = ffi.new('struct timespec *')
        ts.tv_sec = math.trunc(time)
        ts.tv_nsec = int(math.modf(time)[0] * 1000000000)
        item = lib.shr_q_remove_timedwait(self._handle(), self.buff, self.buff_sz, ts)
        if item.status == lib.SH_ERR_EMPTY:
            return []
        if item.status:
            raise ShareException('remove_timedwait',
                                 ShareError.text[item.status])
        return self._to_list(item)

    def monitor(self, signo):
        ''' registers as monitoring process using specified signal
        '''
        if signo is None or not isinstance(signo, int):
            raise ShareException('monitor', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_q_monitor(self._handle(), signo)
        if status:
            raise ShareException('monitor', ShareError.text[status])

    def listen(self, signo):
        ''' registers as listening process for arrivals using specified signal
        '''
        if signo is None or not isinstance(signo, int):
            raise ShareException('monitor', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_q_listen(self._handle(), signo)
        if status:
            raise ShareException('monitor', ShareError.text[status])

    def call(self, signo):
        ''' registers as called process for blocked removes using specified signal
        '''
        if signo is None or not isinstance(signo, int):
            raise ShareException('monitor', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_q_call(self._handle(), signo)
        if status:
            raise ShareException('monitor', ShareError.text[status])

    def event(self):
        ''' return active event
        '''
        return int(lib.shr_q_event(self._handle()))

    def event_timedwait(self, time):
        ''' return active event, wait up to specified time for an event
        '''
        ts = ffi.new('struct timespec *')
        ts.tv_sec = math.trunc(time)
        ts.tv_nsec = int(math.modf(time)[0] * 1000000000)
        return int(lib.shr_q_event_timedwait(self._handle(), ts))

    def exceeds_idle_time(self, time):
        ''' tests to see if no item has been added within the specified time
        '''
        ts = ffi.new('struct timespec *')
        ts.tv_sec = math.trunc(time)
        ts.tv_nsec = int(math.modf(time)[0] * 1000000000)
        return lib.shr_q_exceeds_idle_time(self._handle(), ts.tv_sec, ts.tv_nsec)

    def count(self):
        ''' count of items on queue
        '''
        return int(lib.shr_q_count(self._handle()))

    def level(self, depth):
        ''' sets value for queue depth level event generation and for adaptive LIFO
        '''
        if depth is None or not isinstance(depth, int):
            raise ShareException('level', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_q_level(self._handle(), depth)
        if status:
            raise ShareException('level', ShareError.text[status])

    def timelimit(self, time):
        ''' sets time limit of item on queue before producing a max time limit event
        '''
        ts = ffi.new('struct timespec *')
        ts.tv_sec = math.trunc(time)
        ts.tv_nsec = int(math.modf(time)[0] * 1000000000)
        status = lib.shr_q_timelimit(self._handle(), ts.tv_sec, ts.tv_nsec)
        if status:
            raise ShareException('timelimit', ShareError.text[status])

    def clean(self, time):
        ''' remove items from front of queue that have exceeded timelimit
        '''
        ts = ffi.new('struct timespec *')
        ts.tv_sec = math.trunc(time)
        ts.tv_nsec = int(math.modf(time)[0] * 1000000000)
        status = lib.shr_q_clean(self._handle(), ts)
        if status:
            raise ShareException('clean', ShareError.text[status])

    def last_empty(self):
        ''' returns timestamp of last time queue became non-empty
        '''
        ts = ffi.new('struct timespec *')
        ts.tv_sec = 0
        ts.tv_nsec = 0
        status = lib.shr_q_last_empty(self._handle(), ts)
        if status:
            raise ShareException('last_empty', ShareError.text[status])
        return (ts.tv_sec, ts.tv_nsec)

    def head(self):
        ''' QueueHead(added, id) of the oldest item, without removing it, or
            None if the queue is empty

            added - (tv_sec, tv_nsec) when the item was added, on the
                    CLOCK_REALTIME clock that time.time_ns() also reads
            id    - unique id of the item: the same id from two calls means
                    nothing was removed from the front in between; ids are
                    not consecutive, so their difference is not a count
        '''
        ts = ffi.new('struct timespec *')
        ident = ffi.new('long *')
        status = lib.shr_q_head(self._handle(), ts, ident)
        if status == lib.SH_ERR_EMPTY:
            return None
        if status:
            raise ShareException('head', ShareError.text[status])
        return QueueHead((int(ts.tv_sec), int(ts.tv_nsec)), int(ident[0]))

    def discard(self, flag):
        ''' discard items that exceed expiration time limit
        '''
        if flag is None or not isinstance(flag, bool):
            raise ShareException('discard', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_q_discard(self._handle(), flag)
        if status:
            raise ShareException('discard', ShareError.text[status])

    def will_discard(self):
        ''' tests to see if queue will discard expired items
        '''
        return lib.shr_q_will_discard(self._handle())

    def limit_lifo(self, flag):
        ''' treat depth limit as limit for adaptive LIFO behavior
        '''
        if flag is None or not isinstance(flag, bool):
            raise ShareException('limit_lifo', ShareError.text[lib.SH_ERR_ARG])

        status = lib.shr_q_limit_lifo(self._handle(), flag)
        if status:
            raise ShareException('limit_lifo', ShareError.text[status])

    def will_lifo(self):
        ''' tests to see if queue will used adaptive LIFO
        '''
        return lib.shr_q_will_lifo(self._handle())

    def subscribe(self, event):
        ''' subscribe to see specified event
        '''
        if not SQEvent.is_valid(event):
            raise ShareException('subscribe', ShareError.text[lib.SH_ERR_ARG])

        status = lib.shr_q_subscribe(self._handle(), event)
        if status:
            raise ShareException('subscribe', ShareError.text[status])

    def unsubscribe(self, event):
        ''' remove subscription for specified event
        '''
        if not SQEvent.is_valid(event):
            raise ShareException('unsubscribe', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_q_unsubscribe(self._handle(), event)
        if status:
            raise ShareException('unsubscribe', ShareError.text[status])

    def is_subscribed(self, event):
        ''' returns true if event subscribed, otherwise false
        '''
        if not SQEvent.is_valid(event):
            raise ShareException('is_subscribed',
                                 ShareError.text[lib.SH_ERR_ARG])
        return lib.shr_q_is_subscribed(self._handle(), event)

    def prod(self):
        ''' activates at least one blocked caller
        '''
        status = lib.shr_q_prod(self._handle())
        if status:
            raise ShareException('prod', ShareError.text[status])

    def call_count(self):
        ''' count of blocked remove calls
        '''
        return int(lib.shr_q_call_count(self._handle()))

    def buffer(self):
        ''' returns size of shared memory buffer for queue
        '''
        return int(lib.shr_q_buffer(self._handle()))

    def target_delay(self, time):
        ''' sets target delay and activates CoDel algorithm
        '''
        ts = ffi.new('struct timespec *')
        ts.tv_sec = math.trunc(time)
        ts.tv_nsec = int(math.modf(time)[0] * 1000000000)
        status = lib.shr_q_target_delay(self._handle(), ts.tv_sec, ts.tv_nsec)
        if status:
            raise ShareException('target_delay', ShareError.text[status])

_MISSING = object()


class _Stop:
    ''' an is_set() that calls fn, for the stop argument of SharedMap.wait() '''
    __slots__ = ('is_set',)

    def __init__(self, fn):
        self.is_set = fn


def _plain(parts):
    ''' a single part as itself, several as a list '''
    return parts[0] if len(parts) == 1 else parts


def _modify(m, key, fn, default, encode=None, decode=None):
    ''' compare-and-swap loop on SharedMap m: replace the value of key with
        fn(value) using its state token, retrying if another writer got
        there first; encode(value, item) gives (value, parts, repr) to
        store and decode(item) the value to pass to fn
    '''
    encode = encode or m._encode
    decode = decode or m._decode
    while True:
        item = m.get(key)
        if item is None:
            if default is _MISSING:
                raise KeyError(key)
            new = fn(default)
            value, parts, repr = encode(new, None)
            try:
                m._store('add', key, value, parts, repr)
                return new
            except ShareConflict:
                continue
        new = fn(decode(item))
        value, parts, repr = encode(new, item)
        try:
            m._store('update', key, value, parts, repr, item.token)
            return new
        except (ShareConflict, KeyError):
            continue


class SMFull():
    ''' what an add or put does when a SharedMap is at its size limit '''
    EVICT_WHEN_FULL = 0     # evict the least recently written values
    FAIL_WHEN_FULL = 1      # fail with ShareException, changing nothing

    @staticmethod
    def is_valid(mode):
        return isinstance(mode, int) and SMFull.EVICT_WHEN_FULL <= mode <= SMFull.FAIL_WHEN_FULL


MapItem = namedtuple('MapItem', ['value', 'token', 'type'])
MapItem.__doc__ = ''' value held by a SharedMap key

    value - list of the value's parts, as SharedQueue.remove() returns them;
            None when there was no value (put() of a new key);
            bytes for get_select()
    token - state token, for update() and delete()
    type  - SHType of the value (for a multi-part value, the repr it was
            stored with)
'''

MapAttr = namedtuple('MapAttr', ['type', 'length', 'fields', 'token'])
MapAttr.__doc__ = ''' shape of a SharedMap value, without its data

    type   - SHType of the value
    length - length of the value in bytes
    fields - list of (SHType, length) for each part
    token  - state token
'''


class SharedMap:
    ''' key/value map in POSIX shared memory, using libshr's shared_map

        Keys are str (stored as UTF-8) or bytes-like. A value is either
        bytes-like, stored as one byte object, or anything else that
        SharedQueue.addv() accepts as a single part (int, float, str or an
        (SHType.X, data) tuple), stored as one typed part. The *v methods
        take a list of parts. Values are always copied: a value returned by
        the map never changes after it is returned.

        Every value is stamped with a state token, which changes whenever the
        value is replaced. update() and delete() succeed only if the token
        still matches, which gives an optimistic compare-and-swap.

        Several processes and threads may use one map at once; all operations
        are lock-free.
    '''

    @staticmethod
    def is_valid(name):
        ''' checks that name is an existing map '''
        if name is None or not isinstance(name, str):
            raise ShareException('is_valid', ShareError.text[lib.SH_ERR_ARG])
        return lib.shr_map_is_valid(name.encode(encoding = 'utf-8'))

    def __init__(self, name, max_size=0, when_full=SMFull.EVICT_WHEN_FULL, *,
                 read_only=False):
        ''' open map name if it exists and max_size is 0, otherwise create it
            name - string name of map
            max_size - memory limit in bytes, a multiple of 4096; 0 means no
                       limit
            when_full - SMFull: at the limit, evict the least recently
                        written values to make room (EVICT_WHEN_FULL), or
                        raise ShareException and change nothing
                        (FAIL_WHEN_FULL); set when the map is created
            read_only - open an existing map (never create one) so that
                        calls that change it raise ShareException; advisory,
                        guarding against mistakes rather than other processes
        '''
        if name is None or not isinstance(name, str):
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG], name)
        if not isinstance(max_size, int) or max_size < 0:
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG], max_size)
        if not SMFull.is_valid(when_full):
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG], when_full)
        if read_only and max_size:
            raise ShareException('constructor',
                                 'read_only opens an existing map: no max_size')

        self._local = threading.local()
        name = name.encode(encoding = 'utf-8')
        self.pm = ffi.new("shr_map_s *[1]")
        if read_only:
            status = lib.shr_map_open_mode(self.pm, name, lib.SM_READ_ONLY)
            if status:
                raise ShareException('open', ShareError.text[status])
        elif lib.shr_map_is_valid(name) and max_size == 0:
            status = lib.shr_map_open(self.pm, name)
            if status:
                raise ShareException('open', ShareError.text[status])
        else:
            status = lib.shr_map_create_mode(self.pm, name, max_size,
                                             when_full)
            if status:
                raise ShareException('create', ShareError.text[status])

    @property
    def _recv(self):
        ''' receive buffer for the calling thread '''
        rb = getattr(self._local, 'rb', None)
        if rb is None:
            rb = self._local.rb = _RecvBuffer()
        return rb

    def _handle(self):
        ''' map pointer, raises if map was closed or destroyed '''
        handle = self.pm[0]
        if handle == ffi.NULL:
            raise ShareException('map', 'map is closed')
        return handle

    def _release(self):
        self.pm[0] = ffi.NULL
        rb = getattr(self._local, 'rb', None)
        if rb is not None:
            rb.free()

    @property
    def read_only(self):
        ''' True if this handle was opened with read_only=True '''
        return bool(lib.shr_map_is_read_only(self._handle()))

    @property
    def when_full(self):
        ''' SMFull value: what an add or put does at the size limit '''
        return int(lib.shr_map_when_full(self._handle()))

    def destroy(self):
        ''' remove map from the system '''
        if self.pm[0] == ffi.NULL:
            raise ShareException('destroy', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_map_destroy(self.pm)
        if status:
            raise ShareException('destroy', ShareError.text[status])
        self._release()

    def close(self):
        ''' close map instance, preserves map '''
        if self.pm[0] == ffi.NULL:
            raise ShareException('close', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_map_close(self.pm)
        if status:
            raise ShareException('close', ShareError.text[status])
        self._release()

    @staticmethod
    def _key(op, key):
        if isinstance(key, str):
            key = key.encode(encoding = 'utf-8')
        elif isinstance(key, (bytes, bytearray, memoryview)):
            key = bytes(key)
        else:
            raise ShareException(op, 'incompatible key type', key)
        if not key:
            raise ShareException(op, ShareError.text[lib.SH_ERR_ARG], key)
        return key

    @staticmethod
    def _item(item):
        ''' MapItem from an sm_item_s '''
        if item.vcount == 0:
            return MapItem(None, int(item.token), None)
        return MapItem(_to_list(item), int(item.token), int(item.type))

    _STORE = {
        'add': (lib.shr_map_add, lib.shr_map_addv),
        'put': (lib.shr_map_put, lib.shr_map_putv),
        'update': (lib.shr_map_update, lib.shr_map_updatev),
    }

    def _store(self, op, key, value, parts, repr, token=None):
        ''' add, put or update; parts is True when value is a list of parts '''
        k = self._key(op, key)
        handle = self._handle()
        rb = self._recv
        extra = () if token is None else (token,)
        single, multi = self._STORE[op]
        if not parts and isinstance(value, (bytes, bytearray, memoryview)):
            data = bytes(value)
            item = single(handle, k, len(k), data, len(data), rb.buff, rb.size,
                          *extra)
        else:
            if parts:
                if not isinstance(value, (list, tuple)):
                    raise ShareException(op, 'incompatible data type', value)
                items = value
            else:
                items = [value]
            vcnt = len(items)
            vector = ffi.new('sh_vec_s[]', vcnt)
            buffers = []
            _to_vector(items, vector, vcnt, buffers)
            item = multi(handle, k, len(k), vector, vcnt, repr, rb.buff,
                         rb.size, *extra)
        if item.status == lib.SH_ERR_CONFLICT:
            raise ShareConflict(op, self._item(item))
        if item.status == lib.SH_ERR_NO_MATCH:
            raise KeyError(key)
        if item.status:
            raise ShareException(op, ShareError.text[item.status])
        return item

    def add(self, key, value):
        ''' add key only if it is not in the map, returns the new token
            raises ShareConflict, holding the current value, if it is
        '''
        return int(self._store('add', key, value, False, 0).token)

    def addv(self, key, items, repr=SHType.TUPLE_T):
        ''' add with a list of parts, see add() '''
        return int(self._store('add', key, items, True, repr).token)

    def put(self, key, value):
        ''' add or replace the value of key
            returns MapItem of the value replaced (value None if key was
            new), with the token of the value just stored
        '''
        return self._item(self._store('put', key, value, False, 0))

    def putv(self, key, items, repr=SHType.TUPLE_T):
        ''' put with a list of parts, see put() '''
        return self._item(self._store('put', key, items, True, repr))

    def update(self, key, value, token):
        ''' replace the value of key only if its token still matches
            returns MapItem of the value replaced, with the new token
            raises ShareConflict, holding the current value and token, if
            the token does not match, and KeyError if key is not in the map
        '''
        return self._item(self._store('update', key, value, False, 0, token))

    def updatev(self, key, items, token, repr=SHType.TUPLE_T):
        ''' update with a list of parts, see update() '''
        return self._item(self._store('update', key, items, True, repr, token))

    def _lookup(self, op, item):
        ''' None if the key was not found, raises on other errors '''
        if item.status in (lib.SH_ERR_NO_MATCH, lib.SH_ERR_EMPTY):
            return None
        if item.status == lib.SH_ERR_BOUNDS:
            raise IndexError('field out of range')
        if item.status:
            raise ShareException(op, ShareError.text[item.status])
        return item

    def get(self, key, default=None):
        ''' MapItem holding the value of key, or default if it is absent '''
        k = self._key('get', key)
        rb = self._recv
        item = self._lookup('get', lib.shr_map_get(
            self._handle(), k, len(k), rb.buff, rb.size))
        return default if item is None else self._item(item)

    def get_attr(self, key):
        ''' MapAttr describing the value of key, or None if it is absent '''
        k = self._key('get_attr', key)
        rb = self._recv
        item = self._lookup('get_attr', lib.shr_map_get_attr(
            self._handle(), k, len(k), rb.buff, rb.size))
        if item is None:
            return None
        fields = [(int(item.vector[i].type), int(item.vector[i].len))
                  for i in range(item.vcount)]
        return MapAttr(int(item.type), int(item.vlength), fields,
                       int(item.token))

    def get_select(self, key, field=0, offset=0, length=None):
        ''' raw bytes of part of one field of the value of key
            field - index of the part
            offset - first byte of the part to return
            length - most bytes to return, None for the rest of the part
            returns MapItem with value as bytes and the type of the field, or
            None if key is absent; raises IndexError if there is no such field
        '''
        if not isinstance(field, int) or field < 0:
            raise IndexError('field out of range')
        if not isinstance(offset, int) or offset < 0:
            raise ShareException('get_select', ShareError.text[lib.SH_ERR_ARG],
                                 offset)
        if length is None:
            attr = self.get_attr(key)
            if attr is None:
                return None
            if field >= len(attr.fields):
                raise IndexError('field out of range')
            length = max(attr.fields[field][1] - offset, 0)
        elif not isinstance(length, int) or length < 0:
            raise ShareException('get_select', ShareError.text[lib.SH_ERR_ARG],
                                 length)
        k = self._key('get_select', key)
        rb = self._recv
        item = self._lookup('get_select', lib.shr_map_get_select(
            self._handle(), k, len(k), field, offset, length, rb.buff, rb.size))
        if item is None:
            return None
        data = bytes(ffi.buffer(item.value, item.vlength)) if item.vlength else b''
        return MapItem(data, int(item.token), int(item.type))

    def remove(self, key):
        ''' remove key, returns MapItem of its value or None if absent '''
        k = self._key('remove', key)
        rb = self._recv
        item = self._lookup('remove', lib.shr_map_remove(
            self._handle(), k, len(k), rb.buff, rb.size))
        return None if item is None else self._item(item)

    def delete(self, key, token):
        ''' remove key only if its token still matches
            returns MapItem of the value removed
            raises ShareConflict, holding the current value and token, if
            the token does not match, and KeyError if key is not in the map
        '''
        k = self._key('delete', key)
        rb = self._recv
        item = lib.shr_map_delete(self._handle(), k, len(k), rb.buff, rb.size,
                                  token)
        if item.status == lib.SH_ERR_CONFLICT:
            raise ShareConflict('delete', self._item(item))
        if self._lookup('delete', item) is None:
            raise KeyError(key)
        return self._item(item)

    def count(self):
        ''' number of keys in map '''
        n = lib.shr_map_count(self._handle())
        if n < 0:
            raise ShareException('count', 'count failed')
        return int(n)

    def scan(self, prefix=None, after_token=0, keys_only=False):
        ''' iterator of (key, MapItem) for the entries of the map

            prefix - only keys beginning with this (str or bytes-like)
            after_token - only entries whose token is greater than this
            keys_only - do not copy values: each MapItem has value None, with
                        the token and type of the value

            Keys are returned as bytes, in no useful order. The map is not
            held between entries, so other writers carry on: a key present
            for the whole scan is returned at least once, with a value it had
            during the scan; a key added or removed during the scan may or
            may not be; and a key may be returned more than once if the map
            grows during the scan.
        '''
        if prefix is None:
            prefix = b''
        elif isinstance(prefix, str):
            prefix = prefix.encode(encoding = 'utf-8')
        elif isinstance(prefix, (bytes, bytearray, memoryview)):
            prefix = bytes(prefix)
        else:
            raise ShareException('scan', 'incompatible prefix type', prefix)
        if not isinstance(after_token, int) or after_token < 0:
            raise ShareException('scan', ShareError.text[lib.SH_ERR_ARG],
                                 after_token)
        p = prefix if prefix else ffi.NULL
        flags = lib.SM_SCAN_KEYS_ONLY if keys_only else 0
        cursor = ffi.new('uint64_t *')
        while True:
            rb = self._recv
            item = lib.shr_map_scan(self._handle(), cursor, p, len(prefix),
                                    after_token, flags, rb.buff, rb.size)
            if item.status == lib.SH_ERR_EMPTY:
                return
            if item.status:
                raise ShareException('scan', ShareError.text[item.status])
            key = bytes(ffi.buffer(item.key, item.klength))
            if keys_only:
                yield key, MapItem(None, int(item.token), int(item.type))
            else:
                yield key, self._item(item)

    # change notification

    def changes(self):
        ''' count of changes made to the map: every add, put, update, delete,
            remove and eviction, and every wake(); it wraps, so compare it
            only for equality
        '''
        return int(lib.shr_map_changes(self._handle()))

    def mark(self):
        ''' a token below every entry not yet published: a scan with
            after_token set to a mark taken before the previous scan misses
            no add or replace (see watch())
        '''
        return int(lib.shr_map_mark(self._handle()))

    def wait(self, seen, timeout=None, stop=None):
        ''' wait until changes() differs from seen
            timeout - seconds to wait at most, None for no limit
            stop - an object with is_set(), such as a threading.Event or
                   multiprocessing.Event, that ends the wait when set
            returns True if the count changed, False on timeout or stop
        '''
        if timeout is not None and timeout < 0:
            raise ShareException('wait', ShareError.text[lib.SH_ERR_ARG],
                                 timeout)
        deadline = None if timeout is None else _monotonic() + timeout
        while True:
            if stop is not None and stop.is_set():
                return False
            wait = _POLL_INTERVAL
            if deadline is not None:
                wait = min(wait, max(deadline - _monotonic(), 0))
            # libshr's wait is not ended by signals, so wait in short slices
            status = lib.shr_map_wait(self._handle(), seen, _timespec(wait))
            if status == lib.SH_OK:
                return True
            if status != lib.SH_ERR_EMPTY:
                raise ShareException('wait', ShareError.text[status])
            if deadline is not None and _monotonic() >= deadline:
                return False

    def wake(self):
        ''' count a change without making one, so every wait() and watch()
            on the map, in any process, returns at once
        '''
        status = lib.shr_map_wake(self._handle())
        if status:
            raise ShareException('wake', ShareError.text[status])

    def watch(self, prefix=None, after_token=None, timeout=None, stop=None,
              keys_only=False):
        ''' iterator of (key, MapItem) for each entry added or replaced, as
            scan() returns them, waiting for more when there are none

            prefix - only keys beginning with this
            after_token - None to start from now; 0 to return every entry
                          present first; or a token to resume after
            timeout - seconds with no change after which the iterator ends,
                      None to wait without limit
            stop - an object with is_set(), such as a threading.Event, that
                   ends the iterator when set; set it and call wake() to end
                   it at once instead of within 0.1 s
            keys_only - do not copy values, as for scan()

            No add or replace is missed, but a key may be returned more than
            once, and a key changed twice between looks is returned once with
            its latest value; compare tokens to tell. Removals are not
            reported (they wake the watch, but there is nothing to return).
        '''
        last = self.mark() if after_token is None else after_token
        while True:
            seen = self.changes()
            mark = self.mark()
            for key, item in self.scan(prefix, last, keys_only):
                yield key, item
            last = mark
            if not self.wait(seen, timeout, stop):
                return
            if stop is not None and stop.is_set():
                return

    @staticmethod
    def _key_out(key):
        ''' a scanned key as str if it is valid UTF-8, otherwise bytes '''
        try:
            return key.decode('utf-8')
        except UnicodeDecodeError:
            return key

    def _unique(self, prefix, keys_only):
        ''' scan() without repeated keys, with keys as keys() returns them '''
        seen = set()
        for key, item in self.scan(prefix, keys_only=keys_only):
            if key not in seen:
                seen.add(key)
                yield self._key_out(key), item

    def keys(self, prefix=None):
        ''' iterator of the keys of the map (beginning with prefix, if given)

            A key is returned as str if it is valid UTF-8, otherwise as bytes;
            either form looks up the same entry. Each key is returned once,
            in no useful order. Keys added or removed while iterating may or
            may not be returned; see scan().
        '''
        for key, _ in self._unique(prefix, True):
            yield key

    def items(self, prefix=None):
        ''' iterator of (key, value) pairs, with keys as keys() returns them
            and values as m[key] returns them
        '''
        for key, item in self._unique(prefix, False):
            yield key, self._decode(item)

    def values(self, prefix=None):
        ''' iterator of the values of the map, as m[key] returns them '''
        for _, value in self.items(prefix):
            yield value

    # conveniences built on the operations above

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.pm[0] != ffi.NULL:
            self.close()

    def _encode(self, value, item):
        ''' (value, parts, repr) for _store; a list is stored as parts,
            keeping the repr of the multi-part value it replaces
        '''
        if isinstance(value, list):
            repr = SHType.TUPLE_T
            if item is not None and item.value and len(item.value) > 1:
                repr = item.type
            return value, True, repr
        return value, False, 0

    @staticmethod
    def _decode(item):
        return _plain(item.value)

    def get_value(self, key, default=None):
        ''' value of key as m[key] returns it, or default if absent '''
        item = self.get(key)
        return default if item is None else self._decode(item)

    def pop(self, key, default=_MISSING):
        ''' remove key and return its value, or default if absent
            raises KeyError if key is absent and no default is given
        '''
        item = self.remove(key)
        if item is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        return self._decode(item)

    def setdefault(self, key, default):
        ''' value of key, first adding default if key is absent (atomic) '''
        while True:
            try:
                value, parts, repr = self._encode(default, None)
                self._store('add', key, value, parts, repr)
                return default
            except ShareConflict as exc:
                if exc.current.value is not None:
                    return self._decode(exc.current)

    def put_many(self, other=(), **kwargs):
        ''' put every key/value pair of a mapping or iterable of pairs, and of
            kwargs, like dict.update() (each put is atomic, the whole is not)
        '''
        pairs = other.items() if hasattr(other, 'items') else other
        for key, value in pairs:
            self[key] = value
        for key, value in kwargs.items():
            self[key] = value

    def modify(self, key, fn, default=_MISSING):
        ''' atomically replace the value of key with fn(value), returns it

            fn may be called more than once: if another writer changes the
            value between the read and the write, the write is retried with
            the new value. If key is absent, fn(default) is added; with no
            default, KeyError is raised.
        '''
        return _modify(self, key, fn, default)

    def incr(self, key, n=1, default=0):
        ''' atomically add n to the number at key, returns the new value '''
        return self.modify(key, lambda value: value + n, default)

    def append(self, key, part):
        ''' atomically add part to the end of the value of key, which becomes
            a multi-part value; an absent key gets a value of just part
        '''
        def add_part(value):
            return (value if isinstance(value, list) else [value]) + [part]
        return self.modify(key, add_part, [])

    # dict-style access: a single-part value is returned as the part itself

    def __len__(self):
        return self.count()

    def __iter__(self):
        return self.keys()

    def __contains__(self, key):
        return self.get_attr(key) is not None

    def __getitem__(self, key):
        item = self.get(key)
        if item is None:
            raise KeyError(key)
        return item.value[0] if len(item.value) == 1 else item.value

    def __setitem__(self, key, value):
        self.put(key, value)

    def __delitem__(self, key):
        if self.remove(key) is None:
            raise KeyError(key)


class ObjectMap:
    ''' map of keys to any picklable Python objects, backed by SharedMap

        Keys are str or bytes-like, as for SharedMap. Values are pickled with
        ForkingPickler and stored as byte objects, so a map written by one
        process can be read by any other that can unpickle its values. As
        with multiprocessing.Queue, only share a map with processes you trust:
        unpickling can run arbitrary code.

        ObjectMap(max_size) creates a private map, owned like a pyshr.Queue:
        the owner destroys it when its ObjectMap is garbage collected or the
        owner exits, and the multiprocessing resource tracker removes it if
        the owner dies. Other processes get it by inheriting it (fork) or as
        a pickled argument (spawn, forkserver), which reopens it by name.

        ObjectMap(max_size, name=name) opens or creates a named map instead,
        which outlives every process until destroy() is called.
        ObjectMap(name=name, read_only=True) opens an existing named map so
        that changing it raises ShareException (see SharedMap).

        keys(), items(), values() and iteration work as for SharedMap: other
        writers carry on while iterating, each key is returned once, and keys
        come back as str if they are valid UTF-8, otherwise as bytes.
    '''

    def __init__(self, max_size=0, *, name=None, read_only=False,
                 when_full=SMFull.EVICT_WHEN_FULL):
        ''' max_size - memory limit in bytes (a multiple of 4096), 0 for none
            name - open or create this named map instead of a private one
            read_only - open the existing named map name read-only
            when_full - SMFull: at the limit, evict least recently written
                        values, or raise ShareException; set when the map is
                        created, as for SharedMap
        '''
        if name is None:
            if read_only:
                raise ShareException('ObjectMap', 'read_only needs a name')
            name = 'pyshr_map_%d_%s' % (os.getpid(), uuid.uuid4().hex)
            sm = SharedMap(name, max_size, when_full)
            resource_tracker.register('/' + name, 'shared_memory')
            owner = True
        else:
            sm = SharedMap(name, max_size, when_full, read_only=read_only)
            owner = False
        self._setup(sm, name, max_size, owner, read_only)

    def _setup(self, sm, name, max_size, owner, read_only=False):
        self._sm = sm
        self._name = name
        self._max_size = max_size
        self._read_only = read_only
        self._closed = False
        self._owner = owner
        self._finalizer = weakref.finalize(
            self, ObjectMap._finalize, sm, name, os.getpid() if owner else None)

    @staticmethod
    def _finalize(sm, name, owner_pid):
        # forked children inherit the finalizer, so only the owning
        # process destroys the map; everyone else just detaches
        try:
            if owner_pid == os.getpid():
                if sm.pm[0] != ffi.NULL:
                    sm.destroy()
                resource_tracker.unregister('/' + name, 'shared_memory')
            elif sm.pm[0] != ffi.NULL:
                sm.close()
        except ShareException:
            pass

    def __getstate__(self):
        return (self._name, self._max_size, self._read_only)

    def __setstate__(self, state):
        name, max_size, read_only = state
        if not SharedMap.is_valid(name):
            raise ShareException('ObjectMap', 'map no longer exists', name)
        self._setup(SharedMap(name, read_only=read_only), name, max_size,
                    owner=False, read_only=read_only)

    def __repr__(self):
        return '<pyshr.ObjectMap %s>' % self._name

    @property
    def name(self):
        ''' name of the underlying libshr map '''
        return self._name

    @property
    def read_only(self):
        ''' True if this map was opened with read_only=True '''
        return self._read_only

    @property
    def when_full(self):
        ''' SMFull value: what an add or put does at the size limit '''
        return self._map().when_full

    def _map(self):
        if self._closed:
            raise ValueError('ObjectMap %r is closed' % self)
        return self._sm

    @staticmethod
    def _encode(value, item):
        return bytes(ForkingPickler.dumps(value)), False, 0

    @staticmethod
    def _decode(item):
        if len(item.value) != 1 or not isinstance(item.value[0], bytes):
            raise ShareException('ObjectMap', 'value was not stored by ObjectMap')
        return ForkingPickler.loads(item.value[0])

    def __getitem__(self, key):
        item = self._map().get(key)
        if item is None:
            raise KeyError(key)
        return self._decode(item)

    def __setitem__(self, key, value):
        self._map().put(key, self._encode(value, None)[0])

    def __delitem__(self, key):
        if self._map().remove(key) is None:
            raise KeyError(key)

    def __contains__(self, key):
        return key in self._map()

    def __len__(self):
        return len(self._map())

    def _unique(self, prefix, keys_only):
        # checks for close before each entry, since the owner's close()
        # leaves the underlying map open
        for key, item in self._map()._unique(prefix, keys_only):
            self._map()
            yield key, item

    def keys(self, prefix=None):
        ''' iterator of the keys (beginning with prefix, if given), each once,
            as SharedMap.keys() returns them
        '''
        for key, _ in self._unique(prefix, True):
            yield key

    def items(self, prefix=None):
        ''' iterator of (key, value) pairs, keys as keys() returns them '''
        for key, item in self._unique(prefix, False):
            yield key, self._decode(item)

    def values(self, prefix=None):
        ''' iterator of the values '''
        for _, value in self.items(prefix):
            yield value

    def watch(self, prefix=None, after_token=None, timeout=None, stop=None):
        ''' iterator of (key, value) for each entry added or replaced,
            waiting for more when there are none, as SharedMap.watch() but
            with keys as keys() returns them and values unpickled

            after_token - None to start from now, 0 to return every entry
                          present first
            timeout - seconds with no change after which the iterator ends
            stop - an object with is_set() that ends the iterator when set;
                   call wake() as well to end it at once

            A key may be returned more than once, and removals are not
            reported. Closing the map from another thread ends the
            iterator with ValueError.
        '''
        sm = self._map()
        # the owner's close() leaves the underlying map open, so a close
        # must end the wait as a stop does
        ended = _Stop(lambda: self._closed or
                      (stop is not None and stop.is_set()))
        for key, item in sm.watch(prefix, after_token, timeout, ended):
            self._map()
            yield SharedMap._key_out(key), self._decode(item)
        self._map()

    def wake(self):
        ''' make every watch() and wait() on the map, in any process, return
            at once, as SharedMap.wake()
        '''
        self._map().wake()

    def __iter__(self):
        return self.keys()

    def get(self, key, default=None):
        ''' value of key, or default if absent '''
        item = self._map().get(key)
        return default if item is None else self._decode(item)

    def pop(self, key, default=_MISSING):
        ''' remove key and return its value, or default if absent
            raises KeyError if key is absent and no default is given
        '''
        item = self._map().remove(key)
        if item is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        return self._decode(item)

    def setdefault(self, key, default=None):
        ''' value of key, first adding default if key is absent (atomic) '''
        try:
            self._map().add(key, self._encode(default, None)[0])
            return default
        except ShareConflict as exc:
            return self._decode(exc.current)

    def update(self, other=(), **kwargs):
        ''' like dict.update(); each put is atomic, the whole is not '''
        pairs = other.items() if hasattr(other, 'items') else other
        for key, value in pairs:
            self[key] = value
        for key, value in kwargs.items():
            self[key] = value

    def modify(self, key, fn, default=_MISSING):
        ''' atomically replace the value of key with fn(value), returns it

            fn may be called more than once: if another writer changes the
            value between the read and the write, the write is retried with
            the new value. If key is absent, fn(default) is added; with no
            default, KeyError is raised.
        '''
        return _modify(self._map(), key, fn, default, self._encode, self._decode)

    def incr(self, key, n=1, default=0):
        ''' atomically add n to the value of key, returns the new value '''
        return self.modify(key, lambda value: value + n, default)

    def append(self, key, item):
        ''' atomically append item to the list at key, returns the new list;
            an absent key gets [item]
        '''
        return self.modify(key, lambda value: list(value) + [item], [])

    def close(self):
        ''' no more use from this process; a non-owner detaches now, the
            owner keeps the map alive for others until it is collected
        '''
        if self._closed:
            return
        self._closed = True
        if not self._owner:
            self._finalizer()

    def destroy(self):
        ''' remove the map from the system now, from any process '''
        sm = self._map()
        sm.destroy()            # if refused (read-only), the map stays open
        self._closed = True
        if self._owner:
            resource_tracker.unregister('/' + self._name, 'shared_memory')
        self._finalizer.detach()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class SLFull():
    ''' what an add or put does when a SharedSkiplist is at its size limit '''
    FAIL_WHEN_FULL = 0      # fail with ShareException
    EVICT_LOW = 1           # evict the smallest key
    EVICT_HIGH = 2          # evict the largest key

    @staticmethod
    def is_valid(mode):
        return isinstance(mode, int) and SLFull.FAIL_WHEN_FULL <= mode <= SLFull.EVICT_HIGH


SkipItem = namedtuple('SkipItem', ['key', 'value', 'token'])
SkipItem.__doc__ = ''' an entry of a SharedSkiplist

    key   - the key as bytes
    value - the value as bytes; None when only keys were asked for
    token - state token of the value: a later put gives a different one
'''


class SharedSkiplist:
    ''' ordered key/value map in POSIX shared memory, using libshr's
        shared_skiplist; also usable as a priority queue (pop_low, pop_high)

        Keys are str (stored as UTF-8) or bytes-like, ordered as their bytes
        compare, a shorter key before a longer one that starts with it.
        Integer keys order numerically when stored big-endian, for example
        n.to_bytes(8, 'big'). Keys always come back as bytes (unlike
        SharedMap.keys(), which decodes UTF-8), so one walk never mixes str
        and bytes. Values are bytes-like and come back as bytes.

        Several processes and threads may use one skiplist at once; all
        operations are lock-free. Iteration holds nothing between keys: a
        key present for the whole walk is returned, in order, with a value
        it had during the walk; a key added or removed meanwhile may or may
        not be.
    '''

    @staticmethod
    def is_valid(name):
        ''' checks that name is an existing skiplist '''
        if name is None or not isinstance(name, str):
            raise ShareException('is_valid', ShareError.text[lib.SH_ERR_ARG])
        return lib.shr_sl_is_valid(name.encode(encoding = 'utf-8'))

    def __init__(self, name, max_size=0, when_full=SLFull.FAIL_WHEN_FULL, *,
                 read_only=False):
        ''' open skiplist name if it exists and max_size is 0, otherwise
            create it
            name - string name of skiplist
            max_size - memory limit in bytes, a multiple of 4096; 0 means no
                       limit
            when_full - SLFull: at the limit, fail, or evict the smallest or
                        largest key (an add or put of a key that would itself
                        be evicted first raises ShareException)
            read_only - open an existing skiplist (never create one) so that
                        calls that change it raise ShareException; advisory,
                        guarding against mistakes rather than other processes
        '''
        if name is None or not isinstance(name, str):
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG], name)
        if not isinstance(max_size, int) or max_size < 0:
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG], max_size)
        if not SLFull.is_valid(when_full):
            raise ShareException('constructor',
                                 ShareError.text[lib.SH_ERR_ARG], when_full)
        if read_only and max_size:
            raise ShareException('constructor',
                                 'read_only opens an existing skiplist: no max_size')

        self._local = threading.local()
        name = name.encode(encoding = 'utf-8')
        self.psl = ffi.new("shr_sl_s *[1]")
        if read_only:
            status = lib.shr_sl_open_mode(self.psl, name, lib.SL_READ_ONLY)
            op = 'open'
        elif lib.shr_sl_is_valid(name) and max_size == 0:
            status = lib.shr_sl_open(self.psl, name)
            op = 'open'
        else:
            status = lib.shr_sl_create(self.psl, name, max_size, when_full)
            op = 'create'
        if status:
            raise ShareException(op, ShareError.text[status])

    @property
    def _recv(self):
        ''' receive buffer for the calling thread '''
        rb = getattr(self._local, 'rb', None)
        if rb is None:
            rb = self._local.rb = _RecvBuffer()
        return rb

    def _handle(self):
        ''' skiplist pointer, raises if it was closed or destroyed '''
        handle = self.psl[0]
        if handle == ffi.NULL:
            raise ShareException('skiplist', 'skiplist is closed')
        return handle

    def _release(self):
        self.psl[0] = ffi.NULL
        rb = getattr(self._local, 'rb', None)
        if rb is not None:
            rb.free()

    @property
    def read_only(self):
        ''' True if this handle was opened with read_only=True '''
        return bool(lib.shr_sl_is_read_only(self._handle()))

    @property
    def when_full(self):
        ''' SLFull value: what an add or put does at the size limit '''
        return int(lib.shr_sl_when_full(self._handle()))

    def destroy(self):
        ''' remove skiplist from the system '''
        if self.psl[0] == ffi.NULL:
            raise ShareException('destroy', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_sl_destroy(self.psl)
        if status:
            raise ShareException('destroy', ShareError.text[status])
        self._release()

    def close(self):
        ''' close skiplist instance, preserves skiplist '''
        if self.psl[0] == ffi.NULL:
            raise ShareException('close', ShareError.text[lib.SH_ERR_ARG])
        status = lib.shr_sl_close(self.psl)
        if status:
            raise ShareException('close', ShareError.text[status])
        self._release()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.psl[0] != ffi.NULL:
            self.close()

    @staticmethod
    def _value(op, value):
        if not isinstance(value, (bytes, bytearray, memoryview)):
            raise ShareException(op, 'incompatible data type', value)
        value = bytes(value)
        if not value:
            raise ShareException(op, ShareError.text[lib.SH_ERR_ARG], value)
        return value

    @staticmethod
    def _check(op, status):
        if status == lib.SH_ERR_LIMIT:
            raise ShareException(op, 'skiplist is full and the key would be '
                                 'evicted before any present')
        if status:
            raise ShareException(op, ShareError.text[status])

    @staticmethod
    def _skip_item(item, key=None):
        ''' SkipItem from an sl_item_s; key is used if the item has none '''
        if item.key != ffi.NULL:
            key = bytes(ffi.buffer(item.key, item.klength))
        value = None
        if item.value != ffi.NULL:
            value = bytes(ffi.buffer(item.value, item.vlength))
        return SkipItem(key, value, int(item.token))

    def add(self, key, value):
        ''' add key only if it is not present
            raises ShareConflict (with current None) if it is
        '''
        k = SharedMap._key('add', key)
        v = self._value('add', value)
        status = lib.shr_sl_add(self._handle(), k, len(k), v, len(v))
        if status == lib.SH_ERR_CONFLICT:
            raise ShareConflict('add', None)
        self._check('add', status)

    def put(self, key, value):
        ''' add or replace the value of key
            returns SkipItem of the value replaced, or None if key was new
        '''
        k = SharedMap._key('put', key)
        v = self._value('put', value)
        rb = self._recv
        item = lib.shr_sl_put(self._handle(), k, len(k), v, len(v),
                              rb.buff, rb.size)
        self._check('put', item.status)
        return None if item.value == ffi.NULL else self._skip_item(item, k)

    def _lookup(self, op, item, key=None):
        ''' SkipItem, or None for no match or no next key '''
        if item.status in (lib.SH_ERR_NO_MATCH, lib.SH_ERR_EMPTY):
            return None
        self._check(op, item.status)
        return self._skip_item(item, key)

    def get(self, key, default=None):
        ''' SkipItem holding the value of key, or default if it is absent '''
        k = SharedMap._key('get', key)
        rb = self._recv
        item = self._lookup('get', lib.shr_sl_get(
            self._handle(), k, len(k), rb.buff, rb.size), k)
        return default if item is None else item

    def remove(self, key):
        ''' remove key, returns SkipItem of its value or None if absent '''
        k = SharedMap._key('remove', key)
        rb = self._recv
        return self._lookup('remove', lib.shr_sl_remove(
            self._handle(), k, len(k), rb.buff, rb.size), k)

    def next(self, key=None, inclusive=False, keys_only=False):
        ''' SkipItem of the first key after key (the first key of all if key
            is None), or None if there is none
            inclusive - return key itself if it is present
            keys_only - do not copy the value: SkipItem.value is None
        '''
        if key is None:
            k, klen = ffi.NULL, 0
        else:
            k = SharedMap._key('next', key)
            klen = len(k)
        flags = ((lib.SL_INCLUSIVE if inclusive else 0) |
                 (lib.SL_KEYS_ONLY if keys_only else 0))
        rb = self._recv
        return self._lookup('next', lib.shr_sl_next(
            self._handle(), k, klen, flags, rb.buff, rb.size))

    def _pop(self, end):
        rb = self._recv
        return self._lookup('pop', lib.shr_sl_pop(
            self._handle(), end, rb.buff, rb.size))

    def pop_low(self):
        ''' remove and return the SkipItem of the smallest key, or None if
            the skiplist is empty
        '''
        return self._pop(lib.SL_LOW)

    def pop_high(self):
        ''' remove and return the SkipItem of the largest key, or None if
            the skiplist is empty
        '''
        return self._pop(lib.SL_HIGH)

    def count(self):
        ''' number of keys in skiplist '''
        n = lib.shr_sl_count(self._handle())
        if n < 0:
            raise ShareException('count', 'count failed')
        return int(n)

    # ordered iteration, start included and stop excluded as for range()

    def walk(self, start=None, stop=None, keys_only=False):
        ''' iterator of SkipItem in increasing key order, from start
            (included) to stop (excluded); None means from the first key or
            to the end
        '''
        stop = None if stop is None else SharedMap._key('walk', stop)
        item = self.next(start, inclusive=True, keys_only=keys_only)
        while item is not None:
            if stop is not None and item.key >= stop:
                return
            yield item
            item = self.next(item.key, keys_only=keys_only)

    def keys(self, start=None, stop=None):
        ''' iterator of keys, as bytes, in order from start (included) to
            stop (excluded)
        '''
        for item in self.walk(start, stop, keys_only=True):
            yield item.key

    def items(self, start=None, stop=None):
        ''' iterator of (key, value) pairs of bytes in key order '''
        for item in self.walk(start, stop):
            yield item.key, item.value

    def values(self, start=None, stop=None):
        ''' iterator of values in key order '''
        for item in self.walk(start, stop):
            yield item.value

    # dict-style access

    def __len__(self):
        return self.count()

    def __iter__(self):
        return self.keys()

    def __contains__(self, key):
        k = SharedMap._key('contains', key)
        item = self.next(k, inclusive=True, keys_only=True)
        return item is not None and item.key == k

    def __getitem__(self, key):
        item = self.get(key)
        if item is None:
            raise KeyError(key)
        return item.value

    def __setitem__(self, key, value):
        self.put(key, value)

    def __delitem__(self, key):
        if self.remove(key) is None:
            raise KeyError(key)

    def pop(self, key, default=_MISSING):
        ''' remove key and return its value, or default if absent
            raises KeyError if key is absent and no default is given
        '''
        item = self.remove(key)
        if item is None:
            if default is _MISSING:
                raise KeyError(key)
            return default
        return item.value


# longest single blocking call into libshr, so that signals such as
# KeyboardInterrupt are handled promptly while put/get are blocked
_POLL_INTERVAL = 0.1


class Queue:
    ''' drop-in replacement for multiprocessing.Queue backed by libshr

        Objects are pickled and stored in a POSIX shared memory queue.
        Unlike multiprocessing.Queue there is no feeder thread: put() has
        written the item to shared memory by the time it returns.

        The process that creates the queue owns it: the queue is removed
        from the system when the owner's Queue object is garbage collected
        or the owner exits. The multiprocessing resource tracker removes it
        if the owner dies without cleaning up. Other processes receive the
        queue by inheriting it (fork) or as a pickled argument (spawn,
        forkserver), which reopens it by name.
    '''

    def __init__(self, maxsize=0, *, ctx=None):
        ''' maxsize - most items the queue holds, <= 0 means system max
            ctx - accepted for multiprocessing compatibility, ignored
        '''
        if not isinstance(maxsize, int):
            raise TypeError('maxsize must be an int')
        maxsize = max(maxsize, 0)
        name = 'pyshr_%d_%s' % (os.getpid(), uuid.uuid4().hex)
        sq = SharedQueue(name, SQMode.READWRITE, maxsize)
        resource_tracker.register('/' + name, 'shared_memory')
        self._setup(sq, name, maxsize, owner=True)

    def _setup(self, sq, name, maxsize, owner):
        self._sq = sq
        self._name = name
        self._maxsize = maxsize
        self._closed = False
        self._owner = owner
        self._finalizer = weakref.finalize(
            self, Queue._finalize, sq, name, os.getpid() if owner else None)

    @staticmethod
    def _finalize(sq, name, owner_pid):
        # forked children inherit the finalizer, so only the owning
        # process destroys the queue; everyone else just detaches
        try:
            if owner_pid == os.getpid():
                if sq.pq[0] != ffi.NULL:
                    sq.destroy()
                resource_tracker.unregister('/' + name, 'shared_memory')
            elif sq.pq[0] != ffi.NULL:
                sq.close()
        except ShareException:
            pass

    def __getstate__(self):
        return (self._name, self._maxsize)

    def __setstate__(self, state):
        name, maxsize = state
        if not SharedQueue.is_valid(name):
            raise ShareException('Queue', 'queue no longer exists', name)
        self._setup(SharedQueue(name, SQMode.READWRITE), name, maxsize,
                    owner=False)

    def __repr__(self):
        return '<pyshr.Queue %s>' % self._name

    @property
    def name(self):
        ''' name of the underlying libshr queue '''
        return self._name

    def _check_closed(self):
        if self._closed:
            raise ValueError('Queue %r is closed' % self)

    @staticmethod
    def _call(nowait, timed, block, timeout, busy):
        ''' run nowait() or, when blocking, timed(timespec) in short slices
            until busy(result) is false or the timeout expires
        '''
        if not block:
            return nowait()
        if timeout is not None:
            if timeout < 0:
                raise ValueError("'timeout' must be a non-negative number")
            deadline = _monotonic() + timeout
        while True:
            if timeout is None:
                wait = _POLL_INTERVAL
            else:
                wait = min(_POLL_INTERVAL, max(0.0, deadline - _monotonic()))
            result = timed(_timespec(wait))
            if not busy(result):
                return result
            if timeout is not None and _monotonic() >= deadline:
                return result

    def put(self, obj, block=True, timeout=None):
        ''' put obj on queue, raises queue.Full if no room becomes available
        '''
        self._check_closed()
        data = bytes(ForkingPickler.dumps(obj))
        handle = self._sq._handle()
        status = self._call(
            lambda: lib.shr_q_add(handle, data, len(data)),
            lambda ts: lib.shr_q_add_timedwait(handle, data, len(data), ts),
            block, timeout, lambda status: status == lib.SH_ERR_LIMIT)
        if status == lib.SH_ERR_LIMIT:
            raise _queue.Full
        if status:
            raise ShareException('put', ShareError.text[status])

    def get(self, block=True, timeout=None):
        ''' remove and return an object, raises queue.Empty if none arrives
        '''
        self._check_closed()
        handle = self._sq._handle()
        rb = self._sq._recv
        item = self._call(
            lambda: lib.shr_q_remove(handle, rb.buff, rb.size),
            lambda ts: lib.shr_q_remove_timedwait(handle, rb.buff, rb.size, ts),
            block, timeout, lambda item: item.status == lib.SH_ERR_EMPTY)
        if item.status == lib.SH_ERR_EMPTY:
            raise _queue.Empty
        if item.status:
            raise ShareException('get', ShareError.text[item.status])
        payload = self._sq._to_list(item)
        if len(payload) != 1 or not isinstance(payload[0], bytes):
            raise ShareException('get', 'item was not added by pyshr.Queue')
        return ForkingPickler.loads(payload[0])

    def put_nowait(self, obj):
        return self.put(obj, False)

    def get_nowait(self):
        return self.get(False)

    def qsize(self):
        ''' approximate number of items on queue '''
        self._check_closed()
        return self._sq.count()

    def empty(self):
        return self.qsize() == 0

    def full(self):
        return self._maxsize > 0 and self.qsize() >= self._maxsize

    def close(self):
        ''' no more puts or gets from this process; a non-owner detaches now,
            the owner keeps the queue alive for others until it is collected
        '''
        if self._closed:
            return
        self._closed = True
        if not self._owner:
            self._finalizer()

    def join_thread(self):
        ''' no-op: there is no feeder thread to join '''

    def cancel_join_thread(self):
        ''' no-op: there is no feeder thread to join '''


class SimpleQueue(Queue):
    ''' drop-in replacement for multiprocessing.SimpleQueue '''

    def __init__(self, *, ctx=None):
        super().__init__(0)

    def put(self, obj):
        super().put(obj)

    def get(self):
        return super().get()


if __name__ == '__main__':
    #import pdb;pdb.set_trace()
    try:
        if not SharedQueue.is_valid('testq'):
            print("queue doesn't exist")
        q = SharedQueue('testq', SQMode.READWRITE)
        print("queue count ", q.count())
        #import pdb; pdb.set_trace()
        q.addv([(SHType.INTEGER_T, 4), (SHType.JSON_T, u'{"test":"value"}'), (SHType.XML_T, '<doc/>')])
        q.addv(((SHType.INTEGER_T, 4), (SHType.JSON_T, u'{"test":"value"}'), (SHType.XML_T, '<doc/>')))
        q.addv_wait([(SHType.INTEGER_T, 4), (SHType.JSON_T, u'{"test":"value"}'), (SHType.XML_T, '<doc/>')])
        q.addv_timedwait([(SHType.INTEGER_T, 4), (SHType.JSON_T, u'{"test":"value"}'), (SHType.XML_T, '<doc/>')], 0.01)
        q.add_wait("add wait test data")
        q.add_timedwait("add timedwait test data", 0.01)
        print("queue count ", q.count())
        item = q.remove()
        print(item)
        item = q.remove_wait()
        print(item)
        item = q.remove_timedwait(0.01)
        print(item)
        print("queue count ", q.count())
        q.destroy()
    except ShareException as exc:
        print('queue ops failed:  ', exc)
