"""
common.py - codice condiviso da tutti i test Locust.

Ogni test manda all'API Gateway una richiesta tipo:
    {"key": "img_3.jpg", "image_class": "medium", "test_id": "..."}
La Lambda ricostruisce la chiave S3 "medium/img_3.jpg", scarica l'immagine,
la elabora e risponde. Nel curl viaggia solo il NOME, non l'immagine.

Le immagini devono stare nel bucket di input dentro le cartelle:
    small/   medium/   large/

Configurazione via variabili d'ambiente (con default):
    INPUT_BUCKET   nome del bucket di input
    ROUTE          path dell'API Gateway (default /process)
    IMAGE_CLASS    small | medium | large | mix   (default mix)
    TEST_ID        etichetta dell'esperimento (finisce nei log e nelle key di output)
    RPS_PER_USER   richieste al secondo per utente (default 1)
                   -> richieste/sec totali = numero utenti * RPS_PER_USER
"""

import os
import random
import boto3
from locust import HttpUser, task, constant_throughput

INPUT_BUCKET = os.environ.get("INPUT_BUCKET", "your-input-bucket")
ROUTE = os.environ.get("ROUTE", "/process")
IMAGE_CLASS = os.environ.get("IMAGE_CLASS", "mix").lower()
TEST_ID = os.environ.get("TEST_ID", "manual")
RPS_PER_USER = float(os.environ.get("RPS_PER_USER", "1"))

CLASSES = ["small", "medium", "large"]


def _discover_keys():
    """Elenca una volta sola i nomi dei file presenti in ogni cartella S3."""
    s3 = boto3.client("s3")
    keys = {}
    paginator = s3.get_paginator("list_objects_v2")
    for cls in CLASSES:
        prefix = cls + "/"
        names = []
        for page in paginator.paginate(Bucket=INPUT_BUCKET, Prefix=prefix):
            for obj in page.get("Contents", []):
                k = obj["Key"]
                if k.endswith("/"):
                    continue
                # chiave RELATIVA: la Lambda rifiuta key che iniziano con la classe
                names.append(k[len(prefix):])
        keys[cls] = names
    return keys


try:
    KEYS = _discover_keys()
    for c in CLASSES:
        print(f"[common] {c}: {len(KEYS[c])} immagini in s3://{INPUT_BUCKET}/{c}/")
    if all(len(KEYS[c]) == 0 for c in CLASSES):
        raise RuntimeError(
            "Nessuna immagine trovata. Controlla INPUT_BUCKET e che esistano "
            "le cartelle small/ medium/ large/ con dentro i file."
        )
except Exception as e:
    raise RuntimeError(f"[common] Impossibile elencare le immagini su S3: {e}")


def pick_class():
    if IMAGE_CLASS == "mix":
        return random.choice(["small", "medium", "medium", "large", "large"])
    return IMAGE_CLASS


class ImageUser(HttpUser):
    wait_time = constant_throughput(RPS_PER_USER)

    @task
    def process(self):
        cls = pick_class()
        if not KEYS[cls]:
            return
        key = random.choice(KEYS[cls])
        payload = {"key": key, "image_class": cls, "test_id": TEST_ID}
        # name=cls -> Locust separa le statistiche per dimensione
        with self.client.post(ROUTE, json=payload, name=cls, catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"HTTP {r.status_code}: {r.text[:150]}")
