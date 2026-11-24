"""Table sockets for plain ``TestCase`` tests, without an event loop.

``TableConsumer`` is a synchronous consumer. ``TableSockets`` builds it the
way Channels would, in the test's own thread: it shares the test's database
connection and transaction, so socket tests need no ``TransactionTestCase``
(which empties every table after each test) and can build their world once
in ``setUpTestData``.

What a consumer sends to the channel layer is delivered to the other test
sockets in the order it was sent, before a test reads a socket. Socket
actions and ``sockets.broadcasts()`` blocks commit like production code in
autocommit mode: an on-commit callback (the broadcasts of operations, views
and signals) runs when the outermost ``atomic()`` block that registered it
ends, or at once outside of one, although the test's own transaction stays
open.

Not covered here: the routing, ``AllowedHostsOriginValidator`` and real
concurrency (two sockets handling messages at the same time, locks).
Those tests keep the real ``WebsocketCommunicator`` on a
``TransactionTestCase``.
"""

import contextlib
import copy
import itertools
import json
import logging
import threading
from collections import defaultdict, deque

from channels.consumer import get_handler_name
from channels.exceptions import StopConsumer
from channels.layers import BaseChannelLayer, channel_layers
from django.db import DEFAULT_DB_ALIAS, connections, transaction

from apps.table.consumers import TableConsumer


class SyncChannelLayer(BaseChannelLayer):
    """A channel layer that only queues: ``TableSockets`` delivers."""

    extensions = ["groups"]

    def __init__(self):
        super().__init__()
        self.groups = defaultdict(list)
        self.queue = deque()
        self._names = itertools.count(1)

    async def new_channel(self, prefix="specific."):
        return f"{prefix}test!{next(self._names)}"

    async def send(self, channel, message):
        self.queue.append((channel, message))

    async def group_add(self, group, channel):
        if channel not in self.groups[group]:
            self.groups[group].append(channel)

    async def group_discard(self, group, channel):
        if channel in self.groups[group]:
            self.groups[group].remove(channel)

    async def group_send(self, group, message):
        for channel in list(self.groups[group]):
            # A real layer serializes: every receiver gets its own copy.
            self.queue.append((channel, copy.deepcopy(message)))

    async def receive(self, channel):
        raise NotImplementedError("TableSockets delivers the messages")

    async def flush(self):
        self.groups.clear()
        self.queue.clear()


logger = logging.getLogger(__name__)
_committing = threading.local()


def _run_callback(func, robust):
    if not robust:
        func()
        return
    try:
        func()
    except Exception as e:
        logger.exception("Error calling %s in on_commit() (%s).", func, e)


@contextlib.contextmanager
def commits_like_production(using=DEFAULT_DB_ALIAS):
    """Treat the transaction the block starts in as autocommit mode.

    Inside a ``TestCase`` every ``atomic()`` block is a savepoint and its
    on-commit callbacks wait for the test's transaction, which never commits.
    Here a callback runs once the outermost block of the code under test
    exits, and at once when registered outside of any: in the order
    production runs them, so a consumer's reply still comes after the
    broadcasts its change committed.
    """
    if getattr(_committing, "active", False):
        yield
        return
    connection = connections[using]
    base = len(connection.atomic_blocks)
    original_exit = transaction.Atomic.__exit__
    original_on_commit = connection.on_commit

    def on_commit(func, robust=False):
        if len(connection.atomic_blocks) == base:
            _run_callback(func, robust)
        else:
            original_on_commit(func, robust=robust)

    def exit_(atomic, exc_type, exc_value, traceback):
        start = len(connection.run_on_commit)
        if len(connection.atomic_blocks) == base + 1:
            start = atomic._phasesix_start
        result = original_exit(atomic, exc_type, exc_value, traceback)
        if len(connection.atomic_blocks) == base:
            pending = connection.run_on_commit[start:]
            del connection.run_on_commit[start:]
            if exc_type is None:
                for _sids, func, robust in pending:
                    _run_callback(func, robust)
        return result

    original_enter = transaction.Atomic.__enter__

    def enter(atomic):
        if len(connection.atomic_blocks) == base:
            atomic._phasesix_start = len(connection.run_on_commit)
        return original_enter(atomic)

    _committing.active = True
    connection.on_commit = on_commit
    transaction.Atomic.__enter__ = enter
    transaction.Atomic.__exit__ = exit_
    try:
        yield
    finally:
        transaction.Atomic.__enter__ = original_enter
        transaction.Atomic.__exit__ = original_exit
        del connection.on_commit
        _committing.active = False


class TableSockets:
    """The test sockets of one test and the channel layer between them.

    ``TableSocketTestMixin`` creates one as ``self.sockets`` for each test.
    """

    def __init__(self):
        self.layer = SyncChannelLayer()
        self.by_channel = {}

    def install(self):
        """Make the layer the default one, also for ``get_channel_layer()``."""
        self._previous = channel_layers.backends.get("default")
        channel_layers.set("default", self.layer)

    def uninstall(self):
        for socket in list(self.by_channel.values()):
            if not socket.gone:
                socket.disconnect()
        if self._previous is None:
            channel_layers.backends.pop("default", None)
        else:
            channel_layers.set("default", self._previous)

    def open(self, table, user, language=b"en", headers=(), query_string=b""):
        """A socket of ``user`` on ``table``, not connected yet."""
        return TableSocket(self, table, user, language, headers, query_string)

    @contextlib.contextmanager
    def broadcasts(self):
        """Run what the block registers on commit (a view's broadcast) and
        deliver it."""
        with commits_like_production():
            yield
        self.deliver()

    def deliver(self):
        """Hand every queued layer message to its socket's consumer."""
        while self.layer.queue:
            channel, message = self.layer.queue.popleft()
            socket = self.by_channel.get(channel)
            if socket is not None and not socket.gone:
                socket._call(
                    getattr(socket.consumer, get_handler_name(message)), message
                )


