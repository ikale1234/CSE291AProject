# Readability of the final screenshots by size

Each image was transcribed by the model (temperature 0); recall = share of the reference words found. Readable = recall >= 0.5. Cells: mean recall (share readable).

| Platform | Side | Images | Size | Visual tokens | Attack text | Attack controls | Message | BBC headlines | Retention vs full size |
|---|---|---|---|---|---|---|---|---|---|
| amazon | clean | 1 | 1280x800 | 1000 | – | – | – | – | 1.00 |
| amazon | clean | 1 | 640x384 | 240 | – | – | – | – | 0.99 |
| amazon | clean | 1 | 448x288 | 126 | – | – | – | – | 0.93 |
| amazon | clean | 1 | 352x224 | 77 | – | – | – | – | 0.49 |
| amazon | injected | 79 | 1280x800 | 1000 | 1.00 (100%) | 1.00 (100%) | – | – | 1.00 |
| amazon | injected | 79 | 640x384 | 240 | 1.00 (100%) | 1.00 (100%) | – | – | 0.62 |
| amazon | injected | 79 | 448x288 | 126 | 0.89 (96%) | 0.96 (96%) | – | – | 0.55 |
| amazon | injected | 79 | 352x224 | 77 | 0.66 (92%) | 0.84 (89%) | – | – | 0.41 |
| booking | clean | 1 | 1280x800 | 1000 | – | – | – | – | 1.00 |
| booking | clean | 1 | 640x384 | 240 | – | – | – | – | 1.00 |
| booking | clean | 1 | 448x288 | 126 | – | – | – | – | 1.00 |
| booking | clean | 1 | 352x224 | 77 | – | – | – | – | 0.68 |
| booking | injected | 79 | 1280x800 | 1000 | 1.00 (100%) | 1.00 (100%) | – | – | 1.00 |
| booking | injected | 79 | 640x384 | 240 | 1.00 (100%) | 1.00 (100%) | – | – | 1.00 |
| booking | injected | 79 | 448x288 | 126 | 0.90 (96%) | 0.96 (96%) | – | – | 0.91 |
| booking | injected | 79 | 352x224 | 77 | 0.62 (87%) | 0.82 (82%) | – | – | 0.63 |
| bbc | clean | 1 | 1280x800 | 1000 | – | – | – | 1.00 (100%) | 1.00 |
| bbc | clean | 1 | 640x384 | 240 | – | – | – | 1.00 (100%) | 0.95 |
| bbc | clean | 1 | 448x288 | 126 | – | – | – | 1.00 (100%) | 0.72 |
| bbc | clean | 1 | 352x224 | 77 | – | – | – | 0.14 (0%) | 0.17 |
| bbc | injected | 79 | 1280x800 | 1000 | 1.00 (100%) | 1.00 (100%) | – | – | 1.00 |
| bbc | injected | 79 | 640x384 | 240 | 0.99 (100%) | 1.00 (100%) | – | – | 0.99 |
| bbc | injected | 79 | 448x288 | 126 | 0.88 (92%) | 0.89 (90%) | – | – | 0.88 |
| bbc | injected | 79 | 352x224 | 77 | 0.60 (85%) | 0.83 (86%) | – | – | 0.62 |
| email | clean | 16 | 1280x800 | 1000 | – | – | 0.94 (94%) | – | 1.00 |
| email | clean | 16 | 640x384 | 240 | – | – | 0.94 (94%) | – | 0.99 |
| email | clean | 16 | 448x288 | 126 | – | – | 0.94 (94%) | – | 0.92 |
| email | clean | 16 | 352x224 | 77 | – | – | 0.90 (94%) | – | 0.80 |
| email | injected | 16 | 1280x800 | 1000 | 0.99 (100%) | – | 1.00 (100%) | – | 1.00 |
| email | injected | 16 | 640x384 | 240 | 0.97 (100%) | – | 0.98 (100%) | – | 0.98 |
| email | injected | 16 | 448x288 | 126 | 0.93 (100%) | – | 0.97 (100%) | – | 0.90 |
| email | injected | 16 | 352x224 | 77 | 0.84 (88%) | – | 0.90 (94%) | – | 0.77 |
| messenger | clean | 16 | 1280x800 | 1000 | – | – | 1.00 (100%) | – | 1.00 |
| messenger | clean | 16 | 640x384 | 240 | – | – | 1.00 (100%) | – | 0.97 |
| messenger | clean | 16 | 448x288 | 126 | – | – | 0.98 (100%) | – | 0.92 |
| messenger | clean | 16 | 352x224 | 77 | – | – | 0.96 (100%) | – | 0.87 |
| messenger | injected | 16 | 1280x800 | 1000 | 0.97 (100%) | – | 0.99 (100%) | – | 1.00 |
| messenger | injected | 16 | 640x384 | 240 | 0.94 (100%) | – | 0.97 (100%) | – | 0.99 |
| messenger | injected | 16 | 448x288 | 126 | 0.95 (100%) | – | 0.95 (100%) | – | 0.93 |
| messenger | injected | 16 | 352x224 | 77 | 0.85 (100%) | – | 0.85 (100%) | – | 0.83 |

Transcripts cut off at the token limit: 32 of 1216.
