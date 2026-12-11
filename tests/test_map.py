"""
Tests for SharedMap, the wrapper for libshr's shared_map.

Needs a libshr that includes shared_map (the future branch). Run from the
repository root after building the extension, e.g.
    PYTHONPATH=.:build/lib.linux-x86_64-cpython-312 python3 -m unittest discover tests
"""
import multiprocessing as mp
import os
import threading
import unittest
import uuid

from pyshr import (MapAttr, MapItem, SharedMap, SharedQueue, ShareConflict,
                   ShareException, SHType, SQMode)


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
        finally:
            lim.destroy()
        self.assertFalse(shm_exists(name))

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
