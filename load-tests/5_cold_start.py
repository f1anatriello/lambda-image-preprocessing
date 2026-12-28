"""
TEST 5 - COLD START

Prima lascia la funzione INATTIVA ~10-15 min (cosi' scala a zero). Poi lancia
una raffica simultanea: ogni utente fa UNA sola richiesta. Gli ambienti nuovi
creati da AWS sono 'cold' -> vedi Init Duration e cold_start=true.
  TEST_ID=cold01 locust -f 5_cold_start.py --headless --host $URL -u 15 -r 15 -t 60s --csv cold01

Cosa guardare:
  - Init Duration (CloudWatch Logs Insights, query nel README)
  - il campo cold_start nei log: confronta total_seconds tra cold e warm
"""
import os
import random
from locust import HttpUser, task, constant_pacing
from common import KEYS, ROUTE, pick_class

TEST_ID = os.environ.get("TEST_ID", "cold")


class ColdStartUser(HttpUser):
    # pacing enorme: ogni utente parte, fa UNA richiesta, poi non ne fa altre
    wait_time = constant_pacing(99999)

    @task
    def one_shot(self):
        cls = pick_class()
        if not KEYS[cls]:
            return
        key = random.choice(KEYS[cls])
        payload = {"key": key, "image_class": cls, "test_id": TEST_ID}
        with self.client.post(ROUTE, json=payload, name="cold", catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"HTTP {r.status_code}")
