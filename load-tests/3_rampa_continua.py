"""
TEST 3 - RAMPA CONTINUA (Warm-up -> Ramp-up -> Steady -> Ramp-down)

Il carico sale e scende secondo la forma qui sotto (durata totale ~20 min).
  TEST_ID=rampa01 locust -f 3_rampa_continua.py --headless --host $URL --csv rampa01

Cosa guardare: ConcurrentExecutions nel tempo (CloudWatch), throughput
(Invocations/periodo), percentili response time (Locust p50/p95/p99).
"""
from locust import LoadTestShape
from common import ImageUser  # noqa: F401


class RampShape(LoadTestShape):
    # (secondo di fine stage, utenti target, spawn rate)
    stages = [
        {"end": 120,  "users": 5,  "rate": 5},   # warm-up
        {"end": 720,  "users": 40, "rate": 2},   # ramp-up graduale fino a 40
        {"end": 1020, "users": 40, "rate": 5},   # steady
        {"end": 1200, "users": 5,  "rate": 5},   # ramp-down (osserva lo scale-in)
    ]

    def tick(self):
        t = self.get_run_time()
        for s in self.stages:
            if t < s["end"]:
                return (s["users"], s["rate"])
        return None
