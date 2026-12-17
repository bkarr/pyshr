"""
Tests for SharedSkiplist, the wrapper for libshr's shared_skiplist.

Run with the built _pyshr extension on the path, for example:

    PYTHONPATH=.:build/lib.linux-x86_64-cpython-312 python3 -m unittest discover -s tests
"""
import multiprocessing as mp
import os
import threading
import unittest
import uuid

from pyshr import (SharedSkiplist, ShareConflict, ShareException, SkipItem,
                   SLFull)


def shm_exists(name):
    return os.path.exists('/dev/shm/' + name)


def be(n):
    ''' big-endian key, so integer keys sort numerically '''
    return n.to_bytes(4, 'big')


def _child_puts(name, start, count):
    with SharedSkiplist(name) as sl:
        for i in range(start, start + count):
            sl[be(i)] = b'%d' % i


class SharedSkiplistTest(unittest.TestCase):

    def setUp(self):
        self.name = 'pyshr_test_sl_%s' % uuid.uuid4().hex
        self.sl = SharedSkiplist(self.name)

    def tearDown(self):
        if SharedSkiplist.is_valid(self.name):
            try:
                self.sl.destroy()
            except ShareException:
                SharedSkiplist(self.name).destroy()
        self.assertFalse(shm_exists(self.name))

    def test_create_open_and_is_valid(self):
        self.assertTrue(SharedSkiplist.is_valid(self.name))
        self.sl['k'] = b'v'
        with SharedSkiplist(self.name) as other:
            self.assertEqual(other['k'], b'v')
            self.assertFalse(other.read_only)
            self.assertEqual(other.when_full, SLFull.FAIL_WHEN_FULL)
        self.assertFalse(SharedSkiplist.is_valid('pyshr_test_sl_absent'))
        with self.assertRaises(ShareException):
            SharedSkiplist(self.name, when_full=7)
        with self.assertRaises(ShareException):
            SharedSkiplist(self.name, -1)

    def test_add_put_get_remove(self):
        self.sl.add('a', b'1')
        with self.assertRaises(ShareConflict) as cm:
            self.sl.add('a', b'2')
        self.assertIsNone(cm.exception.current)
        first = self.sl.get('a')
        self.assertEqual(first, SkipItem(b'a', b'1', first.token))
        self.assertIsNone(self.sl.put('b', b'new'))
        replaced = self.sl.put('a', b'3')
        self.assertEqual(replaced.value, b'1')
        self.assertEqual(replaced.token, first.token)
        self.assertNotEqual(self.sl.get('a').token, first.token)
        self.assertEqual(self.sl.get('a').value, b'3')
        self.assertIsNone(self.sl.get('zz'))
        self.assertEqual(self.sl.get('zz', 'dflt'), 'dflt')
        removed = self.sl.remove('a')
        self.assertEqual((removed.key, removed.value), (b'a', b'3'))
        self.assertIsNone(self.sl.remove('a'))
        self.assertEqual(self.sl.count(), 1)

    def test_values_are_bytes(self):
        self.sl['m'] = memoryview(b'mv')
        self.sl['ba'] = bytearray(b'ba')
        self.assertEqual(self.sl['m'], b'mv')
        self.assertEqual(self.sl['ba'], b'ba')
        for bad in ('str', 5, b''):
            with self.assertRaises(ShareException):
                self.sl.put('k', bad)
        with self.assertRaises(ShareException):
            self.sl.put('', b'v')

    def test_order(self):
        for n in (300, 5, 70000, 1, 128, 42):
            self.sl[be(n)] = b'%d' % n
        self.assertEqual(list(self.sl.keys()),
                         [be(n) for n in (1, 5, 42, 128, 300, 70000)])
        for key in ('b', 'ab', 'a', 'abc'):
            self.sl[key] = key.encode()
        self.assertEqual(list(self.sl.keys(start='a')),
                         [b'a', b'ab', b'abc', b'b'])

    def test_next(self):
        self.assertIsNone(self.sl.next())
        for key in ('b', 'd', 'f'):
            self.sl[key] = key.encode()
        self.assertEqual(self.sl.next().key, b'b')
        self.assertEqual(self.sl.next('b').key, b'd')
        self.assertEqual(self.sl.next('b', inclusive=True).key, b'b')
        self.assertEqual(self.sl.next('c', inclusive=True).key, b'd')
        item = self.sl.next('d', keys_only=True)
        self.assertEqual((item.key, item.value), (b'f', None))
        self.assertIsNone(self.sl.next('f'))

    def test_ranges(self):
        for n in range(10):
            self.sl[be(n)] = b'%d' % n
        self.assertEqual(list(self.sl.keys(be(3), be(6))), [be(3), be(4), be(5)])
        self.assertEqual(list(self.sl.items(stop=be(2))),
                         [(be(0), b'0'), (be(1), b'1')])
        self.assertEqual(list(self.sl.values(be(8))), [b'8', b'9'])
        self.assertEqual(list(self.sl.keys(be(5), be(5))), [])
        self.assertEqual([i.value for i in self.sl.walk(be(7))],
                         [b'7', b'8', b'9'])
        self.assertEqual(list(self.sl), [be(n) for n in range(10)])
        self.assertEqual(dict(self.sl), {be(n): b'%d' % n for n in range(10)})

    def test_pop_ends(self):
        self.assertIsNone(self.sl.pop_low())
        self.assertIsNone(self.sl.pop_high())
        for n in (3, 1, 2):
            self.sl[be(n)] = b'%d' % n
        token = self.sl.get(be(1)).token
        low = self.sl.pop_low()
        high = self.sl.pop_high()
        self.assertEqual(low, SkipItem(be(1), b'1', token))
        self.assertEqual((high.key, high.value), (be(3), b'3'))
        self.assertEqual(list(self.sl.keys()), [be(2)])

    def test_dict_style(self):
        self.sl['ab'] = b'x'
        self.assertIn('ab', self.sl)
        self.assertIn(b'ab', self.sl)
        self.assertNotIn('a', self.sl)
        self.assertNotIn('abc', self.sl)
        self.assertEqual(len(self.sl), 1)
        with self.assertRaises(KeyError):
            self.sl['missing']
        with self.assertRaises(KeyError):
            del self.sl['missing']
        self.assertEqual(self.sl.pop('ab'), b'x')
        self.assertEqual(self.sl.pop('ab', None), None)
        with self.assertRaises(KeyError):
            self.sl.pop('ab')
        self.sl['k'] = b'v'
        del self.sl['k']
        self.assertEqual(len(self.sl), 0)

    def test_closed(self):
        self.sl.close()
        for call in (lambda: self.sl['k'], lambda: self.sl.put('k', b'v'),
                     lambda: list(self.sl), lambda: len(self.sl),
                     self.sl.close):
            with self.assertRaises(ShareException):
                call()
        self.sl = SharedSkiplist(self.name)

    def test_read_only(self):
        self.sl['a'] = b'1'
        with self.assertRaises(ShareException):
            SharedSkiplist('pyshr_test_sl_absent', read_only=True)
        self.assertFalse(shm_exists('pyshr_test_sl_absent'))
        with self.assertRaises(ShareException):
            SharedSkiplist(self.name, 4096, read_only=True)
        ro = SharedSkiplist(self.name, read_only=True)
        self.assertTrue(ro.read_only)
        refused = [lambda: ro.add('b', b'2'), lambda: ro.put('a', b'2'),
                   lambda: ro.remove('a'), ro.pop_low, ro.pop_high,
                   lambda: ro.__setitem__('a', b'2'),
                   lambda: ro.__delitem__('a'), lambda: ro.pop('a'),
                   ro.destroy]
        for call in refused:
            with self.assertRaises(ShareException):
                call()
        self.assertEqual(ro['a'], b'1')
        self.sl['b'] = b'2'
        self.assertEqual(list(ro.items()), [(b'a', b'1'), (b'b', b'2')])
        self.assertIn('b', ro)
        self.assertEqual(len(ro), 2)
        ro.close()
        self.assertEqual(len(self.sl), 2)

    def test_threads_pop_each_key_once(self):
        for n in range(2000):
            self.sl[be(n)] = b'%d' % n
        popped = [[] for _ in range(4)]

        def work(n):
            while True:
                item = self.sl.pop_low() if n % 2 else self.sl.pop_high()
                if item is None:
                    return
                popped[n].append(int.from_bytes(item.key, 'big'))

        threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        everything = sorted(sum(popped, []))
        self.assertEqual(everything, list(range(2000)))
        for n, keys in enumerate(popped):
            self.assertEqual(keys, sorted(keys, reverse=not n % 2))

    def test_walk_while_threads_write(self):
        for n in range(0, 1000, 2):
            self.sl[be(n)] = b'fixed'
        stop = threading.Event()
        errors = []

        def churn(n):
            try:
                i = 0
                while not stop.is_set():
                    key = be(1 + 2 * ((n * 131 + i) % 500))
                    self.sl[key] = b'churn'
                    if i % 3 == 0:
                        self.sl.remove(key)
                    i += 1
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=churn, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        try:
            for _ in range(5):
                keys = list(self.sl.keys())
                self.assertEqual(keys, sorted(keys))
                self.assertEqual(len(keys), len(set(keys)))
                even = [k for k in keys if int.from_bytes(k, 'big') % 2 == 0]
                self.assertEqual(even, [be(n) for n in range(0, 1000, 2)])
        finally:
            stop.set()
            for t in threads:
                t.join()
        self.assertEqual(errors, [])

    def test_processes_share_skiplist(self):
        ctx = mp.get_context('spawn')
        procs = [ctx.Process(target=_child_puts, args=(self.name, n * 100, 100))
                 for n in range(4)]
        for p in procs:
            p.start()
        for p in procs:
            p.join()
            self.assertEqual(p.exitcode, 0)
        self.assertEqual(list(self.sl.keys()), [be(n) for n in range(400)])


