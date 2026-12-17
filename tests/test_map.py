"""
Tests for SharedMap, the wrapper for libshr's shared_map.

Needs a libshr that includes shared_map (the future branch). Run from the
repository root after building the extension, e.g.
    PYTHONPATH=.:build/lib.linux-x86_64-cpython-312 python3 -m unittest discover tests
"""
import gc
import multiprocessing as mp
import os
import pickle
import signal
import subprocess
import sys
import threading
import time
import unittest
import uuid

from pyshr import (MapAttr, MapItem, ObjectMap, SharedMap, SharedQueue, SMFull,
                   ShareConflict, ShareException, SHType, SQMode)


def shm_exists(name):
    return os.path.exists('/dev/shm/' + name)


def _child_puts(name, start, count):
    m = SharedMap(name)
    for i in range(start, start + count):
        m.put('k%d' % i, i)
    m.close()


class SharedMapTest(unittest.TestCase):

    def setUp(self):
        self.name = 'pyshr_test_map_%s' % uuid.uuid4().hex
        self.m = SharedMap(self.name)

    def tearDown(self):
        if SharedMap.is_valid(self.name):
            try:
                self.m.destroy()
            except ShareException:
                SharedMap(self.name).destroy()
        self.assertFalse(shm_exists(self.name))

    def test_create_open_and_is_valid(self):
        self.assertTrue(SharedMap.is_valid(self.name))
        self.assertFalse(SharedQueue.is_valid(self.name))
        other = SharedMap(self.name)
        self.m.put('k', b'v')
        self.assertEqual(other['k'], b'v')
        other.close()

    def test_max_size_must_be_page_multiple(self):
        with self.assertRaises(ShareException):
            SharedMap(self.name + 'x', 1000)
        self.assertFalse(shm_exists(self.name + 'x'))

    def test_add_put_get(self):
        token = self.m.add('a', b'one')
        self.assertEqual(self.m.get('a'), MapItem([b'one'], token, SHType.OBJ_T))
        with self.assertRaises(ShareConflict) as cm:
            self.m.add('a', b'two')
        self.assertEqual(cm.exception.current.value, [b'one'])
        old = self.m.put('a', b'two')
        self.assertEqual(old.value, [b'one'])
        self.assertNotEqual(old.token, token)
        new = self.m.put('b', b'x')
        self.assertIsNone(new.value)
        self.assertIsNone(new.type)
        self.assertEqual(len(self.m), 2)

    def test_typed_values_round_trip(self):
        values = {'i': -7, 'f': 2.5, 's': 'text', 'b': b'\x00\x01',
                  'u': (SHType.UTF8_T, 'café')}
        for k, v in values.items():
            self.m[k] = v
        self.assertEqual(self.m['i'], -7)
        self.assertEqual(self.m['f'], 2.5)
        self.assertEqual(self.m['s'], 'text')
        self.assertEqual(self.m['b'], b'\x00\x01')
        self.assertEqual(self.m['u'], 'café')

    def test_bytes_keys_and_str_keys_are_the_same(self):
        self.m['ké'] = 1
        self.assertEqual(self.m['ké'.encode()], 1)
        self.assertEqual(self.m[bytearray('ké'.encode())], 1)
        with self.assertRaises(ShareException):
            self.m.put(5, b'v')
        with self.assertRaises(ShareException):
            self.m.put('', b'v')

    def test_vector_values(self):
        parts = [1, 2.5, 'three', (SHType.JSON_T, '{"a": 1}'), b'raw']
        self.m.putv('v', parts)
        item = self.m.get('v')
        self.assertEqual(item.type, SHType.TUPLE_T)
        self.assertEqual(item.value,
                         [1, 2.5, 'three', (SHType.JSON_T, '{"a": 1}'), b'raw'])
        self.assertEqual(self.m['v'], item.value)
        self.m.putv('d', ['k1', 1, 'k2', 2], SHType.DICT_T)
        self.assertEqual(self.m.get('d').type, SHType.DICT_T)
        with self.assertRaises(ShareException):
            self.m.putv('bad', b'not a list')

    def test_get_attr_and_select(self):
        self.m.putv('v', [7, 'hello world', b'xyz'])
        attr = self.m.get_attr('v')
        self.assertIsInstance(attr, MapAttr)
        self.assertEqual(attr.fields, [(SHType.INTEGER_T, 8),
                                       (SHType.ASCII_T, 11),
                                       (SHType.OBJ_T, 3)])
        self.assertEqual(attr.token, self.m.get('v').token)
        sel = self.m.get_select('v', 1)
        self.assertEqual((sel.value, sel.type), (b'hello world', SHType.ASCII_T))
        self.assertEqual(self.m.get_select('v', 1, 6).value, b'world')
        self.assertEqual(self.m.get_select('v', 1, 6, 3).value, b'wor')
        self.assertEqual(self.m.get_select('v', 1, 50).value, b'')
        self.assertEqual(self.m.get_select('v', 1, 6, 100).value, b'world')
        with self.assertRaises(IndexError):
            self.m.get_select('v', 3)
        with self.assertRaises(IndexError):
            self.m.get_select('v', 3, 0, 4)
        self.m.put('single', b'abcdef')
        self.assertEqual(self.m.get_select('single', 0, 2, 2).value, b'cd')
        self.assertIsNone(self.m.get_attr('missing'))
        self.assertIsNone(self.m.get_select('missing'))

    def test_update_is_compare_and_swap(self):
        token = self.m.add('c', 1)
        old = self.m.update('c', 2, token)
        self.assertEqual(old.value, [1])
        with self.assertRaises(ShareConflict) as cm:
            self.m.update('c', 3, token)
        self.assertEqual(cm.exception.current, MapItem([2], old.token, SHType.INTEGER_T))
        self.m.updatev('c', [3, 'x'], old.token)
        self.assertEqual(self.m['c'], [3, 'x'])
        with self.assertRaises(KeyError):
            self.m.update('missing', 1, token)

    def test_remove_and_delete(self):
        self.assertIsNone(self.m.remove('nothing'))
        self.m['r'] = b'1'
        self.assertEqual(self.m.remove('r').value, [b'1'])
        self.assertNotIn('r', self.m)
        token = self.m.add('d', b'2')
        with self.assertRaises(ShareConflict):
            self.m.delete('d', token + 1000)
        self.assertEqual(self.m.delete('d', token).value, [b'2'])
        with self.assertRaises(KeyError):
            self.m.delete('d', token)
        with self.assertRaises(KeyError):
            del self.m['d']
        with self.assertRaises(KeyError):
            self.m['d']
        self.assertIsNone(self.m.get('d'))
        self.assertEqual(self.m.get('d', 'dflt'), 'dflt')

    def test_use_after_close_raises(self):
        self.m.put('k', b'v')
        self.m.close()
        for call in (lambda: self.m.get('k'), lambda: self.m.put('k', b'v'),
                     lambda: len(self.m), self.m.close, self.m.destroy):
            with self.assertRaises(ShareException):
                call()
        self.m = SharedMap(self.name)

    def test_size_limited_map_evicts(self):
        name = self.name + 'lim'
        lim = SharedMap(name, 64 * 1024)
        try:
            for i in range(2000):
                lim.put('key%d' % i, b'x' * 100)
            self.assertLess(len(lim), 2000)
            self.assertEqual(lim['key1999'], b'x' * 100)
            self.assertEqual(lim.when_full, SMFull.EVICT_WHEN_FULL)
        finally:
            lim.destroy()
        self.assertFalse(shm_exists(name))

    def test_fail_when_full(self):
        name = self.name + 'lim'
        lim = SharedMap(name, 64 * 1024, SMFull.FAIL_WHEN_FULL)
        try:
            self.assertEqual(lim.when_full, SMFull.FAIL_WHEN_FULL)
            with SharedMap(name) as other:
                self.assertEqual(other.when_full, SMFull.FAIL_WHEN_FULL)
            # a refusal can depend on the key (its bucket may be full while
            # other buckets have room), so fill well past the first one
            accepted, refused = set(), []
            for i in range(3000):
                key = 'key%d' % i
                try:
                    lim.put(key, b'x' * 100)
                    accepted.add(key)
                except ShareException:
                    # nothing was written since, so it is refused again
                    refused.append(key)
                    with self.assertRaises(ShareException):
                        lim.add(key, b'x' * 100)
                    with self.assertRaises(ShareException):
                        lim.setdefault(key, b'x' * 100)
                    self.assertNotIn(key, lim)
                self.assertEqual(len(lim), len(accepted))
            self.assertTrue(refused)
            self.assertEqual(set(lim.keys()), accepted)
            kept = sorted(accepted)[0]
            lim.remove(kept)
            lim.put(kept, b'y' * 100)
            self.assertEqual(lim[kept], b'y' * 100)
            self.assertEqual(len(lim), len(accepted))
        finally:
            lim.destroy()
        self.assertFalse(shm_exists(name))
        with self.assertRaises(ShareException):
            SharedMap(name, 4096, 2)
        self.assertFalse(shm_exists(name))
        self.assertEqual(self.m.when_full, SMFull.EVICT_WHEN_FULL)

    def test_threads_share_one_object(self):
        errors = []

        def work(n):
            try:
                for i in range(500):
                    key = 't%d_%d' % (n, i)
                    self.m.put(key, key)
                    if self.m[key] != key:
                        errors.append(key)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(self.m), 8 * 500)

    def test_processes_share_map(self):
        ctx = mp.get_context('spawn')
        procs = [ctx.Process(target=_child_puts, args=(self.name, n * 100, 100))
                 for n in range(4)]
        for p in procs:
            p.start()
        for p in procs:
            p.join()
            self.assertEqual(p.exitcode, 0)
        self.assertEqual(len(self.m), 400)
        self.assertEqual(self.m['k399'], 399)

    def test_iterate_empty_map(self):
        self.assertEqual(list(self.m.keys()), [])
        self.assertEqual(list(self.m.items()), [])
        self.assertEqual(list(self.m), [])
        self.assertEqual(list(self.m.scan()), [])

    def test_keys_items_values(self):
        expected = {'b': b'raw', 'i': 42, 'f': 2.5, 's': 'text',
                    'multi': [1, 'two', 3.0]}
        for key, value in expected.items():
            if isinstance(value, list):
                self.m.putv(key, value)
            else:
                self.m[key] = value
        self.assertEqual(sorted(self.m.keys()), sorted(expected))
        self.assertEqual(sorted(self.m), sorted(expected))
        self.assertEqual(dict(self.m.items()), expected)
        self.assertEqual(dict(self.m), expected)
        self.assertEqual(len(list(self.m.values())), len(expected))
        self.assertIn([1, 'two', 3.0], list(self.m.values()))

    def test_key_types(self):
        self.m[b'\xff\xfe'] = 1
        self.m[b'ascii'] = 2
        self.m['caf\u00e9'] = 3
        keys = list(self.m.keys())
        self.assertEqual(sorted(keys, key=repr),
                         sorted([b'\xff\xfe', 'ascii', 'caf\u00e9'], key=repr))
        for key in keys:
            self.assertIn(key, self.m)
        scanned = dict(self.m.scan())
        self.assertEqual(set(scanned),
                         {b'\xff\xfe', b'ascii', 'caf\u00e9'.encode()})

    def test_prefix(self):
        for i in range(20):
            self.m['user:%d' % i] = i
            self.m['group:%d' % i] = i
        users = set(self.m.keys('user:'))
        self.assertEqual(users, {'user:%d' % i for i in range(20)})
        self.assertEqual(set(self.m.keys(b'group:1')),
                         {'group:1'} | {'group:1%d' % i for i in range(10)})
        self.assertEqual(dict(self.m.items(prefix='user:1')),
                         {'user:1': 1, **{'user:1%d' % i: 10 + i
                                          for i in range(10)}})
        self.assertEqual(list(self.m.keys('nobody')), [])
        with self.assertRaises(ShareException):
            list(self.m.keys(5))

    def test_scan_keys_only_and_tokens(self):
        self.m['a'] = 1
        self.m.putv('b', [1, 2], SHType.TUPLE_T)
        for key, item in self.m.scan(keys_only=True):
            current = self.m.get(key)
            self.assertIsNone(item.value)
            self.assertEqual(item.token, current.token)
            self.assertEqual(item.type, current.type)
        for key, item in self.m.scan():
            self.assertEqual(item, self.m.get(key))

    def test_scan_after_token(self):
        mark = self.m.put('old', 0).token
        self.m['new1'] = 1
        self.m['new2'] = 2
        self.assertEqual({k for k, _ in self.m.scan(after_token=mark)},
                         {b'new1', b'new2'})
        self.m['old'] = 5
        self.assertEqual({k for k, _ in self.m.scan(after_token=mark)},
                         {b'old', b'new1', b'new2'})
        with self.assertRaises(ShareException):
            list(self.m.scan(after_token=-1))

    def test_keys_while_map_grows(self):
        for i in range(500):
            self.m['k%d' % i] = i
        seen = []
        for n, key in enumerate(self.m.keys()):
            seen.append(key)
            self.m['extra%d' % n] = n
        self.assertEqual(len(seen), len(set(seen)))
        self.assertTrue({'k%d' % i for i in range(500)} <= set(seen))

    def test_scan_while_threads_write(self):
        for i in range(500):
            self.m['fixed%d' % i] = i
        stop = threading.Event()
        errors = []

        def churn(n):
            try:
                i = 0
                while not stop.is_set():
                    key = 'churn%d_%d' % (n, i % 200)
                    self.m[key] = i
                    if i % 3 == 0:
                        self.m.remove(key)
                    i += 1
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=churn, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        try:
            for _ in range(5):
                found = dict(self.m.items('fixed'))
                self.assertEqual(found, {'fixed%d' % i: i for i in range(500)})
        finally:
            stop.set()
            for t in threads:
                t.join()
        self.assertEqual(errors, [])

    def test_read_only(self):
        self.m['a'] = 1
        self.m.putv('parts', [1, 'two'])
        with self.assertRaises(ShareException):
            SharedMap('pyshr_test_map_absent', read_only=True)
        self.assertFalse(shm_exists('pyshr_test_map_absent'))
        with self.assertRaises(ShareException):
            SharedMap(self.name, 4096, read_only=True)
        self.assertFalse(self.m.read_only)
        ro = SharedMap(self.name, read_only=True)
        self.assertTrue(ro.read_only)
        token = ro.get('a').token
        refused = [lambda: ro.add('b', 2), lambda: ro.addv('b', [2]),
                   lambda: ro.put('a', 2), lambda: ro.putv('a', [2]),
                   lambda: ro.update('a', 2, token),
                   lambda: ro.updatev('a', [2], token),
                   lambda: ro.remove('a'), lambda: ro.delete('a', token),
                   lambda: ro.__setitem__('a', 2),
                   lambda: ro.__delitem__('a'), lambda: ro.pop('a'),
                   lambda: ro.setdefault('new', 1), lambda: ro.incr('a'),
                   lambda: ro.put_many({'x': 1}), ro.destroy]
        for call in refused:
            with self.assertRaises(ShareException):
                call()
        self.assertEqual(ro['a'], 1)
        self.assertEqual(ro.get_attr('parts').fields[1][1], 3)
        self.assertEqual(ro.get_select('parts', 1).value, b'two')
        self.m['b'] = 2
        self.assertEqual(dict(ro), {'a': 1, 'parts': [1, 'two'], 'b': 2})
        self.assertIn('b', ro)
        self.assertEqual(len(ro), 3)
        ro.close()
        self.assertEqual(self.m['a'], 1)

    def test_iterate_closed_map(self):
        self.m['a'] = 1
        it = self.m.keys()
        self.assertEqual(next(it), 'a')
        self.m.close()
        with self.assertRaises(ShareException):
            next(it)
        with self.assertRaises(ShareException):
            list(self.m)


