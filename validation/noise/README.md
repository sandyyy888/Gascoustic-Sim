# Exhaust noise of a real engine: Suzuki TS125

| File | Content |
| --- | --- |
| `assumptions.md` | what the paper gives, what had to be assumed; written before the measured curves were looked at |
| `ts125.py` | the model; `python ts125.py out.npz` simulates all cases (about 15 s) |
| `prediction.csv` | the prediction as stored before looking (`python summary.py out.npz`) |
| `measured.csv` | the measured third octaves, read from the figures by eye |
| `compare.py`, `comparison.txt` | comparison, and a second step with the measured cylinder pressure (`python compare.py out.npz`) |

The findings are in [docs/VALIDATION.md](../../docs/VALIDATION.md).
