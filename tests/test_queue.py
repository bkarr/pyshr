"""
Tests for SharedQueue bug fixes and the multiprocessing-compatible Queue.

Run from the repository root after building the extension, e.g.
    PYTHONPATH=.:build/lib.linux-x86_64-cpython-312 python3 -m unittest discover tests
"""
import multiprocessing as mp
import os
import pickle
import queue
import signal
import subprocess
import sys
import threading
import time
import unittest
import uuid

from pyshr import (Queue, QueueHead, SharedQueue, ShareException, SimpleQueue,
                   SQMode)


def shm_exists(name):
    return os.path.exists('/dev/shm/' + name)


def _echo(inq, outq):
    while True:
        item = inq.get()
        if item is None:
            break
        outq.put(('echo', item))


def _produce(q, start, count):
    for i in range(start, start + count):
        q.put(i)


class SharedQueueFixesTest(unittest.TestCase):

    def setUp(self):
        self.name = 'pyshr_test_%s' % uuid.uuid4().hex
        self.q = SharedQueue(self.name, SQMode.READWRITE, 10)

    def tearDown(self):
        if self.q.pq[0]:
            self.q.destroy()

    def test_add_accepts_bytes_and_str(self):
        self.q.add(b'raw\x00bytes')
        self.q.add_wait(bytearray(b'ba'))
        self.q.add_timedwait('text', 0.01)
        self.assertEqual(self.q.remove(), [b'raw\x00bytes'])
        self.assertEqual(self.q.remove(), [b'ba'])
        self.assertEqual(self.q.remove(), [b'text'])

    def test_add_rejects_other_types(self):
        with self.assertRaises(ShareException):
            self.q.add(42)

    def test_use_after_close_raises_instead_of_crashing(self):
        self.q.add('x')
        self.q.remove()           # allocates the receive buffer
        other = SharedQueue(self.name, SQMode.READWRITE)
        other.remove()
        other.close()
        with self.assertRaises(ShareException):
            other.close()
        with self.assertRaises(ShareException):
            other.count()
        with self.assertRaises(ShareException):
            other.add('x')
        self.q.destroy()
        with self.assertRaises(ShareException):
            self.q.destroy()
        self.assertFalse(shm_exists(self.name))

    def test_head(self):
        self.assertIsNone(self.q.head())
        before = time.time_ns()
        self.q.add('first')
        after = time.time_ns()
        self.q.add('second')
        head = self.q.head()
        self.assertIsInstance(head, QueueHead)
        sec, nsec = head.added
        self.assertTrue(before <= sec * 10**9 + nsec <= after)
        self.assertEqual(self.q.head(), head)
        self.assertEqual(self.q.count(), 2)
        self.assertEqual(self.q.remove(), [b'first'])
        second = self.q.head()
        self.assertNotEqual(second.id, head.id)
        self.assertGreaterEqual(second.added, head.added)
        self.q.remove()
        self.assertIsNone(self.q.head())
        self.q.close()
        with self.assertRaises(ShareException):
            self.q.head()
        self.q = SharedQueue(self.name, SQMode.READWRITE)

    def test_receive_buffer_is_per_thread(self):
        main_buf = self.q.buff
        seen = []
        t = threading.Thread(target=lambda: seen.append(self.q.buff))
        t.start()
        t.join()
        self.assertIsNot(seen[0], main_buf)


