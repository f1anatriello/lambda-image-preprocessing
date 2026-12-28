"""
TEST 2 - SENSIBILITA' ALLA DIMENSIONE (small 0.42MB / medium 1.8MB / large 7.1MB)

Stesso carico, si cambia la CLASSE di immagine. Memoria fissa.
Esegui 3 volte, una per classe:
  IMAGE_CLASS=small  TEST_ID=size_small  locust -f 2_sensibilita_dimensione.py --headless --host $URL -u 10 -r 2 -t 10m --csv size_small
  IMAGE_CLASS=medium TEST_ID=size_medium locust -f 2_sensibilita_dimensione.py --headless --host $URL -u 10 -r 2 -t 10m --csv size_medium
  IMAGE_CLASS=large  TEST_ID=size_large  locust -f 2_sensibilita_dimensione.py --headless --host $URL -u 10 -r 2 -t 10m --csv size_large

Cosa guardare: Duration (CloudWatch) per classe + response time (Locust, colonna 'Name').
"""
from common import ImageUser  # noqa: F401
