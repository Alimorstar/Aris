"""阶段 1b 自测：store / logbus 的**缺陷回归**用例。

和 `test_stage1.py` 分开放 —— 那个文件归别的 worker，本文件专门盯下面这几条
已实跑复现过的缺陷：

  - #2 并发保存同一条链共用 `.tmp` → 大量 `[WinError 32]` + 丢更新
  - #3 `tail(level=<未知>)` 不过滤，静默返回全部级别
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from aris2.errors import SchemaError
from aris2.logbus import LEVELS, LogBus
from aris2.models import Chain, Node, Task
from aris2.store import ChainStore


# --------------------------------------------------------------------------- 夹具

def make_chain(cid: str = "chain-1", name: str = "测试链") -> Chain:
    return Chain(
        id=cid,
        name=name,
        tasks=[Task(id="t1", name="任务一", nodes=[Node(id="n1", name="节点一")])],
    )


class StoreCase(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name) / "chains"
        self.store = ChainStore(self.root)
        self.store.ensure()


# --------------------------------------------------------------------------- #2 并发保存

class ConcurrentSaveTest(StoreCase):
    """#2：两个线程同时保存同一条链时，一个还在写 tmp，另一个就 os.replace 撞
    ``[WinError 32] 另一个程序正在使用此文件``，抛 SchemaError，next_run 写丢。"""

    THREADS = 6
    ROUNDS = 30

    def test_concurrent_save_same_chain_never_fails(self):
        chain = make_chain()
        self.store.save(chain)

        errors: list = []
        barrier = threading.Barrier(self.THREADS)

        def worker(idx: int) -> None:
            # 每个线程各自持有一份副本（模拟节点里 chain.update / set_next_run）
            mine = make_chain()
            barrier.wait()
            for i in range(self.ROUNDS):
                mine.name = "线程%d-第%d次" % (idx, i)
                try:
                    self.store.save(mine)
                except Exception as exc:  # noqa: BLE001
                    errors.append("%s: %s" % (type(exc).__name__, exc))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(self.THREADS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)

        self.assertEqual(errors, [], "并发保存不该有任何一次失败")
        self.assertEqual(len(errors), 0)
        # 180 次保存全部成功，磁盘上还是一条合法可读的链
        loaded = self.store.load(chain.id)
        self.assertEqual(loaded.id, "chain-1")
        self.assertTrue(loaded.name.startswith("线程"))
        # 原子替换不该留下任何 .tmp
        leftovers = [p.name for p in self.root.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_concurrent_save_different_chains(self):
        errors: list = []
        barrier = threading.Barrier(4)

        def worker(idx: int) -> None:
            mine = make_chain(cid="chain-%d" % idx, name="链%d" % idx)
            barrier.wait()
            for i in range(20):
                mine.name = "链%d-%d" % (idx, i)
                try:
                    self.store.save(mine)
                except Exception as exc:  # noqa: BLE001
                    errors.append("%s: %s" % (type(exc).__name__, exc))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)

        self.assertEqual(errors, [])
        chains, load_errors = self.store.load_all()
        self.assertEqual(load_errors, [])
        self.assertEqual(sorted(chains), ["chain-0", "chain-1", "chain-2", "chain-3"])

    def test_two_store_instances_same_root_are_serialized(self):
        """同目录的两个 ChainStore 实例也共用一把写锁（锁按目录分）。"""
        other = ChainStore(self.root)
        chain = make_chain()
        self.store.save(chain)

        errors: list = []
        barrier = threading.Barrier(2)

        def worker(store: ChainStore, tag: str) -> None:
            mine = make_chain()
            barrier.wait()
            for i in range(40):
                mine.name = "%s-%d" % (tag, i)
                try:
                    store.save(mine)
                except Exception as exc:  # noqa: BLE001
                    errors.append("%s: %s" % (type(exc).__name__, exc))

        threads = [
            threading.Thread(target=worker, args=(self.store, "a")),
            threading.Thread(target=worker, args=(other, "b")),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)

        self.assertEqual(errors, [])
        self.assertEqual(self.store.load("chain-1").id, "chain-1")

    def test_tmp_name_is_not_shared(self):
        """tmp 名带 pid + 随机后缀 —— 并发时不可能撞同一个 tmp 路径。

        直接验证：保存期间在目录里能观察到**唯一**的中间文件名，且不是固定的
        ``<chain_id>.json.tmp``。
        """
        chain = make_chain()
        self.store.save(chain)
        target = self.store.path_for(chain.id)

        seen = []
        real_write = Path.write_text

        def spy(self_path, *a, **kw):
            if str(self_path).endswith(".tmp"):
                seen.append(self_path.name)
            return real_write(self_path, *a, **kw)

        Path.write_text = spy
        try:
            self.store.save(make_chain())
        finally:
            Path.write_text = real_write

        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0], target.name + ".tmp")
        self.assertTrue(seen[0].endswith(".tmp"))
        self.assertTrue(seen[0].startswith(target.name + "."))

    def test_failed_save_leaves_no_tmp(self):
        """写不进去时也要清掉 tmp，不给目录留垃圾。"""
        chain = make_chain()
        self.store.save(chain)
        # 把目标换成目录 → os.replace 必然失败
        target = self.store.path_for(chain.id)
        target.unlink()
        target.mkdir()

        with self.assertRaises(SchemaError):
            self.store.save(make_chain())
        leftovers = [p.name for p in self.root.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])


# --------------------------------------------------------------------------- #3 tail(level=...)

class TailLevelTest(unittest.TestCase):
    """#3：`tail(level=<未知>)` 原来让 `want_rank` 变 None，等于不过滤，
    把 debug 也一起返回 —— 调用方以为过滤生效了。"""

    def setUp(self):
        self.bus = LogBus(level="debug")
        self.bus.debug("d")
        self.bus.info("i")
        self.bus.warn("w")
        self.bus.error("e")

    def test_unknown_level_raises(self):
        with self.assertRaises(ValueError) as ctx:
            self.bus.tail(level="bogus")
        self.assertIn("bogus", str(ctx.exception))
        # 消息要说清合法值
        for name in LEVELS:
            self.assertIn(name, str(ctx.exception))

    def test_uppercase_level_raises(self):
        """大写不是合法值 —— 不能「宽容」成不过滤。"""
        with self.assertRaises(ValueError):
            self.bus.tail(level="WARNING")
        with self.assertRaises(ValueError):
            self.bus.tail(level="Warn")

    def test_empty_string_level_raises(self):
        with self.assertRaises(ValueError):
            self.bus.tail(level="")

    def test_unknown_level_raises_even_with_zero_limit(self):
        with self.assertRaises(ValueError):
            self.bus.tail(n=0, level="bogus")

    def test_valid_levels_still_filter(self):
        self.assertEqual([r.msg for r in self.bus.tail(level="debug")], ["d", "i", "w", "e"])
        self.assertEqual([r.msg for r in self.bus.tail(level="info")], ["i", "w", "e"])
        self.assertEqual([r.msg for r in self.bus.tail(level="warn")], ["w", "e"])
        self.assertEqual([r.msg for r in self.bus.tail(level="error")], ["e"])

    def test_none_level_returns_everything(self):
        self.assertEqual([r.msg for r in self.bus.tail(level=None)], ["d", "i", "w", "e"])
        self.assertEqual([r.msg for r in self.bus.tail()], ["d", "i", "w", "e"])

    def test_other_filters_still_work(self):
        self.bus.info("带链", chain_id="c1")
        self.assertEqual([r.msg for r in self.bus.tail(chain_id="c1")], ["带链"])
        self.assertEqual([r.msg for r in self.bus.tail(chain_id="c1", level="warn")], [])


if __name__ == "__main__":
    unittest.main()
