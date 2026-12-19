import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError

log = logging.getLogger(__name__)


class Scheduler:
    """单进程使用。队列仅负责唤醒，实际领取顺序由数据库决定。"""

    def __init__(self, runtime, parallel=None, ttl=None, interval=5):
        cfg = runtime.store.settings
        parallel = cfg.max_concurrent_runs if parallel is None else parallel
        ttl = cfg.queue_timeout_seconds if ttl is None else ttl
        if parallel < 1 or interval <= 0:
            raise ValueError("并发数和扫描间隔必须为正")
        self.runtime = runtime
        self.store = runtime.store
        self.slots = asyncio.Semaphore(parallel)
        self.lock = asyncio.Lock()
        self.workers = {}
        self.interval = interval
        self.ttl = ttl
        self.open = False
        self.submissions = set()

    async def __aenter__(self):
        if self.open:
            raise RuntimeError("调度器已启动")
        async with self.lock:
            for sid, rid in await self.store.pending(True, self.ttl):
                self.notify(sid, rid)
            self.open = True
            self.timer = asyncio.create_task(self.watch())
        return self

    async def __aexit__(self, *args):
        async with self.lock:
            self.open = False
            self.timer.cancel()
            tasks = [t for _, t in self.workers.values()] + list(self.submissions)
        await asyncio.gather(self.timer, *tasks, return_exceptions=True)

    async def submit(self, user, sid, text, key=None):
        async with self.lock:
            if not self.open:
                raise RuntimeError("调度器未启动")
            pending = asyncio.create_task(self.store.enqueue(user, sid, text, key))
            self.submissions.add(pending)
        try:
            rid = await pending
        finally:
            self.submissions.discard(pending)
        async with self.lock:
            if not self.open:
                return rid
            self.notify(sid, rid)
            return rid

    def notify(self, sid, rid):
        if sid not in self.workers:
            inbox = asyncio.Queue(maxsize=1)
            self.workers[sid] = (inbox, asyncio.create_task(self.consume(sid, inbox)))
        inbox, _ = self.workers[sid]
        if inbox.empty():
            inbox.put_nowait(rid)

    async def watch(self):
        while True:
            await asyncio.sleep(self.interval)
            try:
                waiting = await self.store.pending(False, self.ttl)
                async with self.lock:
                    if self.open:
                        for sid, rid in waiting:
                            self.notify(sid, rid)
            except SQLAlchemyError:
                log.error("扫描排队任务失败，将在下一周期重试")

    async def consume(self, sid, inbox):
        try:
            while True:
                async with self.slots:
                    async with self.lock:
                        if not self.open:
                            return
                        if not inbox.empty():
                            inbox.get_nowait()
                            inbox.task_done()
                    run = await self.store.claim(sid, self.ttl)
                    if not run:
                        async with self.lock:
                            # 查库期间可能收到新通知，不能把新任务留在旧队列。
                            if not inbox.empty():
                                continue
                            self.workers.pop(sid)
                            return
                    try:
                        await self.runtime.process(run)
                    except Exception:
                        await self.store.update(
                            run, status="FAILED", error="WORKER_ERROR"
                        )
        except SQLAlchemyError:
            log.error("数据库操作失败，请检查任务状态")
        finally:
            async with self.lock:
                if sid in self.workers and self.workers[sid][0] is inbox:
                    self.workers.pop(sid)

    async def idle(self):
        while self.workers:
            await asyncio.gather(*(t for _, t in list(self.workers.values())))
