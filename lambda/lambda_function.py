import base64
import binascii
import io
import json
import os
import re
import time

import boto3
import numpy as np
from botocore.exceptions import ClientError
from PIL import Image, ImageFilter, ImageEnhance, ImageOps, UnidentifiedImageError


# ===========================================================================
# INIZIALIZZAZIONE GLOBALE
# ===========================================================================

# Il client S3 viene creato fuori dal lambda_handler.
#
# Quando AWS riutilizza lo stesso ambiente Lambda per più invocazioni,
# può essere riutilizzato anche questo client, evitando di ricrearlo
# per ogni richiesta.
s3 = boto3.client("s3")


# I bucket vengono configurati tramite variabili d'ambiente:
#
# INPUT_BUCKET:
#   bucket contenente le cartelle small/, medium/ e large/.
#
# OUTPUT_BUCKET:
#   bucket in cui vengono salvate le immagini elaborate.
INPUT_BUCKET = os.environ["INPUT_BUCKET"]
OUTPUT_BUCKET = os.environ["OUTPUT_BUCKET"]


# Classi di immagini accettate.
#
# Questi valori devono corrispondere esattamente alle cartelle presenti
# nel bucket di input:
#
# small/
# medium/
# large/
ALLOWED_IMAGE_CLASSES = {
    "small",
    "medium",
    "large",
}


# Questa variabile permette di distinguere una cold invocation
# da una warm invocation.
#
# Quando AWS crea un nuovo execution environment, la variabile vale True.
# Dopo la prima richiesta viene impostata a False.
#
# Se AWS riutilizza lo stesso ambiente, le invocazioni successive
# risulteranno warm.
is_cold_start = True


# Parametri del tensore di output.
#
# MODEL_INPUT:
#   lato (in pixel) del tensore quadrato finale, cioè la dimensione
#   d'ingresso attesa da un tipico modello visivo.
#
# MEAN / STD:
#   valori di normalizzazione per canale (standard tipo ImageNet).
MODEL_INPUT = 224
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


# ===========================================================================
# FUNZIONI DI SUPPORTO
# ===========================================================================

def create_response(status_code: int, body: dict) -> dict:
    """
    Costruisce una risposta compatibile con API Gateway.

    API Gateway richiede:
    - statusCode: codice HTTP;
    - headers: intestazioni della risposta;
    - body: stringa contenente il JSON.
    """

    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json"
        },
        "body": json.dumps(body)
    }


def parse_request(event: dict) -> dict:
    """
    Estrae il body JSON dall'evento ricevuto da API Gateway.

    Supporta anche un evento di test Lambda diretto come:

    {
        "key": "image-01.jpg",
        "image_class": "medium",
        "test_id": "manual-test"
    }
    """

    # Se non esiste il campo body, assumiamo che l'evento stesso
    # contenga già i parametri della richiesta.
    if "body" not in event:
        return event

    body = event.get("body")

    # Un body assente viene trattato come oggetto JSON vuoto.
    if body is None:
        return {}

    # API Gateway può eventualmente codificare il body in Base64.
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")

    # Normalmente il body ricevuto da API Gateway è una stringa JSON.
    if isinstance(body, str):
        return json.loads(body)

    # Nei test manuali il body potrebbe essere già un dizionario.
    if isinstance(body, dict):
        return body

    raise ValueError("Invalid request body")


def sanitize_test_id(value) -> str:
    """
    Trasforma test_id in un componente sicuro per una chiave S3.

    Sono mantenuti solamente:
    - lettere;
    - numeri;
    - punti;
    - trattini;
    - underscore.

    Gli altri caratteri vengono sostituiti con un trattino.
    """

    if value is None:
        return "manual"

    value = str(value).strip()

    if not value:
        return "manual"

    sanitized = re.sub(
        r"[^A-Za-z0-9._-]+",
        "-",
        value
    )

    sanitized = sanitized.strip(".-")

    return sanitized or "manual"


def validate_relative_key(relative_key: str) -> str:
    """
    Valida la key ricevuta dal client.

    La key deve essere relativa alla cartella image_class.

    Esempi validi:
        image-01.jpg
        nature/image-01.jpg

    Esempi non validi:
        /image-01.jpg
        ../image-01.jpg
        medium/image-01.jpg

    L'ultimo esempio non è valido perché medium viene già ricevuto
    separatamente nel campo image_class.
    """

    # Uniformiamo eventuali separatori Windows.
    normalized_key = relative_key.replace("\\", "/").strip()

    if not normalized_key:
        raise ValueError("The key cannot be empty")

    # Una key assoluta non è permessa.
    if normalized_key.startswith("/"):
        raise ValueError(
            "The key must be relative and cannot start with '/'"
        )

    key_parts = normalized_key.split("/")

    # Impedisce sequenze come:
    #
    # ../file.jpg
    # folder/../file.jpg
    # folder//file.jpg
    if ".." in key_parts or "" in key_parts:
        raise ValueError(
            "The key contains an invalid path"
        )

    # Il client non deve includere la classe nella key.
    #
    # Deve inviare:
    #   key = image-01.jpg
    #   image_class = medium
    #
    # Non deve inviare:
    #   key = medium/image-01.jpg
    if key_parts[0].lower() in ALLOWED_IMAGE_CLASSES:
        raise ValueError(
            "The key must not include the image_class prefix"
        )

    return normalized_key


