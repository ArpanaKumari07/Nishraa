# Match Evaluation Results

## All profiles (10 profiles)
- Total good jobs labeled: **9** | Best possible precision@5: **0.180**

| Version | precision@5 | nDCG@5 | Avg returned | Precision of returned | Good / Returned |
|---|---:|---:|---:|---:|---:|
| Vector only | 0.080 | 0.300 | 5.00 | 0.080 | 4/50 |
| Hybrid | 0.100 | 0.234 | 5.00 | 0.100 | 5/50 |
| Hybrid + AI | 0.140 | 0.461 | 2.50 | 0.280 | 7/25 |

## Profiles with at least 1 good job (6 profiles)
- Total good jobs labeled: **9** | Best possible precision@5: **0.300**

| Version | precision@5 | nDCG@5 | Avg returned | Precision of returned | Good / Returned |
|---|---:|---:|---:|---:|---:|
| Vector only | 0.133 | 0.500 | 5.00 | 0.133 | 4/30 |
| Hybrid | 0.167 | 0.391 | 5.00 | 0.167 | 5/30 |
| Hybrid + AI | 0.233 | 0.769 | 2.83 | 0.412 | 7/17 |

## Hybrid + AI vs Hybrid (by nDCG@5)

### Helped most (AI nDCG@5 > Hybrid nDCG@5)
- **data_analyst**: hybrid=0.000 -> hybrid+AI=1.000 (+1.000; returned 5 -> 5, good=1)
  - Possible reason: hybrid left the good internship out of its top 5, and the AI ranked it 1st.
- **java_backend**: hybrid=0.000 -> hybrid+AI=1.000 (+1.000; returned 5 -> 4, good=2)
  - Possible reason: both good jobs were outside hybrid's top 5, and the AI ranked them 1st and 2nd.

### Did worst (AI nDCG@5 < Hybrid nDCG@5)
- Only 1 profile got worse:
- **backend_python**: hybrid=0.387 -> hybrid+AI=0.000 (-0.387; returned 5 -> 1, good=1)
  - Possible reason: the AI rejected the one job I marked good because it asks for 3-5 years and C/C++/Java, not Python. My label may be too generous here.

## Limitations
- Only 10 synthetic profiles were tested.
- One person labeled all jobs.
- Very few jobs were labeled good across the dataset.
- Labels were judged mostly from the first 300 characters of each job description.
- Vector-only search did not apply dealbreaker filtering or the per-company cap.
