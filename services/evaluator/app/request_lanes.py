"""Bounded Evaluator HTTP admission; analytics never take the ingestion lock."""
from http.server import ThreadingHTTPServer
from threading import BoundedSemaphore, Lock, Condition
from collections import deque
from contextlib import contextmanager

# The socket cap bounds parsing threads as well as handlers. In normal service
# traffic, admitted read work (1 expensive + 2 ordinary) leaves room for POSTs.
MAX_CONNECTIONS = 16
MAX_INGEST_PENDING = 4
HEAVY_PREFIXES = ("/performance/", "/strategy-analytics/", "/analytics/")

_connection_slots = BoundedSemaphore(MAX_CONNECTIONS)
_heavy_slots = BoundedSemaphore(1)
_read_slots = BoundedSemaphore(2)
_ingest_slots = BoundedSemaphore(MAX_INGEST_PENDING)
_ingest_condition = Condition()
_ingest_queue = deque()
_guardian_refresh_slot = BoundedSemaphore(1)
_stats_lock = Lock()
_stats = {"heavy_active": 0, "read_active": 0, "ingest_pending": 0,
          "ingest_active": 0, "read_rejected": 0, "ingest_rejected": 0,
          "connection_rejected": 0}

def change_stat(key, count):
    with _stats_lock:
        _stats[key] += count

def lane_status():
    with _stats_lock:
        return {"mode": "dp1c_bounded_read_ingest_lanes", **_stats,
                "heavy_limit": 1, "read_limit": 2, "ingest_limit": 1,
                "ingest_pending_limit": MAX_INGEST_PENDING,
                "connection_limit": MAX_CONNECTIONS}

@contextmanager
def read_lane(path):
    heavy = path != "/performance/v2/calendar" and path.startswith(HEAVY_PREFIXES)
    slot = _heavy_slots if heavy else _read_slots
    key = "heavy_active" if heavy else "read_active"
    admitted = slot.acquire(blocking=False)
    if admitted:
        change_stat(key, 1)
    else:
        change_stat("read_rejected", 1)
    try:
        yield admitted
    finally:
        if admitted:
            change_stat(key, -1)
            slot.release()

@contextmanager
def ingest_lane():
    admitted = _ingest_slots.acquire(blocking=False)
    if admitted:
        change_stat("ingest_pending", 1)
    else:
        change_stat("ingest_rejected", 1)
    try:
        yield admitted
    finally:
        if admitted:
            change_stat("ingest_pending", -1)
            _ingest_slots.release()

@contextmanager
def serial_ingest():
    # Serialized FIFO of fully parsed POSTs. Cross-client network arrival
    # order itself is not guaranteed; ingestion logic remains unchanged.
    ticket = object()
    with _ingest_condition:
        _ingest_queue.append(ticket)
        _ingest_condition.wait_for(lambda: _ingest_queue[0] is ticket)
    change_stat("ingest_active", 1)
    try:
        yield
    finally:
        change_stat("ingest_active", -1)
        with _ingest_condition:
            _ingest_queue.popleft()
            _ingest_condition.notify_all()

@contextmanager
def guardian_refresh_lane(required):
    # Legacy overview and refresh=true reads can trigger Guardian MTM.
    # Keep those calls serialized from this Evaluator, without sharing
    # the ingestion queue or changing Guardian itself.
    admitted = not required or _guardian_refresh_slot.acquire(blocking=False)
    if not admitted:
        change_stat("read_rejected", 1)
    try:
        yield admitted
    finally:
        if required and admitted:
            _guardian_refresh_slot.release()

class BoundedEvaluatorServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def process_request(self, request, client_address):
        if not _connection_slots.acquire(blocking=False):
            change_stat("connection_rejected", 1)
            # Reject instead of growing an unbounded socket/thread queue.
            try:
                request.settimeout(0.25)
                body = b'{"ok":false,"error":"evaluator_connection_limit"}'
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\n"
                                b"Connection: close\r\nContent-Type: application/json\r\n"
                                b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            # Bound stalled header/body reads and stalled client writes.
            request.settimeout(15)
            super().process_request(request, client_address)
        except BaseException:
            _connection_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            _connection_slots.release()