class SharedSkiplistLimitTest(unittest.TestCase):

    def setUp(self):
        self.name = 'pyshr_test_sl_%s' % uuid.uuid4().hex

    def tearDown(self):
        if SharedSkiplist.is_valid(self.name):
            SharedSkiplist(self.name).destroy()
        self.assertFalse(shm_exists(self.name))

    def fill(self, sl, count=200):
        ''' put increasing keys until one raises; returns that index '''
        for n in range(1, count):
            try:
                sl.put(be(n), b'v' * 20)
            except ShareException:
                return n
        return None

    def test_fail_when_full(self):
        sl = SharedSkiplist(self.name, 4096)
        self.assertEqual(sl.when_full, SLFull.FAIL_WHEN_FULL)
        refused = self.fill(sl)
        self.assertIsNotNone(refused)
        self.assertEqual(list(sl.keys()), [be(n) for n in range(1, refused)])
        sl.remove(be(1))
        sl.put(be(refused), b'v' * 20)
        sl.close()

    def test_evict_low(self):
        sl = SharedSkiplist(self.name, 4096, SLFull.EVICT_LOW)
        self.assertIsNone(self.fill(sl))
        keys = list(sl.keys())
        self.assertEqual(keys[-1], be(199))
        self.assertGreater(keys[0], be(1))
        with self.assertRaises(ShareException):
            sl.add(be(0), b'x')
        sl.close()

    def test_evict_high(self):
        sl = SharedSkiplist(self.name, 4096, SLFull.EVICT_HIGH)
        refused = self.fill(sl)
        self.assertIsNotNone(refused)
        before = list(sl.keys())
        sl.put(be(0), b'v' * 20)
        after = list(sl.keys())
        self.assertEqual(after[0], be(0))
        self.assertLess(after[-1], before[-1])
        sl.close()


if __name__ == '__main__':
    unittest.main()
