import threading
from collections import defaultdict


class RequestMetrics:
    """Agregador simples de metricas de request em memoria."""

    def __init__(self):
        self._lock = threading.Lock()
        self.total_requests = 0
        self.total_errors = 0
        self.path_counts = defaultdict(int)
        self.status_counts = defaultdict(int)
        self.max_latency_ms = 0

    def observe(self, path: str, status: int, duration_ms: int):
        with self._lock:
            self.total_requests += 1
            self.path_counts[path] += 1
            self.status_counts[str(status)] += 1
            if status >= 500:
                self.total_errors += 1
            if duration_ms > self.max_latency_ms:
                self.max_latency_ms = duration_ms

    def snapshot(self):
        with self._lock:
            return {
                'total_requests': self.total_requests,
                'total_errors': self.total_errors,
                'max_latency_ms': self.max_latency_ms,
                'status_counts': dict(self.status_counts),
                'top_paths': sorted(
                    ({'path': p, 'count': c} for p, c in self.path_counts.items()),
                    key=lambda x: x['count'],
                    reverse=True
                )[:20]
            }
