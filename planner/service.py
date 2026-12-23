"""应用服务负责一次交互的读取、执行与原子提交，不依赖 HTTP。"""
from contextlib import contextmanager
from threading import BoundedSemaphore, Lock

from . import agent
from .interaction import InvalidAction, Message, apply_result, validate_action
from .storage import StaleSession, Store


class Busy(Exception):
    pass


class PlannerService:
    def __init__(self, store: Store, parallelism: int):
        self.store = store
        self.slots = BoundedSemaphore(parallelism)
        self.active = set()
        self.lock = Lock()

    @contextmanager
    def reserve(self, key):
        with self.lock:
            if key in self.active:
                raise Busy("正在处理这个会话的上一条请求，请稍后刷新。")
            if not self.slots.acquire(blocking=False):
                raise Busy("当前请求较多，请稍后重试。")
            self.active.add(key)
        try:
            yield
        finally:
            with self.lock:
                self.active.remove(key)
                self.slots.release()

    def respond(self, owner, sid, msg: Message, *, delta=False):
        with self.reserve((owner, sid)):
            previous = self.store.load(owner, sid, limit=5)
            if msg.version != previous["version"]:
                raise StaleSession
            validate_action(msg, previous)
            result = agent.turn(msg.text, previous, previous["history"], msg.action, msg.params)
            state, title, entry = apply_result(previous, msg, result)
            return self.store.commit(owner, sid, msg.version, state, title, entry, delta=delta)