def _child_incr(name, count):
    with SharedMap(name) as m:
        for _ in range(count):
            m.incr('n')


def _child_object_incr(om, count):
    for _ in range(count):
        om.incr('n')
        om.append('who', os.getpid())
    om.close()


def _child_put_later(name, delay):
    time.sleep(delay)
    with SharedMap(name) as m:
        m['from_child'] = os.getpid()


class SharedMapWatchTest(unittest.TestCase):

    def setUp(self):
        self.name = 'pyshr_test_map_%s' % uuid.uuid4().hex
        self.m = SharedMap(self.name)

    def tearDown(self):
        if SharedMap.is_valid(self.name):
            try:
                self.m.destroy()
            except ShareException:
                SharedMap(self.name).destroy()
        self.assertFalse(shm_exists(self.name))

    def test_changes_count_every_change(self):
        start = self.m.changes()
        self.m['a'] = 1
        self.m['a'] = 2
        self.m.remove('a')
        self.m.wake()
        self.m.remove('absent')
        self.assertEqual(self.m.changes() - start, 4)

    def test_mark(self):
        mark = self.m.mark()
        token = self.m.put('a', 1).token
        self.assertGreater(token, mark)
        self.assertGreaterEqual(self.m.mark(), mark)

    def test_wait(self):
        seen = self.m.changes()
        start = time.monotonic()
        self.assertFalse(self.m.wait(seen, 0.2))
        self.assertGreaterEqual(time.monotonic() - start, 0.19)
        self.m['a'] = 1
        self.assertTrue(self.m.wait(seen, 0))
        self.assertTrue(self.m.wait(seen))
        stop = threading.Event()
        stop.set()
        self.assertFalse(self.m.wait(self.m.changes(), stop=stop))
        with self.assertRaises(ShareException):
            self.m.wait(seen, -1)

    def test_wait_woken_by_thread_and_process(self):
        seen = self.m.changes()
        threading.Timer(0.2, self.m.put, ('k', 1)).start()
        start = time.monotonic()
        self.assertTrue(self.m.wait(seen, 5))
        self.assertLess(time.monotonic() - start, 2)

        seen = self.m.changes()
        p = mp.get_context('spawn').Process(target=_child_put_later,
                                            args=(self.name, 0.3))
        p.start()
        self.assertTrue(self.m.wait(seen, 10))
        p.join()
        self.assertEqual(self.m['from_child'], p.pid)

    def test_wake(self):
        seen = self.m.changes()
        threading.Timer(0.2, self.m.wake).start()
        self.assertTrue(self.m.wait(seen, 5))
        self.assertEqual(len(self.m), 0)

    def test_watch_from_now(self):
        self.m['old'] = 0
        threading.Timer(0.2, self.m.put_many, ({'a': 1, 'b': 2},)).start()
        got = dict((k, item.value) for k, item in self.m.watch(timeout=1))
        self.assertEqual(got, {b'a': [1], b'b': [2]})

    def test_watch_replay_prefix_and_keys_only(self):
        self.m.put_many({'user:1': 1, 'user:2': 2, 'group:1': 3})
        got = {k: item.value for k, item in
               self.m.watch('user:', after_token=0, timeout=0.1)}
        self.assertEqual(got, {b'user:1': [1], b'user:2': [2]})
        got = [item.value for _, item in
               self.m.watch(after_token=0, timeout=0.1, keys_only=True)]
        self.assertEqual(got, [None, None, None])
        token = self.m.get('group:1').token
        self.m['late'] = 4
        got = [k for k, _ in self.m.watch(after_token=token, timeout=0.1)]
        self.assertIn(b'late', got)
        self.assertNotIn(b'user:1', got)

    def test_watch_misses_nothing(self):
        done = []

        def writer():
            with SharedMap(self.name) as w:
                for i in range(3000):
                    w['k%d' % (i % 300)] = i
                    if i % 7 == 0:
                        w.remove('k%d' % ((i + 150) % 300))
            done.append(True)

        latest = {}
        t = threading.Thread(target=writer)
        t.start()
        for key, item in self.m.watch(after_token=0, timeout=1):
            if item.token > latest.get(key, (0, None))[0]:
                latest[key] = (item.token, item.value)
        t.join()
        self.assertEqual(done, [True])
        current = {k.encode(): (self.m.get(k).token, [v])
                   for k, v in self.m.items()}
        for key, value in current.items():
            self.assertEqual(latest.get(key), value)

    def test_watch_stop(self):
        stop = threading.Event()
        got = []

        def watcher():
            for key, _ in self.m.watch(stop=stop):
                got.append(key)

        t = threading.Thread(target=watcher)
        t.start()
        time.sleep(0.2)
        self.m['a'] = 1
        time.sleep(0.2)
        stop.set()
        self.m.wake()
        t.join(2)
        self.assertFalse(t.is_alive())
        self.assertEqual(got, [b'a'])

    def test_read_only_handle_watches(self):
        ro = SharedMap(self.name, read_only=True)
        threading.Timer(0.2, self.m.put, ('a', 1)).start()
        got = [k for k, _ in ro.watch(timeout=1)]
        self.assertEqual(got, [b'a'])
        ro.wake()
        ro.close()
        with self.assertRaises(ShareException):
            ro.changes()

    def test_blocked_watch_is_interruptible(self):
        code = ('import pyshr\n'
                'm = pyshr.SharedMap(%r)\n'
                'print("ready", flush=True)\n'
                'try:\n'
                '    for _ in m.watch():\n'
                '        pass\n'
                'except KeyboardInterrupt:\n'
                '    print("interrupted", flush=True)\n' % self.name)
        p = subprocess.Popen([sys.executable, '-c', code], env=dict(os.environ),
                             stdout=subprocess.PIPE, text=True)
        self.assertEqual(p.stdout.readline().strip(), 'ready')
        time.sleep(0.3)
        p.send_signal(signal.SIGINT)
        out, _ = p.communicate(timeout=5)
        self.assertEqual(out.strip(), 'interrupted')


