"""
TEST 4 - BURSTY (picchi improvvisi)

Carico basso interrotto da picchi netti: mette alla prova lo scale-out rapido.
  TEST_ID=burst01 locust -f 4_bursty.py --headless --host $URL --csv burst01

Cosa guardare: ConcurrentExecutions e Throttles (CloudWatch), coda di latenza
(p99/p100 in Locust subito dopo il picco).
"""
from locust import LoadTestShape
from common import ImageUser  # noqa: F401


class BurstShape(LoadTestShape):
    stages = [
        {"end": 120, "users": 8,  "rate": 8},
        {"end": 240, "users": 40, "rate": 40},   # picco improvviso
        {"end": 420, "users": 8,  "rate": 8},
        {"end": 540, "users": 40, "rate": 40},   # secondo picco
        {"end": 720, "users": 8,  "rate": 8},
    ]

    def tick(self):
        t = self.get_run_time()
        for s in self.stages:
            if t < s["end"]:
                return (s["users"], s["rate"])
        return None