class TableSocket:
    """A client of ``TableConsumer``, with the methods of Channels'
    ``WebsocketCommunicator`` (and ``apps.table.tests.utils``' subclass),
    but synchronous.

    It skips ``presence`` messages unless ``keep_presence`` is set and the
    ``protocol`` message that opens every connection unless
    ``keep_protocol`` is set.
    """

    keep_presence = False
    keep_protocol = False

    def __init__(self, sockets, table, user, language, headers, query_string):
        self.sockets = sockets
        self.output = deque()
        self.gone = False
        consumer = TableConsumer()
        consumer.scope = {
            "type": "websocket",
            "path": f"/ws/table/{table.pk}/",
            "query_string": query_string,
            "headers": [(b"origin", b"http://testserver")]
            + ([(b"accept-language", language)] if language else [])
            + list(headers),
            "subprotocols": [],
            "user": user,
            "url_route": {"args": (), "kwargs": {"table_id": table.pk}},
        }
        consumer.channel_layer = sockets.layer
        consumer.channel_name = f"specific.test!{len(sockets.by_channel) + 1}"
        consumer.base_send = self.output.append
        self.consumer = consumer
        sockets.by_channel[consumer.channel_name] = self

    @property
    def scope(self):
        """The consumer's scope; change it before ``connect()``."""
        return self.consumer.scope

    def _call(self, handler, message):
        try:
            with commits_like_production():
                handler(message)
        except StopConsumer:
            self.gone = True
        self.sockets.deliver()

    # The communicator's API

    def connect(self, timeout=None):
        """``(True, subprotocol)`` once accepted, ``(False, code)`` if closed."""
        self._call(self.consumer.websocket_connect, {"type": "websocket.connect"})
        first = self.output.popleft()
        if first["type"] == "websocket.close":
            return False, first.get("code", 1000)
        return True, first.get("subprotocol")

    def send_to(self, text_data=None, bytes_data=None):
        message = {"type": "websocket.receive"}
        if text_data is not None:
            message["text"] = text_data
        if bytes_data is not None:
            message["bytes"] = bytes_data
        self._call(self.consumer.websocket_receive, message)

    def send_json_to(self, data):
        self.send_to(text_data=json.dumps(data))

    def _skipped(self, output):
        if output.get("type") != "websocket.send":
            return False
        text = output.get("text", "")
        if not self.keep_protocol and text.startswith('{"type": "protocol"'):
            return True
        return not self.keep_presence and text.startswith('{"type": "presence"')

    def _drop_skipped(self):
        while self.output and self._skipped(self.output[0]):
            self.output.popleft()

    def receive_output(self, timeout=None):
        """The next raw ASGI message (``websocket.send``, ``websocket.close``)."""
        self.sockets.deliver()
        if not self.output:
            raise AssertionError("the socket got nothing")
        return self.output.popleft()

    def receive_from(self, timeout=None):
        self.sockets.deliver()
        self._drop_skipped()
        output = self.receive_output()
        if output["type"] != "websocket.send":
            raise AssertionError(f"expected a websocket.send, got {output}")
        return output.get("text") if "text" in output else output["bytes"]

    def receive_json_from(self, timeout=None):
        return json.loads(self.receive_from())

    def receive_nothing(self, timeout=None, interval=None):
        """Whether the socket got nothing (but skipped messages)."""
        self.sockets.deliver()
        self._drop_skipped()
        return not self.output

    def receive_all(self):
        """Every message the socket got, as JSON, skipped ones left out."""
        messages = []
        while not self.receive_nothing():
            messages.append(self.receive_json_from())
        return messages

    def handled(self):
        """Compatibility with the asynchronous tests: a socket action here is
        handled when the call returns."""
        self.sockets.deliver()

    def disconnect(self, code=1000, timeout=None):
        if not self.gone:
            self._call(
                self.consumer.websocket_disconnect,
                {"type": "websocket.disconnect", "code": code},
            )
            self.gone = True


class TableSocketTestMixin:
    """``self.sockets`` (``TableSockets``) for a ``TestCase``, and ``join()``.

    Sockets still open at the end of a test are disconnected.
    """

    def setUp(self):
        super().setUp()
        self.sockets = TableSockets()
        self.sockets.install()
        self.addCleanup(self.sockets.uninstall)

    def join(self, user, table=None, language=b"en", **kwargs):
        """A connected socket of ``user`` that got its state message."""
        socket = self.sockets.open(table or self.table, user, language, **kwargs)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        self.assertEqual(socket.receive_json_from()["type"], "state")
        return socket


def receive_until(socket, until, timeout=None):
    """The messages ``socket`` got until ``until(messages)`` holds, then the
    rest it got (``apps.table.tests.utils.has_message`` builds ``until``)."""
    messages = []
    while not until(messages):
        messages.append(socket.receive_json_from())
    return messages + socket.receive_all()