class QueueTest(unittest.TestCase):

    def test_roundtrip_objects(self):
        q = Queue()
        items = [1, 'two', b'three', {'four': [4.0]}, None, (5,)]
        for item in items:
            q.put(item)
        self.assertEqual(q.qsize(), len(items))
        self.assertEqual([q.get() for _ in items], items)
        self.assertTrue(q.empty())

    def test_full_and_empty_exceptions(self):
        q = Queue(2)
        q.put_nowait(1)
        q.put(2)
        self.assertTrue(q.full())
        with self.assertRaises(queue.Full):
            q.put_nowait(3)
        t = time.monotonic()
        with self.assertRaises(queue.Full):
            q.put(3, timeout=0.25)
        self.assertGreaterEqual(time.monotonic() - t, 0.24)
        q.get(), q.get()
        with self.assertRaises(queue.Empty):
            q.get_nowait()
        t = time.monotonic()
        with self.assertRaises(queue.Empty):
            q.get(timeout=0.25)
        self.assertGreaterEqual(time.monotonic() - t, 0.24)
        with self.assertRaises(queue.Empty):
            q.get(False)

    def test_negative_timeout(self):
        with self.assertRaises(ValueError):
            Queue().get(timeout=-1)

    def test_closed_queue_raises_value_error(self):
        q = Queue()
        q.close()
        q.close()
        q.join_thread()
        q.cancel_join_thread()
        with self.assertRaises(ValueError):
            q.put(1)
        with self.assertRaises(ValueError):
            q.get()

    def test_blocking_get_wakes_on_put_from_thread(self):
        q = Queue()
        threading.Timer(0.3, q.put, args=('late',)).start()
        self.assertEqual(q.get(timeout=5), 'late')

    def test_many_threads(self):
        q = Queue(50)
        results = []
        lock = threading.Lock()

        def consume():
            while True:
                item = q.get()
                if item is None:
                    return
                with lock:
                    results.append(item)

        consumers = [threading.Thread(target=consume) for _ in range(4)]
        for t in consumers:
            t.start()
        producers = [threading.Thread(target=_produce, args=(q, i * 1000, 500))
                     for i in range(4)]
        for t in producers:
            t.start()
        for t in producers:
            t.join()
        for _ in consumers:
            q.put(None)
        for t in consumers:
            t.join()
        expected = [i * 1000 + j for i in range(4) for j in range(500)]
        self.assertEqual(sorted(results), expected)

    def test_owner_destroys_on_collect(self):
        q = Queue()
        name = q.name
        self.assertTrue(shm_exists(name))
        del q
        self.assertFalse(shm_exists(name))

    def test_pickle_reopens_in_same_process(self):
        q = Queue()
        q2 = pickle.loads(pickle.dumps(q))
        q.put('hello')
        self.assertEqual(q2.get(), 'hello')
        q2.close()                # non-owner close leaves the queue alive
        self.assertTrue(shm_exists(q.name))

    def test_simple_queue(self):
        q = SimpleQueue()
        q.put([1, 2])
        self.assertFalse(q.empty())
        self.assertEqual(q.get(), [1, 2])
        self.assertTrue(q.empty())


class MultiprocessTest(unittest.TestCase):

    def _run_echo(self, method):
        ctx = mp.get_context(method)
        inq, outq = Queue(), Queue()
        p = ctx.Process(target=_echo, args=(inq, outq))
        p.start()
        for i in range(100):
            inq.put(i)
        inq.put(None)
        got = [outq.get(timeout=10) for _ in range(100)]
        p.join(10)
        self.assertEqual(p.exitcode, 0)
        self.assertEqual(got, [('echo', i) for i in range(100)])
        # child exit must not destroy the parent's queue
        self.assertTrue(shm_exists(inq.name))

    def test_fork(self):
        self._run_echo('fork')

    def test_spawn(self):
        self._run_echo('spawn')

    def test_forkserver(self):
        self._run_echo('forkserver')

    def test_many_producers(self):
        ctx = mp.get_context('spawn')
        q = Queue(20)
        procs = [ctx.Process(target=_produce, args=(q, i * 1000, 200))
                 for i in range(4)]
        for p in procs:
            p.start()
        got = sorted(q.get(timeout=10) for _ in range(800))
        for p in procs:
            p.join(10)
        self.assertEqual(got, [i * 1000 + j for i in range(4) for j in range(200)])

    def _child(self, code):
        env = dict(os.environ)
        return subprocess.Popen([sys.executable, '-c', code], env=env,
                                stdout=subprocess.PIPE, text=True)

    def test_owner_crash_is_cleaned_by_resource_tracker(self):
        p = self._child(
            'import os, sys, pyshr\n'
            'q = pyshr.Queue()\n'
            'print(q.name, flush=True)\n'
            'os.kill(os.getpid(), 9)\n')
        name = p.stdout.readline().strip()
        p.communicate(timeout=10)
        self.assertEqual(p.returncode, -signal.SIGKILL)
        deadline = time.monotonic() + 10
        while shm_exists(name) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(shm_exists(name))

    def test_blocked_get_is_interruptible(self):
        p = self._child(
            'import pyshr\n'
            'q = pyshr.Queue()\n'
            'print(q.name, flush=True)\n'
            'try:\n'
            '    q.get()\n'
            'except KeyboardInterrupt:\n'
            '    print("interrupted", flush=True)\n')
        name = p.stdout.readline().strip()
        time.sleep(0.3)
        p.send_signal(signal.SIGINT)
        out, _ = p.communicate(timeout=5)
        self.assertEqual(out.strip(), 'interrupted')
        self.assertFalse(shm_exists(name))


if __name__ == '__main__':
    unittest.main()
