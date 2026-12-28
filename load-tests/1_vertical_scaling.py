"""
TEST 1 - VERTICAL SCALING (memoria 256 / 512 / 1024 / 1769 MiB)

Carico baseline FISSO. La memoria si cambia DALL'ESTERNO, non da qui.

Procedura:
  1) imposta la memoria della Lambda:
       aws lambda update-function-configuration --function-name <FN> --memory-size 256
  2) lancia questo test (carico costante e modesto, una sola classe)
  3) ripeti per 512, 1024, 1769
  4) confronta la Duration media (CloudWatch) tra le memorie

Esempio:
  IMAGE_CLASS=medium TEST_ID=vscale_256 \
  locust -f 1_vertical_scaling.py --headless --host $URL -u 10 -r 2 -t 10m --csv vscale_256

Cosa guardare: Duration avg e p99 (CloudWatch) in funzione della memoria.
"""
from common import ImageUser  # noqa: F401