class SharedMapConvenienceTest(unittest.TestCase):

    def setUp(self):
        self.name = 'pyshr_test_map_%s' % uuid.uuid4().hex
        self.m = SharedMap(self.name)

    def tearDown(self):
        if SharedMap.is_valid(self.name):
            SharedMap(self.name).destroy()
        self.assertFalse(shm_exists(self.name))

    def test_context_manager_closes(self):
        with SharedMap(self.name) as m:
            m['k'] = 1
        with self.assertRaises(ShareException):
            m.get('k')
        with SharedMap(self.name) as m:
            m.destroy()             # exit after destroy must not raise
        self.assertFalse(shm_exists(self.name))

    def test_queue_context_manager_closes(self):
        name = self.name + 'q'
        with SharedQueue(name, SQMode.READWRITE, 4) as q:
            q.add(b'x')
        with self.assertRaises(ShareException):
            q.count()
        SharedQueue(name, SQMode.READWRITE).destroy()

    def test_get_value_pop_setdefault(self):
        self.assertEqual(self.m.get_value('k', 'dflt'), 'dflt')
        self.assertEqual(self.m.setdefault('k', 'first'), 'first')
        self.assertEqual(self.m.setdefault('k', 'second'), 'first')
        self.assertEqual(self.m.get_value('k'), 'first')
        self.assertEqual(self.m.pop('k'), 'first')
        self.assertEqual(self.m.pop('k', None), None)
        with self.assertRaises(KeyError):
            self.m.pop('k')
        self.assertEqual(self.m.setdefault('v', [1, 'a']), [1, 'a'])
        self.assertEqual(self.m['v'], [1, 'a'])

    def test_put_many(self):
        self.m.put_many({'a': 1, 'b': b'2'}, c=3.5)
        self.m.put_many([('d', 'four')])
        self.assertEqual([self.m[k] for k in 'abcd'], [1, b'2', 3.5, 'four'])

    def test_modify_incr_append(self):
        with self.assertRaises(KeyError):
            self.m.modify('n', lambda v: v + 1)
        self.assertEqual(self.m.incr('n'), 1)
        self.assertEqual(self.m.incr('n', 10), 11)
        self.assertEqual(self.m.modify('n', lambda v: v * 2), 22)
        self.m.append('l', 'a')
        self.m.append('l', 2)
        self.assertEqual(self.m['l'], ['a', 2])
        self.m.putv('d', ['k', 1], SHType.DICT_T)
        self.m.append('d', 'k2')
        self.assertEqual(self.m.get('d').type, SHType.DICT_T)

    def test_incr_from_threads_is_exact(self):
        def work():
            for _ in range(1000):
                self.m.incr('n')
        threads = [threading.Thread(target=work) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.m['n'], 8000)

    def test_incr_from_processes_is_exact(self):
        ctx = mp.get_context('spawn')
        procs = [ctx.Process(target=_child_incr, args=(self.name, 500))
                 for _ in range(4)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(30)
            self.assertEqual(p.exitcode, 0)
        self.assertEqual(self.m['n'], 2000)


def _child_object_put_later(om, delay):
    time.sleep(delay)
    om['from_child'] = {'pid': os.getpid()}
    om.close()


class ObjectMapTest(unittest.TestCase):

    def test_objects_round_trip(self):
        om = ObjectMap()
        value = {'list': [1, (2, 3)], 'set': {4}, 'none': None, 'f': 1.5}
        om['x'] = value
        om[b'y'] = None
        self.assertEqual(om['x'], value)
        self.assertIsNone(om[b'y'])
        self.assertIn('y', om)
        self.assertEqual(len(om), 2)
        del om['y']
        with self.assertRaises(KeyError):
            om['y']
        with self.assertRaises(KeyError):
            del om['y']

    def test_dict_methods(self):
        om = ObjectMap()
        self.assertEqual(om.get('k', 'd'), 'd')
        self.assertIsNone(om.setdefault('k'))
        self.assertIsNone(om.setdefault('k', 5))
        self.assertIsNone(om.pop('k'))
        self.assertEqual(om.pop('k', 7), 7)
        with self.assertRaises(KeyError):
            om.pop('k')
        om.update({'a': [1]}, b={'x': 1})
        om.update([('c', (1, 2))])
        self.assertEqual((om['a'], om['b'], om['c']), ([1], {'x': 1}, (1, 2)))

    def test_modify_incr_append(self):
        om = ObjectMap()
        self.assertEqual(om.incr('n'), 1)
        self.assertEqual(om.incr('n', 2.5), 3.5)
        self.assertEqual(om.append('l', 'a'), ['a'])
        self.assertEqual(om.append('l', None), ['a', None])
        self.assertEqual(om.modify('s', lambda v: v | {2}, {1}), {1, 2})
        with self.assertRaises(KeyError):
            om.modify('missing', lambda v: v)

    def test_rejects_values_not_stored_by_object_map(self):
        om = ObjectMap()
        raw = SharedMap(om.name)
        raw.putv('k', [1, 2])
        raw.close()
        with self.assertRaises(ShareException):
            om['k']

    def test_closed_map_raises_value_error(self):
        om = ObjectMap()
        om.close()
        om.close()
        with self.assertRaises(ValueError):
            om['k'] = 1

    def test_owner_destroys_on_collect(self):
        om = ObjectMap()
        name = om.name
        self.assertTrue(shm_exists(name))
        del om
        gc.collect()
        self.assertFalse(shm_exists(name))

    def test_with_block_and_destroy(self):
        with ObjectMap() as om:
            om['k'] = 1
            name = om.name
        self.assertTrue(shm_exists(name))     # owner keeps it until collected
        del om
        gc.collect()
        self.assertFalse(shm_exists(name))
        om = ObjectMap()
        om.destroy()
        self.assertFalse(shm_exists(om.name))
        with self.assertRaises(ValueError):
            om['k']

    def test_named_map_outlives_object(self):
        name = 'pyshr_test_objmap_%s' % uuid.uuid4().hex
        om = ObjectMap(name=name)
        om['k'] = [1]
        del om
        gc.collect()
        self.assertTrue(shm_exists(name))
        with ObjectMap(name=name) as again:
            self.assertEqual(again['k'], [1])
            again.destroy()
        self.assertFalse(shm_exists(name))

    def test_pickle_reopens_in_same_process(self):
        om = ObjectMap()
        om2 = pickle.loads(pickle.dumps(om))
        om['k'] = 'v'
        self.assertEqual(om2['k'], 'v')
        om2.close()
        self.assertTrue(shm_exists(om.name))

    def test_iteration(self):
        expected = {'list': [1, 2], 'dict': {'a': (1, 2)}, 'none': None,
                    'set': {3}, b'\xff': 'raw key', 'user:1': 1, 'user:2': 2}
        with ObjectMap() as om:
            self.assertEqual(list(om), [])
            om.update(expected)
            self.assertEqual(sorted(om.keys(), key=repr),
                             sorted(expected, key=repr))
            self.assertEqual(sorted(om, key=repr), sorted(expected, key=repr))
            self.assertEqual(dict(om.items()), expected)
            self.assertEqual(dict(om), expected)
            self.assertIn({'a': (1, 2)}, list(om.values()))
            self.assertEqual(set(om.keys('user:')), {'user:1', 'user:2'})
            self.assertEqual(dict(om.items(b'user:')), {'user:1': 1, 'user:2': 2})
            om.destroy()

    def test_iteration_while_map_grows(self):
        with ObjectMap() as om:
            for i in range(300):
                om['k%d' % i] = [i]
            seen = []
            for n, key in enumerate(om):
                seen.append(key)
                om['extra%d' % n] = n
            self.assertEqual(len(seen), len(set(seen)))
            self.assertTrue({'k%d' % i for i in range(300)} <= set(seen))
            om.destroy()

    def test_iteration_after_close(self):
        om = ObjectMap()
        om['a'] = 1
        om['b'] = 2
        it = om.keys()
        next(it)
        om.close()
        with self.assertRaises(ValueError):
            next(it)
        with self.assertRaises(ValueError):
            list(om.items())
        del om, it
        gc.collect()

    def test_read_only(self):
        with self.assertRaises(ShareException):
            ObjectMap(read_only=True)
        name = 'pyshr_test_objmap_%s' % uuid.uuid4().hex
        with self.assertRaises(ShareException):
            ObjectMap(name=name, read_only=True)
        self.assertFalse(shm_exists(name))
        with ObjectMap(name=name) as rw:
            rw['k'] = [1]
            ro = ObjectMap(name=name, read_only=True)
            self.assertTrue(ro.read_only)
            self.assertFalse(rw.read_only)
            for call in (lambda: ro.__setitem__('k', 2),
                         lambda: ro.__delitem__('k'), lambda: ro.pop('k'),
                         lambda: ro.setdefault('n', 1), lambda: ro.incr('n'),
                         lambda: ro.append('k', 2), lambda: ro.update(k=2),
                         ro.destroy):
                with self.assertRaises(ShareException):
                    call()
            rw['k2'] = {'v': 2}
            self.assertEqual(dict(ro), {'k': [1], 'k2': {'v': 2}})
            again = pickle.loads(pickle.dumps(ro))
            self.assertTrue(again.read_only)
            with self.assertRaises(ShareException):
                again['x'] = 1
            self.assertEqual(again['k'], [1])
            again.close()
            ro.close()
            rw.destroy()
        self.assertFalse(shm_exists(name))

    def test_when_full(self):
        with ObjectMap(64 * 1024) as om:
            self.assertEqual(om.when_full, SMFull.EVICT_WHEN_FULL)
            for i in range(2000):
                om['k%d' % i] = 'x' * 100
            self.assertLess(len(om), 2000)
            om.destroy()
        with ObjectMap(64 * 1024, when_full=SMFull.FAIL_WHEN_FULL) as om:
            self.assertEqual(om.when_full, SMFull.FAIL_WHEN_FULL)
            accepted, refused = set(), []
            for i in range(2000):
                try:
                    om['k%d' % i] = 'x' * 100
                    accepted.add('k%d' % i)
                except ShareException:
                    refused.append('k%d' % i)
                    with self.assertRaises(ShareException):
                        om.setdefault('k%d' % i, 'x' * 100)
            self.assertTrue(refused)
            self.assertEqual(set(om), accepted)
            again = pickle.loads(pickle.dumps(om))
            self.assertEqual(again.when_full, SMFull.FAIL_WHEN_FULL)
            again.close()
            om.destroy()
        name = 'pyshr_test_objmap_%s' % uuid.uuid4().hex
        with ObjectMap(4096, name=name, when_full=SMFull.FAIL_WHEN_FULL) as om:
            self.assertEqual(om.when_full, SMFull.FAIL_WHEN_FULL)
            with ObjectMap(name=name, read_only=True) as ro:
                self.assertEqual(ro.when_full, SMFull.FAIL_WHEN_FULL)
            om.destroy()
        self.assertFalse(shm_exists(name))
        with self.assertRaises(ShareException):
            ObjectMap(4096, when_full=5)

    def test_watch(self):
        with ObjectMap() as om:
            om['old'] = 0
            threading.Timer(0.2, om.update,
                            ({'a': {'x': [1]}, b'\xff': (2,)},)).start()
            got = dict(om.watch(timeout=1))
            self.assertEqual(got, {'a': {'x': [1]}, b'\xff': (2,)})
            om.update({'user:1': 1, 'user:2': 2})
            self.assertEqual(dict(om.watch('user:', after_token=0, timeout=0.1)),
                             {'user:1': 1, 'user:2': 2})
            self.assertEqual(len(dict(om.watch(after_token=0, timeout=0.1))), 5)
            om.destroy()

    def test_watch_stop_wake_and_close(self):
        om = ObjectMap()
        stop = threading.Event()
        got, errors = [], []

        def watcher(stop=None):
            try:
                for key, value in om.watch(stop=stop):
                    got.append((key, value))
            except Exception as exc:
                errors.append(exc)

        t = threading.Thread(target=watcher, args=(stop,))
        t.start()
        time.sleep(0.2)
        om['a'] = [1]
        time.sleep(0.2)
        stop.set()
        om.wake()
        t.join(2)
        self.assertFalse(t.is_alive())
        self.assertEqual((got, errors), ([('a', [1])], []))

        t = threading.Thread(target=watcher)
        t.start()
        time.sleep(0.2)
        om.close()
        t.join(2)
        self.assertFalse(t.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], ValueError)
        with self.assertRaises(ValueError):
            om.wake()
        del om
        gc.collect()

    def test_watch_sees_child_process(self):
        with ObjectMap() as om:
            p = mp.get_context('spawn').Process(target=_child_object_put_later,
                                                args=(om, 0.3))
            p.start()
            got = dict(om.watch(timeout=5))
            p.join()
            self.assertEqual(p.exitcode, 0)
            self.assertEqual(got, {'from_child': {'pid': p.pid}})
            om.destroy()

    def test_iteration_of_foreign_value(self):
        with ObjectMap() as om:
            SharedMap(om.name)['raw'] = 5
            self.assertEqual(list(om.keys()), ['raw'])
            with self.assertRaises(ShareException):
                list(om.items())
            om.destroy()

    def _shared_with_children(self, method):
        ctx = mp.get_context(method)
        om = ObjectMap()
        procs = [ctx.Process(target=_child_object_incr, args=(om, 100))
                 for _ in range(4)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(30)
            self.assertEqual(p.exitcode, 0)
        self.assertEqual(om['n'], 400)
        self.assertEqual(sorted(set(om['who'])), sorted(p.pid for p in procs))
        self.assertEqual(len(om['who']), 400)
        self.assertTrue(shm_exists(om.name))   # children must not destroy it

    def test_fork(self):
        self._shared_with_children('fork')

    def test_spawn(self):
        self._shared_with_children('spawn')

    def test_owner_crash_is_cleaned_by_resource_tracker(self):
        p = subprocess.Popen(
            [sys.executable, '-c',
             'import os, pyshr\n'
             'om = pyshr.ObjectMap()\n'
             'om["k"] = 1\n'
             'print(om.name, flush=True)\n'
             'os.kill(os.getpid(), 9)\n'],
            stdout=subprocess.PIPE, text=True)
        name = p.stdout.readline().strip()
        p.communicate(timeout=10)
        self.assertEqual(p.returncode, -signal.SIGKILL)
        deadline = time.monotonic() + 10
        while shm_exists(name) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(shm_exists(name))


class SHTypeTest(unittest.TestCase):

    def test_old_names_are_aliases(self):
        self.assertEqual(SHType.VECTOR_T, SHType.TUPLE_T)
        self.assertEqual(SHType.STRM_T, SHType.OBJ_T)

    def test_queue_vectors_with_new_libshr(self):
        name = 'pyshr_test_q_%s' % uuid.uuid4().hex
        q = SharedQueue(name, SQMode.READWRITE, 10)
        try:
            q.addv([1, 'x', (SHType.STRM_T, b'y'), (SHType.OBJ_T, b'z')])
            q.add(b'raw')
            self.assertEqual(q.remove(), [1, 'x', b'y', b'z'])
            self.assertEqual(q.remove(), [b'raw'])
        finally:
            q.destroy()


if __name__ == '__main__':
    unittest.main()
