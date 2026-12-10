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
from multiprocessing import resource_tracker
from multiprocessing.reduction import ForkingPickler
from time import monotonic as _monotonic

from __about__ import (__author__, __email__, __libshr_version__, __license__,
                       __summary__, __title__, __uri__, __version__)
from _pyshr import ffi, lib

__all__ = [
    "__title__", "__summary__", "__uri__", "__version__", "__author__",
    "__email__", "__license__", "__libshr_version__", 'ShareException',
    'SQMode', 'SQEvent', 'SharedQueue', 'Queue', 'SimpleQueue'
]



class ShareException(Exception):
    pass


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
        "no match found for key"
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
    SH_ERR_MAX = 14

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
    VECTOR_T = 0            # vector of multiple types
    STRM_T = 1              # unspecified byte stream
    INTEGER_T = 2           # integer data type determined by length
    FLOAT_T = 3             # floating point type determined by length
    ASCII_T = 4             # ascii string (char values 0-127)
    UTF8_T = 5              # utf-8 string
    UTF16_T = 6             # utf-16 string
    JSON_T = 7              # json string
    XML_T = 8               # xml string
    STRUCT_T = 9            # binary struct

    @staticmethod
    def is_valid(sqtype):
        if sqtype is None:
            return False
        if not isinstance(sqtype, int):
            return False
        if sqtype >= SHType.VECTOR_T and sqtype <= SHType.STRUCT_T:
            return True
        return False


def _timespec(seconds):
    ''' convert float seconds to a new struct timespec '''
    ts = ffi.new('struct timespec *')
    ts.tv_sec = math.trunc(seconds)
    ts.tv_nsec = int(math.modf(seconds)[0] * 1000000000)
    return ts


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
        for i in range(vcnt):
            d_type = type(items[i])
            data = items[i]
            if d_type == tuple:
                d_type = items[i][0]
                if not SHType.is_valid(d_type) or len(items[i]) != 2:
                    raise ShareException('__to_vector',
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
            elif d_type == bytes or d_type == SHType.STRM_T:
                vector[i].type = lib.SH_STRM_T
                vector[i].len = len(data)
                buffers.append(ffi.new('char[]', data))
                vector[i].base = buffers[i]
            elif '__len__' in dir(data):
                vector[i].type = lib.SH_STRM_T
                vector[i].len = len(data)
                buffers.append(ffi.new('char[]', data))
                vector[i].base = buffers[i]
            else:
                raise ShareException('__to_vector', ShareError.text[lib.SH_ERR_ARG],
                                     data)

    def addv(self, items):
        ''' add list to queue
        '''
        if not isinstance(items, (list, tuple)):
            raise ShareException('add', 'incompatible data type', items)
        vcnt = len(items)
        vector = ffi.new('sq_vec_s[]', vcnt)
        buffers = []
        self.__to_vector(items, vector, vcnt, buffers)
        status = lib.shr_q_addv(self._handle(), vector, vcnt)
        if status:
            raise ShareException('add', ShareError.text[status])

    def addv_wait(self, items):
        ''' add arbitrary data to queue, block if full
        '''
        if not isinstance(items, (list, tuple)):
            raise ShareException('add', 'incompatible data type', items)
        vcnt = len(items)
        vector = ffi.new('sq_vec_s[]', vcnt)
        buffers = []
        self.__to_vector(items, vector, vcnt, buffers)
        status = lib.shr_q_addv_wait(self._handle(), vector, vcnt)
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
        vector = ffi.new('sq_vec_s[]', vcnt)
        buffers = []
        self.__to_vector(items, vector, vcnt, buffers)
        status = lib.shr_q_addv_timedwait(self._handle(), vector, vcnt, ts)
        if status:
            raise ShareException('add_timedwait', ShareError.text[status])

    def _to_list(self, item):
        #import pdb; pdb.set_trace()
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
            elif d_type == lib.SH_STRM_T:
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