# ===========================================================================
# HANDLER PRINCIPALE
# ===========================================================================

def lambda_handler(event, context):
    """
    Funzione eseguita da AWS Lambda per ogni richiesta proveniente
    da API Gateway.

    La richiesta deve avere un body JSON simile a:

    {
        "key": "image-01.jpg",
        "image_class": "medium",
        "test_id": "baseline-medium-run-01"
    }

    image_class e key sono obbligatori.

    La Lambda costruisce internamente la chiave S3 completa:

        medium/image-01.jpg

    Il bucket di input viene letto dalla variabile d'ambiente
    INPUT_BUCKET.
    """

    global is_cold_start

    # Memorizziamo se l'invocazione corrente è una cold start.
    invocation_cold_start = is_cold_start

    # Le eventuali richieste successive nello stesso ambiente
    # saranno considerate warm.
    is_cold_start = False

    # Tempo iniziale dell'intera invocazione.
    total_start = time.perf_counter()

    try:
        # ===================================================================
        # 1. LETTURA DELLA RICHIESTA
        # ===================================================================

        request = parse_request(event)

        # key contiene solamente il nome del file oppure un percorso
        # relativo interno alla cartella della classe.
        #
        # Esempio:
        # image-01.jpg
        relative_key = request.get("key")

        # image_class indica la cartella principale del bucket:
        #
        # small
        # medium
        # large
        image_class = request.get("image_class")

        # test_id serve per distinguere gli esperimenti.
        #
        # Non è obbligatorio: se manca, viene usato "manual".
        test_id = sanitize_test_id(
            request.get("test_id")
        )

        # ===================================================================
        # 2. VALIDAZIONE DEI CAMPI
        # ===================================================================

        if not isinstance(relative_key, str) or not relative_key.strip():
            return create_response(
                400,
                {
                    "ok": False,
                    "error": "Missing or invalid required field: key"
                }
            )

        if not isinstance(image_class, str) or not image_class.strip():
            return create_response(
                400,
                {
                    "ok": False,
                    "error": (
                        "Missing or invalid required field: "
                        "image_class"
                    )
                }
            )

        # Normalizziamo la classe eliminando spazi e convertendola
        # in minuscolo.
        image_class = image_class.strip().lower()

        # Accettiamo solamente le classi previste.
        if image_class not in ALLOWED_IMAGE_CLASSES:
            return create_response(
                400,
                {
                    "ok": False,
                    "error": "Invalid image_class",
                    "allowed_values": sorted(
                        ALLOWED_IMAGE_CLASSES
                    )
                }
            )

        try:
            relative_key = validate_relative_key(
                relative_key
            )

        except ValueError as validation_error:
            return create_response(
                400,
                {
                    "ok": False,
                    "error": str(validation_error)
                }
            )

        # ===================================================================
        # 3. COSTRUZIONE DELLA CHIAVE S3 COMPLETA
        # ===================================================================

        # Il client invia:
        #
        # image_class = medium
        # key = image-01.jpg
        #
        # La funzione costruisce:
        #
        # medium/image-01.jpg
        input_key = f"{image_class}/{relative_key}"

        # ===================================================================
        # 4. DOWNLOAD DELL'IMMAGINE DA S3
        # ===================================================================

        fetch_start = time.perf_counter()

        s3_response = s3.get_object(
            Bucket=INPUT_BUCKET,
            Key=input_key
        )

        # Il contenuto dell'immagine viene letto interamente in memoria.
        input_data = s3_response["Body"].read()

        # Tempo necessario per scaricare l'immagine dal bucket.
        fetch_seconds = (
            time.perf_counter() - fetch_start
        )

        # ===================================================================
        # 5. ELABORAZIONE DELL'IMMAGINE
        # ===================================================================
        #
        # Il processing time comprende:
        #
        # - decodifica dell'immagine;
        # - correzione dell'orientamento EXIF;
        # - conversione in RGB;
        # - resize alla dimensione d'ingresso del modello;
        # - augmentation (rotazione, blur, colore e contrasto);
        # - normalizzazione e creazione del tensore float32 (CHW).

        processing_start = time.perf_counter()

        # BytesIO permette a Pillow di leggere l'immagine direttamente
        # dalla memoria, senza creare file temporanei.
        with Image.open(io.BytesIO(input_data)) as image:

            # Corregge l'orientamento dell'immagine utilizzando
            # gli eventuali metadati EXIF.
            image = ImageOps.exif_transpose(image)

            # Dimensioni originali dell'immagine.
            original_width, original_height = image.size

            # Numero di pixel in ingresso.
            #
            # Serve a dimostrare che il costo cresce con la dimensione
            # dell'immagine (asse principale degli esperimenti).
            input_pixels = original_width * original_height

            # Uniformiamo il formato interno convertendo l'immagine in RGB.
            image = image.convert("RGB")

            # ===============================================================
            # RESIZE ALL'INGRESSO DEL MODELLO
            #
            # L'immagine viene portata subito alla dimensione fissa attesa
            # da un modello visivo, con interpolazione bilineare.
            #
            # Il costo che cresce con la dimensione dell'immagine è quindi
            # quello della decodifica JPEG, non quello dei filtri.
            # ===============================================================

            image = image.resize(
                (MODEL_INPUT, MODEL_INPUT),
                Image.Resampling.BILINEAR
            )

            # ===============================================================
            # AUGMENTATION ALLA RISOLUZIONE DEL MODELLO
            # ===============================================================

            # Rotazione con interpolazione bicubica.
            image = image.rotate(
                17,
                resample=Image.Resampling.BICUBIC,
                expand=False
            )

            # Gaussian Blur.
            image = image.filter(
                ImageFilter.GaussianBlur(radius=2)
            )

            # Variazione di colore e contrasto (color/contrast jitter).
            image = ImageEnhance.Color(image).enhance(1.3)
            image = ImageEnhance.Contrast(image).enhance(1.2)

            # ===============================================================
            # TENSORE NORMALIZZATO
            # ===============================================================

            # Dimensioni finali (lato del tensore).
            output_width, output_height = MODEL_INPUT, MODEL_INPUT

            # Array HWC in scala [0, 1].
            array = np.asarray(image, dtype=np.float32) / 255.0

            # Normalizzazione per canale.
            array = (array - MEAN) / STD

            # Da HWC a CHW (layout atteso dai modelli visivi).
            tensor = np.transpose(array, (2, 0, 1)).copy()

            # Buffer in memoria per il risultato.
            output_buffer = io.BytesIO()

            # Serializziamo il tensore come file .npy in memoria.
            #
            # method/quality non si applicano: l'output non è più
            # un'immagine compressa ma un tensore numerico.
            np.save(output_buffer, tensor)

            output_data = output_buffer.getvalue()

        processing_seconds = (
            time.perf_counter() - processing_start
        )

        # ===================================================================
        # 6. COSTRUZIONE DELLA CHIAVE DI OUTPUT
        # ===================================================================

        # Ogni invocazione produce un file differente grazie al request ID.
        #
        # Esempio:
        #
        # processed/baseline-run-01/medium/
        # 53fc8c62-....npy
        #
        # Questa struttura evita sovrascritture durante i test concorrenti.
        output_key = (
            f"processed/{test_id}/"
            f"{image_class}/"
            f"{context.aws_request_id}.npy"
        )

        # ===================================================================
        # 7. UPLOAD DEL RISULTATO SU S3
        # ===================================================================

        upload_start = time.perf_counter()

        s3.put_object(
            Bucket=OUTPUT_BUCKET,
            Key=output_key,
            Body=output_data,
            ContentType="application/octet-stream",

            # I metadati permettono di collegare il risultato
            # all'immagine e all'esperimento originali.
            Metadata={
                "source-key": input_key,
                "relative-key": relative_key,
                "image-class": image_class,
                "test-id": test_id
            }
        )

        upload_seconds = (
            time.perf_counter() - upload_start
        )

        # ===================================================================
        # 8. CALCOLO DEL TEMPO TOTALE
        # ===================================================================

        # Il tempo totale comprende:
        #
        # - parsing e validazione della richiesta;
        # - download S3;
        # - elaborazione dell'immagine;
        # - upload S3;
        # - overhead del codice Python.
        total_seconds = (
            time.perf_counter() - total_start
        )

        # ===================================================================
        # 9. LOG STRUTTURATO PER CLOUDWATCH
        # ===================================================================

        log_record = {
            "event_type": "image_processed",
            "status": "success",

            # Informazioni sull'esperimento.
            "test_id": test_id,
            "image_class": image_class,

            # Identificatore univoco Lambda.
            "request_id": context.aws_request_id,

            # Oggetti S3.
            "input_bucket": INPUT_BUCKET,
            "relative_key": relative_key,
            "input_key": input_key,
            "output_bucket": OUTPUT_BUCKET,
            "output_key": output_key,

            # Dimensioni dei file.
            "input_bytes": len(input_data),
            "output_bytes": len(output_data),

            # Dimensioni originali.
            "original_width": original_width,
            "original_height": original_height,
            "input_pixels": input_pixels,

            # Tensore prodotto.
            "output_width": output_width,
            "output_height": output_height,
            "tensor_shape": list(tensor.shape),

            # Tempi misurati.
            "fetch_seconds": round(
                fetch_seconds,
                4
            ),
            "processing_seconds": round(
                processing_seconds,
                4
            ),
            "upload_seconds": round(
                upload_seconds,
                4
            ),
            "total_seconds": round(
                total_seconds,
                4
            ),

            # Configurazione Lambda.
            "memory_mb": context.memory_limit_in_mb,
            "cold_start": invocation_cold_start
        }

        # print invia automaticamente il JSON a CloudWatch Logs.
        print(json.dumps(log_record))

        # ===================================================================
        # 10. RISPOSTA HTTP DI SUCCESSO
        # ===================================================================

        return create_response(
            200,
            {
                "ok": True,
                "request_id": context.aws_request_id,
                "test_id": test_id,
                "image_class": image_class,
                "relative_key": relative_key,
                "input_key": input_key,
                "output_key": output_key,
                "cold_start": invocation_cold_start,
                "fetch_seconds": round(
                    fetch_seconds,
                    4
                ),
                "processing_seconds": round(
                    processing_seconds,
                    4
                ),
                "upload_seconds": round(
                    upload_seconds,
                    4
                ),
                "total_seconds": round(
                    total_seconds,
                    4
                )
            }
        )

    # =======================================================================
    # GESTIONE DEGLI ERRORI
    # =======================================================================

    except json.JSONDecodeError:
        # Il body non è un JSON valido.
        return create_response(
            400,
            {
                "ok": False,
                "error": "Invalid JSON body"
            }
        )

    except (binascii.Error, UnicodeDecodeError):
        # Errore durante la decodifica Base64 del body.
        return create_response(
            400,
            {
                "ok": False,
                "error": "Invalid Base64-encoded request body"
            }
        )

    except UnidentifiedImageError:
        # L'oggetto è stato trovato in S3, ma Pillow non riesce
        # a interpretarlo come immagine.
        return create_response(
            400,
            {
                "ok": False,
                "error": "The selected object is not a valid image"
            }
        )

    except ClientError as error:
        # Errori restituiti dai servizi AWS.
        #
        # Esempi:
        # - oggetto inesistente;
        # - accesso negato;
        # - bucket inesistente.
        error_code = error.response["Error"]["Code"]

        error_log = {
            "event_type": "image_processing_error",
            "status": "error",
            "request_id": context.aws_request_id,
            "error_code": error_code,
            "error_message": str(error),
            "total_seconds": round(
                time.perf_counter() - total_start,
                4
            )
        }

        # Inseriamo nel log anche i dati disponibili al momento
        # dell'errore.
        if "image_class" in locals():
            error_log["image_class"] = image_class

        if "relative_key" in locals():
            error_log["relative_key"] = relative_key

        if "input_key" in locals():
            error_log["input_key"] = input_key

        print(json.dumps(error_log))

        # Oggetto non trovato.
        if error_code in {
            "NoSuchKey",
            "NoSuchBucket",
            "404"
        }:
            return create_response(
                404,
                {
                    "ok": False,
                    "error": "Image not found",
                    "input_key": locals().get(
                        "input_key",
                        "unknown"
                    )
                }
            )

        # Permessi insufficienti.
        if error_code in {
            "AccessDenied",
            "403"
        }:
            return create_response(
                500,
                {
                    "ok": False,
                    "error": (
                        "Lambda does not have the required "
                        "S3 permissions"
                    )
                }
            )

        # Qualunque altro errore AWS.
        return create_response(
            500,
            {
                "ok": False,
                "error": "AWS service error",
                "error_code": error_code
            }
        )

    except Exception as error:
        # Gestione di qualunque errore inatteso.
        print(json.dumps({
            "event_type": "image_processing_error",
            "status": "error",
            "request_id": context.aws_request_id,
            "error_type": type(error).__name__,
            "error_message": str(error),
            "total_seconds": round(
                time.perf_counter() - total_start,
                4
            )
        }))

        return create_response(
            500,
            {
                "ok": False,
                "error": "Internal server error",
                "error_type": type(error).__name__
            }
        )

