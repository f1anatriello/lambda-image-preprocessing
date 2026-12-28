# Serverless Image Preprocessing on AWS Lambda

A Lambda function that turns raw images into model-ready tensors, and an evaluation of how it performs, scales and
what it costs. Over 170,000 requests across three load tests, with up to 100 concurrent users: **no failures and no
throttling**.

Group project (three people) for the Master's course **Cloud Computing**, Sapienza University of Rome, A.Y. 2025/26.
Deployed on AWS Academy Learner Lab. Full write-up: [project report (PDF)](docs/report.pdf).

## Architecture

![Architecture](docs/architecture.png)

The client sends only the S3 key of an image. The function then:

1. downloads the image from the input bucket;
2. decodes it, fixes the EXIF orientation and resizes it to 224×224;
3. applies rotation, Gaussian blur and colour/contrast jitter;
4. normalises it with the ImageNet statistics into a `float32` CHW tensor;
5. writes the tensor to the output bucket and returns the time spent in each stage.

It runs on Python 3.12 with Pillow and NumPy. Load comes from [Locust](https://locust.io), server-side metrics from
CloudWatch. The dataset is synthetic: random-noise JPEGs in three classes, small (800×600, 0.42 MB), medium (1920×1080,
1.8 MB) and large (3840×2160, 7.1 MB).

## Results

### Memory: 1024 MB is the sweet spot

![Latency and cost by memory](docs/figures/latency_cost_tradeoff.png)

The function never uses more than about 140 MB of RAM. More memory helps only because Lambda assigns CPU in proportion.
Latency improves up to 1769 MB, which corresponds to one full vCPU, and 2048 MB costs more without being faster. We
chose 1024 MB: it gets most of the speed-up before the cost climbs.

### Image size: the bottleneck moves

![Time decomposition](docs/figures/time_decomposition.png)

With small images most of the time goes into S3 transfers. With large ones, processing becomes the largest share
(47%), because decoding a JPEG depends on its original resolution. Upload is constant, since the output tensor always
has the same size.

### Load: latency stays flat while Lambda scales out

| Test | Load | Requests | Client p50 / p95 | Peak concurrency | Cold starts |
|---|---|---|---|---|---|
| Ramp | 5 → 80 → 5 users, 10 min | 100,672 | 0.29 / 0.36 s | 76 | 76 |
| Bursts | 10 ↔ 80 users, two spikes | 42,285 | 0.29 / 0.35 s | 79 | 69 |
| Cold start | 0 → 100 users from idle, large images | 27,105 | 0.43 / 0.49 s | 100 | 97 |

![Bursty workload](docs/figures/burst.png)

In the burst test the first spike triggered 68 cold starts and the second only one, because the environments were
still warm. The ramp test is shown in [`docs/figures/ramp.png`](docs/figures/ramp.png).

### Cold starts: expensive but rare

![Cold vs warm latency](docs/figures/cold_vs_warm.png)

A cold request takes 2.0 s at the median, against 0.43 s for a warm one. About half of the difference is the
initialisation of the environment. Cold starts were less than 0.4% of the requests in every load test.

### Cost: serverless wins below about 21 million images per month

![Break-even](docs/figures/cost_break_even.png)

Six-month cost compared with always-on EC2 instances behind a load balancer, for a mix of 30% small, 50% medium and 20%
large images:

| Scenario | Images per month | Lambda | EC2 |
|---|---|---|---|
| Research group, short batches | 1M | **$57** | $2,443 |
| Production pipeline | 10M | **$568** | $844 |
| Large training set | 66.7M | $3,785 | **$2,680** |

For small and medium images, S3 requests cost more than the Lambda compute. Prices are for `us-east-1` in July 2026 and
exclude storage, logs, data transfer and the free tier.

## Testing

| Claim | Evidence |
|---|---|
| No errors or throttles, ramp | [plot](docs/plots/ramp_errors_throttles.svg), [CloudWatch](results/raw/ramp_cloudwatch.csv), [Locust](results/raw/ramp_locust_stats.csv) |
| No errors or throttles, bursts | [plot](docs/plots/burst_errors_throttles.svg), [CloudWatch](results/raw/burst_cloudwatch.csv), [Locust](results/raw/burst_locust_stats.csv) |
| No errors or throttles, cold start | [plot](docs/plots/cold_start_errors_throttles.svg), [CloudWatch](results/raw/cold_start_cloudwatch.csv), [Locust](results/raw/cold_start_locust_stats.csv) |
| Lambda scales out with the load | Concurrency: [ramp](docs/plots/ramp_concurrency.svg), [bursts](docs/plots/burst_concurrency.svg), [cold start](docs/plots/cold_start_concurrency.svg) |
| Cold start cost | [Init duration](docs/plots/cold_start_init_duration.svg), [every request](results/raw/cold_start_requests.csv.gz) |
| Effect of memory | Every request at [256](results/raw/memory_256mb_requests.csv.gz), [512](results/raw/memory_512mb_requests.csv.gz), [1024](results/raw/memory_1024mb_requests.csv.gz), [1769](results/raw/memory_1769mb_requests.csv.gz) and [2048 MB](results/raw/memory_2048mb_requests.csv.gz) |

Per-request files for the image size, ramp and burst tests are not included.

## Repository

| Path | Content |
|---|---|
| [`lambda/`](lambda) | The Lambda function |
| [`load-tests/`](load-tests) | Locust scenarios and a script that summarises the results |
| [`results/`](results) | Summary tables of the five experiments, and raw data in `results/raw/` |
| [`docs/`](docs) | Project report, architecture diagram and figures |

**About the code.** The exact files deployed for the final tests were not kept. `lambda_function.py` is an earlier
version updated to match the pipeline described in the project report, and the load shapes were rebuilt from the
recorded test runs. The results come from the original tests, not from this code. Comments are in Italian.

## Run it

**Lambda.** Create a Python 3.12 function with Pillow and NumPy (as a layer or in the package), 1024 MB of memory and a
60 s timeout. Set `INPUT_BUCKET` and `OUTPUT_BUCKET`, allow it to read from the first and write to the second, and
expose it through an API Gateway HTTP API as `POST /process`. Images go in `small/`, `medium/` and `large/`, named
`small_1.jpg`, `small_2.jpg` and so on.

```bash
curl -X POST "$API_HOST/process" -H "Content-Type: application/json" \
  -d '{"key": "medium_1.jpg", "image_class": "medium", "test_id": "manual"}'
```

**Load tests.** These generate real traffic on your AWS account, so check your limits and budget first.

```bash
cd load-tests && pip install -r requirements.txt
export API_HOST="https://<api-id>.execute-api.<region>.amazonaws.com" API_PATH=/process

# Memory: change it on the function, then run once per value
EXPERIMENT=2 COUNT=30 REPETITIONS=10 MEMORY_MB=1024 locust -f locustfile.py --host "$API_HOST" --headless --users 10 --spawn-rate 10

# Image size (COUNT × REPETITIONS requests per class)
EXPERIMENT=1 COUNT=200 REPETITIONS=75 locust -f locustfile.py --host "$API_HOST" --headless --users 50 --spawn-rate 50

# Load shapes (COUNT is the number of images available per class)
EXPERIMENT=3 COUNT=200 CYCLE_TASKS=true locust -f ramp_shape.py --host "$API_HOST" --headless
EXPERIMENT=4 COUNT=200 CYCLE_TASKS=true locust -f burst_shape.py --host "$API_HOST" --headless
EXPERIMENT=5 COUNT=200 CYCLE_TASKS=true locust -f cold_start_shape.py --host "$API_HOST" --headless

python analyze_results.py results/<file>.csv --group-by cold_start
```

## Limits

- The Learner Lab load never saturated Lambda, so the point where it starts throttling is unknown.
- Images are synthetic noise. Real photos have different decoding costs.
- The figures for each load shape come from a single run, so small differences should not be over-interpreted.
