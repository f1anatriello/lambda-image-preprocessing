"""
TEST 6 - DISPONIBILITA' / TROVA-IL-LIMITE

Aumenta il carico A GRADINI. Osserva su CloudWatch quando compaiono i Throttles:
il gradino in cui iniziano e' il tetto di concorrenza del tuo account -> stai sotto.
  TEST_ID=limit01 locust -f 6_disponibilita.py --headless --host $URL --csv limit01

Disponibilita' = 1 - Throttles / (Invocations + Throttles).

ATTENZIONE: e' il test piu' aggressivo. Imposta prima una reserved concurrency
come valvola di sicurezza (vedi README) e non alzare max_users oltre ~50.
"""
from locust import LoadTestShape
from common import ImageUser  # noqa: F401


class StepShape(LoadTestShape):
    step_users = 5      # +5 utenti a ogni gradino
    step_time = 120     # ogni gradino dura 2 minuti
    max_users = 50      # tetto di sicurezza: NON superare senza sapere il limite
    spawn_rate = 5

    def tick(self):
        t = self.get_run_time()
        step = int(t // self.step_time) + 1
        users = step * self.step_users
        if users > self.max_users:
            return None  # raggiunto il tetto -> fine test
        return (users, self.spawn_rate)
